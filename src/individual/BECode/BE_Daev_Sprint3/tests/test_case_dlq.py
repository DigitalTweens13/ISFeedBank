"""REV-04. DQ's fake Rabbit server exercises routing, channel loss and manual ACKs."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest

from app import pipeline
from app.workflow import monitor
from case_processing.memory import RecordingNotifyPort
from consume_cases import DLQ, PRIMARY, consume_batch, consume_dlq, main
from message_broker.core import AccessDeniedError
from message_broker.project_contracts import SchemaValidation, configure_project_contracts
from message_broker.rabbitmq import build_rabbit_broker
from review_api.contracts import Assignment, Fragment
from review_api.outbox import LabelingInput, enqueue
from review_api.store import Store


def register(store):
    task = LabelingInput(review_id=uuid4(), text="Карта заблокирована", source="file_import",
                         rating=1, published_at=datetime.now(timezone.utc))
    rid = str(task.review_id)
    enqueue(store, task)
    store.annotate(rid, [Fragment(fragment_id=rid, review_id=rid, text=task.text,
                                  start=0, end=len(task.text), sentiment="negative")])
    store.assign(rid, [Assignment(fragment_id=rid, topic_id="102", complaint_id=None)])
    event, = store.pending_case_events(rid)
    return event


@pytest.fixture
def env(tmp_path, monkeypatch):
    dq = Path(__file__).resolve().parents[3] / "DQCode" / "DQ_Zatsepina_Sprint3"
    monkeypatch.syspath_prepend(str(dq / "tests"))
    from fake_pika import FakeRabbitServer, make_pika
    from message_broker.rabbitmq.connection_handler import StaticCredentials

    store = Store(tmp_path / "cases.sqlite")
    server = FakeRabbitServer()
    broker = configure_project_contracts(build_rabbit_broker(pika_module=make_pika(server),
                                                            credentials=StaticCredentials()))
    broker.setup()
    validation = SchemaValidation(PRIMARY)
    bg = broker.connect("background_worker")
    channel = bg.channel()
    raw = broker.connect("labeling_worker").raw.channel()
    raw.confirm_delivery()

    def send(event, queue=DLQ):
        body = event if isinstance(event, bytes) else json.dumps(event).encode()
        raw.basic_publish(exchange="", routing_key=queue, body=body, mandatory=True)

    sink = RecordingNotifyPort()
    yield SimpleNamespace(store=store, channel=channel, broker=broker, server=server,
                          sink=sink, send=send, validation=validation, bg=bg,
                          drain=lambda **kw: consume_dlq(channel, validation, store, sink, **kw))
    broker.shutdown()


def test_only_background_can_read_case_dlq(env):
    for role in ("api_backend", "labeling_worker"):
        with pytest.raises(AccessDeniedError):
            env.broker.connect(role).channel().basic_get(DLQ)
    for queue in (PRIMARY, DLQ):
        with pytest.raises(AccessDeniedError):
            env.channel.basic_publish(queue, register(env.store))
    assert env.channel.basic_get(DLQ) is None


def test_bad_deliveries_are_redacted_bounded_and_do_not_block(env, caplog):
    event = register(env.store)
    bad = [b'\xffprivate-marker', b'{"a":1,"a":2}', b'{"n":NaN}', b"[]",
           dict(event, direction="private-marker"), dict(event, review_id=str(uuid4())),
           dict(event, occurred_at="2025-01-01T00:00:00Z"),
           dict(event, event_type="case_escalated"), dict(event, case_id="private-marker")]
    for item in [*bad, event]:
        env.send(item)
    env.drain(limit=len(bad))
    assert env.server.messages(DLQ) == 1
    assert not env.sink.sent
    with env.store.transaction() as db:
        records = [dict(row) for row in db.execute("SELECT * FROM case_event_failure")]
    assert len(records) == len(bad)
    assert all(row["result"] == "quarantine" for row in records)
    assert {row["reason"] for row in records} == {"invalid_json", "invalid_schema", "mismatch", "unsupported"}
    assert "private-marker" not in str(records) + caplog.text
    env.drain()
    assert env.server.messages(DLQ) == env.channel.unacked_count == 0
    assert len(env.sink.sent) == 1
    assert env.store.get_case(event["case_id"]).version == 2


def test_normal_queue_reject_is_not_an_infinite_dead_letter_cycle(env):
    env.send(b"malformed", PRIMARY)
    consume_batch(env.channel, env.validation, env.store, env.sink)
    assert env.server.messages(DLQ) == 1 and not env.server.messages(PRIMARY)
    env.drain()
    assert env.channel.unacked_count == env.server.messages(DLQ) == 0
    with env.store.transaction() as db:
        assert db.execute("SELECT COUNT(*) FROM case_event_failure").fetchone()[0] == 1


def test_quarantine_write_failure_leaves_delivery_unacked(env):
    env.send(b"malformed")
    with env.store.transaction(write=True) as db:
        db.execute("""CREATE TRIGGER broken BEFORE INSERT ON case_event_failure
                      BEGIN SELECT RAISE(ABORT, 'disk error'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        env.drain()
    assert env.channel.unacked_count == 1
    env.channel.close()
    assert env.server.messages(DLQ) == 1
    with env.store.transaction(write=True) as db:
        db.execute("DROP TRIGGER broken")
    consume_dlq(env.bg.channel(), env.validation, Store(env.store.path), env.sink)
    assert env.server.messages(DLQ) == 0


def test_crash_after_commit_and_concurrent_sweep(env):
    event = register(env.store)
    env.send(event)
    with patch.object(env.channel, "basic_ack", side_effect=ConnectionError()), pytest.raises(ConnectionError):
        env.drain()
    before = env.store.get_case(event["case_id"])
    env.channel.close()
    assert env.server.messages(DLQ) == 1
    second = register(env.store)
    env.send(second)
    restarted = Store(env.store.path)
    with ThreadPoolExecutor(max_workers=2) as pool:
        recovery = pool.submit(monitor, restarted, env.sink, datetime.now(timezone.utc) + timedelta(minutes=1))
        consume_dlq(env.bg.channel(), env.validation, env.store, env.sink)
        recovery.result()
    assert restarted.get_case(event["case_id"]) == before
    for item in (event, second):
        case = restarted.get_case(item["case_id"])
        assert case.version == len(case.history) == 2
        assert case.owner_id == case.target_owner_id
        assert case.due_at == case.created_at + timedelta(hours=case.reaction_hours)
    assert len(env.sink.sent) == 2 and not env.server.messages(DLQ)


def test_exhaustion_survives_queue_switch_and_restart(env, monkeypatch):
    monkeypatch.setenv("ASSIGNMENT_MAX_ATTEMPTS", "2")
    event = register(env.store)
    env.send(event)
    now = datetime.now(timezone.utc) + timedelta(minutes=1)
    with patch.object(env.store, "assign_case", side_effect=sqlite3.OperationalError()) as assign:
        env.drain()
        monitor(env.store, env.sink, now)
        assert assign.call_count == 2
    restarted = Store(env.store.path)
    env.send(event, PRIMARY)
    env.send(event)
    consume_batch(env.channel, env.validation, restarted, env.sink)
    consume_dlq(env.channel, env.validation, restarted, env.sink)
    monitor(restarted, env.sink, now + timedelta(hours=1))
    with restarted.transaction() as db:
        row = db.execute("SELECT attempts,retry_at FROM assignment_failure").fetchone()
        assert tuple(row) == (2, None)
    assert restarted.get_case(event["case_id"]).version == 1 and not env.sink.sent
    assert env.server.messages(PRIMARY) == env.server.messages(DLQ) == env.channel.unacked_count == 0


def test_late_registration_no_fabrication_or_unbounded_retry(env, monkeypatch):
    monkeypatch.setenv("ASSIGNMENT_MAX_ATTEMPTS", "2")
    event = register(env.store)
    cid = event["case_id"]
    with env.store.transaction(write=True) as db:
        case = db.execute("SELECT * FROM feedback_case WHERE case_id=?", (cid,)).fetchone()
        db.execute("DELETE FROM case_history")
        db.execute("DELETE FROM feedback_case")
    orphan = dict(event, case_id=str(uuid4()))
    for item in (event, orphan, orphan, dict(event, direction="wrong")):
        env.send(item)
    env.drain()
    assert env.store.get_case(cid) is None
    with env.store.transaction(write=True) as db:
        assert db.execute("SELECT COUNT(*) FROM case_event_failure WHERE result='waiting'").fetchone()[0] == 3
        db.execute("INSERT INTO feedback_case VALUES(" + ",".join("?" for _ in case) + ")", tuple(case))
    later = datetime.now(timezone.utc) + timedelta(minutes=1)
    for _ in range(2):
        monitor(Store(env.store.path), env.sink, later)
        env.send(orphan)
        env.drain()
    with env.store.transaction() as db:
        rows = db.execute("SELECT reason,result,attempts FROM case_event_failure").fetchall()
    assert {tuple(row) for row in rows} == {("registered", "resolved", 2),
                                           ("missing", "quarantine", 2), ("mismatch", "quarantine", 2)}
    assert len(env.sink.sent) == 1 and env.store.get_case(orphan["case_id"]) is None


def test_notify_outage_does_not_repeat_assignment_or_escalation(env, caplog):
    event = register(env.store)
    sink = Mock()
    sink.send.side_effect = ConnectionError("private-marker")
    for _ in range(2):
        env.send(event)
        consume_dlq(env.channel, env.validation, env.store, sink)
        monitor(env.store, sink, datetime.now(timezone.utc) + timedelta(days=2))
    case = env.store.get_case(event["case_id"])
    assert case.status == "escalated" and case.version == len(case.history) == 3
    assert [c.args[0].recipient_id for c in sink.send.call_args_list] == [case.owner_id, "head_of_direction:cards"]
    assert "private-marker" not in caplog.text and caplog.text.count("result=failed") == 2
    assert env.channel.unacked_count == 0


@pytest.mark.parametrize("entry", ["pipeline", "cli", "recover-only"])
def test_worker_entry_points(env, entry):
    event = register(env.store)
    env.send(event)
    if entry == "pipeline":
        stop = Mock()
        stop.is_set.return_value = False
        stop.wait.return_value = True
        with patch.object(pipeline, "build_rabbit_broker", return_value=env.broker):
            pipeline.pipeline(env.store, stop)
        stop.wait.assert_called_once_with(1)
    else:
        args = ["consume_cases.py"] + (["--recover-only"] if entry == "recover-only" else [])
        with patch("sys.argv", args), patch("consume_cases.default_store", return_value=env.store), \
                patch("consume_cases.build_rabbit_broker", return_value=env.broker) as build:
            main()
        if entry == "recover-only":
            build.assert_not_called()
            assert env.server.messages(DLQ) == 1
            return
    assert env.store.get_case(event["case_id"]).version == 2
    assert env.server.messages(DLQ) == 0


def test_database_outage_keeps_original_for_reconnect(env, caplog):
    event = register(env.store)
    env.send(event)
    with patch.object(env.store, "transaction", side_effect=sqlite3.OperationalError("private-marker")), \
            pytest.raises(sqlite3.OperationalError):
        env.drain()
    assert env.channel.unacked_count == 1
    assert "private-marker" not in caplog.text and "unconfirmed" in caplog.text
    env.channel.close()
    assert env.server.messages(DLQ) == 1
    consume_dlq(env.bg.channel(), env.validation, Store(env.store.path), env.sink)
    assert env.server.messages(DLQ) == 0 and len(env.sink.sent) == 1


def test_suppressed_and_closed_deliveries(env):
    closed, suppressed = register(env.store), register(env.store)
    with env.store.transaction(write=True) as db:
        db.execute("UPDATE feedback_case SET status='closed' WHERE case_id=?", (closed["case_id"],))
        db.execute("UPDATE case_outbox SET suppressed=1 WHERE case_id=?", (suppressed["case_id"],))
    for event in (closed, suppressed):
        env.send(event)
    env.drain()
    monitor(env.store, env.sink, datetime.now(timezone.utc) + timedelta(days=2))
    assert not env.sink.sent and not env.channel.unacked_count
    for event in (closed, suppressed):
        case = env.store.get_case(event["case_id"])
        assert case.owner_id is None and case.version == len(case.history) == 1
