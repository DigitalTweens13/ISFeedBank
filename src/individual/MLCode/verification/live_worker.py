"""Destructive fault injection for a dedicated, empty, local test broker only."""

import json
import os
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta
from uuid import uuid4

import httpx

from case_processing import (CaseEventConsumer, EmailOnlyChannel, FixedHoursSla,
                             NotificationDispatcher, OwnerCandidate, PrimaryOwnerStrategy, SlaCalculator)
from case_processing.memory import InMemoryCaseRepository, RecordingNotifyPort
from message_broker.project_contracts import SchemaValidation, configure_project_contracts
from message_broker.rabbitmq import build_rabbit_broker

ML = Path(__file__).resolve().parents[1]
BE = ML.parent / "BECode" / "BE_Daev_Sprint3"
PYTHON = sys.executable
CRASH = 86


def crash_before_ack():
    """Only the child process exits. No graceful AMQP close and no synthetic nack."""
    from message_broker.connection_handler import AckAfterProcessing
    from ml_worker.__main__ import main

    def stop(self, channel, delivery):
        assert channel.is_pending(delivery.delivery_tag)
        print(delivery.message.message_id, flush=True)
        os._exit(CRASH)

    AckAfterProcessing.on_processed = stop
    main()


def until(probe, process, timeout=90):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Child exited with {process.returncode}")
        try:
            if probe():
                return
        except httpx.ConnectError:
            pass
        time.sleep(0.1)
    raise TimeoutError("Service did not reach expected state")


def exercise(client, broker, env, tmp):
    def submit(text, rating):
        task = dict(review_id=str(uuid4()), text=text, rating=rating, source="api_batch",
                    published_at="2026-12-19T13:00:00+03:00")
        for _ in range(2):
            response = client.post("labeling-tasks", json=task)
            assert response.status_code == 202 and response.json()["status"] == "queued"
        return "jobs/" + task["review_id"]

    def dispatch(count):
        result = subprocess.check_output([PYTHON, "dispatch_amqp.py"], cwd=BE, env=env,
                                         text=True, timeout=30)
        assert result.strip() == f"Published: {count}", result

    def get(path):
        return client.get(path).raise_for_status().json()

    def snapshot(path):
        return [get(path + suffix) for suffix in ("/fragments", "/assignments", "/result")]

    # The rating deliberately contradicts the negative transfer fragment.
    mixed = submit("Спасибо за удобное приложение! Перевод не дошёл. Верните деньги.", 5)
    assert client.get(mixed + "/result").status_code == 409
    dispatch(1)
    dispatch(0)
    child = subprocess.run(
        [PYTHON, "-c", "from verification.live_worker import crash_before_ack; crash_before_ack()"],
        cwd=ML, env=env, stdout=subprocess.PIPE, text=True, timeout=120,
    )
    assert child.returncode == CRASH, child
    message_id = child.stdout.strip().splitlines()[-1]
    assert get(mixed)["status"] == "completed"
    before = snapshot(mixed)
    fragments, assignments, result = before
    assert [(f["start"], f["end"], f["sentiment"]) for f in fragments] == [
        (0, 29, "positive"), (31, 47, "negative"), (49, 63, "negative")
    ], fragments
    assert [(a["topic_id"], a["complaint_id"]) for a in assignments] == [
        ("108", None), ("101", "1001"), (None, None)
    ], assignments
    assert result["pairs"] == [{"topic_id": "101", "sentiment": "negative"},
                               {"topic_id": "108", "sentiment": "positive"}]
    assert result["case_drafts"] == [{"topic_id": "101", "fragment_ids": [fragments[1]["fragment_id"]],
                                      "complaint_ids": ["1001"]}]
    assert get(mixed + "/case-events") == []
    print("Before ACK:", message_id, json.dumps(result, ensure_ascii=False), flush=True)

    positive = submit("Спасибо за удобное приложение!", 1)
    empty = submit("...", 3)
    shared = submit("Удобная карта и выгодный вклад.", 5)
    fee = submit("Перевод прошёл быстро. Комиссию списали дважды.", 4)
    dispatch(4)
    open_tasks = None
    log = tmp / "worker.log"
    with log.open("w") as stream, subprocess.Popen(
        [PYTHON, "-m", "ml_worker"], cwd=ML, env=env, stdout=stream, stderr=stream
    ) as worker:
        try:
            def finished():
                records = log.read_text()
                return (f"message_id={message_id} review_id={result['review_id']} redelivered=True" in records
                        and records.count("completed review_id=") == 5)
            until(finished, worker)
            if directory := os.environ.get("ISFEED_OPEN_PACKET"):
                from verification.live_open import submit_open
                expected_report = json.loads(Path(os.environ["ISFEED_ML_REPORT"]).read_text())
                open_tasks = submit_open(client, dispatch, directory, expected_report)
                until(lambda: log.read_text().count("completed review_id=") == 5 + len(open_tasks),
                      worker, timeout=360)
        finally:
            if worker.poll() is None:
                worker.send_signal(signal.SIGINT)
                try:
                    worker.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    worker.kill()
            print(log.read_text(), flush=True)
    assert worker.returncode == 0
    assert snapshot(mixed) == before
    assert get(positive + "/result")["pairs"] == [{"topic_id": "108", "sentiment": "positive"}]
    assert get(empty + "/result")["pairs"] == []
    assert get(empty + "/fragments") == get(empty + "/assignments") == []
    shared_spans, shared_links, shared_result = snapshot(shared)
    assert len(shared_spans) == 1
    assert {a["fragment_id"] for a in shared_links} == {shared_spans[0]["fragment_id"]}
    assert [a["topic_id"] for a in shared_links] == ["102", "106"]
    assert shared_result["pairs"] == [dict(topic_id=t, sentiment="positive") for t in ("102", "106")]
    fee_spans, fee_links, fee_result = snapshot(fee)
    assert [f["sentiment"] for f in fee_spans] == ["positive", "negative"], fee_spans
    assert [(a["topic_id"], a["complaint_id"]) for a in fee_links] == [("101", None), ("101", "1002")]
    assert fee_result["pairs"] == [dict(topic_id="101", sentiment="negative")]
    assert fee_result["case_drafts"] == [dict(topic_id="101", complaint_ids=["1002"],
                                              fragment_ids=[fee_spans[1]["fragment_id"]])]
    dashboard = "analytics/dashboard?date_from=2026-12-19&date_to=2026-12-19"
    analytics = get(dashboard)["selected"]
    assert (analytics["reviews"], analytics["positive"], analytics["negative"], analytics["complaints"]) == (5, 3, 2, 2)
    transfers = get(dashboard + "&topic_id=101")["selected"]
    assert (transfers["reviews"], transfers["positive"], transfers["negative"]) == (2, 0, 2)
    bg = broker.connect("background_worker").channel()
    repo = InMemoryCaseRepository({"101": [OwnerCandidate("test-owner", 0)]})
    notifications = RecordingNotifyPort()
    handler = CaseEventConsumer(repo, SlaCalculator(FixedHoursSla(24)), PrimaryOwnerStrategy(),
                                NotificationDispatcher(EmailOnlyChannel(), notifications))
    expected = {result["review_id"], fee_result["review_id"]}
    events = []
    for _ in range(2):
        delivery = bg.basic_get("cases.events")
        assert delivery is not None
        SchemaValidation("cases.events").validate(delivery.message)
        event = delivery.body
        assert event["review_id"] in expected and event["direction"] == "101"
        expected.remove(event["review_id"])
        assigned = handler.handle(event)
        assert assigned.owner_id == "test-owner"
        assert assigned.due_at == datetime.fromisoformat(event["occurred_at"]) + timedelta(hours=24)
        events.append(dict(event=event, owner=assigned.owner_id, due_at=assigned.due_at.isoformat()))
        assert handler.handle(event) is None and len(notifications.sent) == len(events)
        bg.basic_ack(delivery.delivery_tag)
    open_report = None
    if open_tasks:
        from verification.live_open import verify_open
        open_report = verify_open(get, bg, open_tasks, expected_report)
    assert bg.basic_get("cases.events") is None
    bg.close()
    dispatch(0)
    stats = broker.stats()
    assert all(not q.ready and not q.consumers for q in stats), stats
    report = {
        "status": "PASS",
        "packages": {name: version(name) for name in ("torch", "transformers", "numpy", "pika", "fastapi")},
        "message_id": message_id, "redelivered": True, "result_unchanged": True,
        "fragments": fragments, "assignments": assignments, "result": result,
        "shared": dict(fragments=shared_spans, assignments=shared_links, result=shared_result),
        "fee": dict(fragments=fee_spans, assignments=fee_links, result=fee_result),
        "analytics": analytics, "transfers": transfers, "events": events,
        "recorded_notifications": len(notifications.sent),
        "queues": [asdict(q) for q in stats],
    }
    if open_report:
        report["open"] = open_report
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if output := os.environ.get("ISFEED_TEST_REPORT"):
        with Path(output).open("x", encoding="utf-8") as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)
            stream.write("\n")


def main():
    if not __debug__:
        raise RuntimeError("Run without -O so validation is enabled")
    port = int(os.environ["ISFEED_TEST_PORT"])
    if port == 5672:
        raise ValueError("Use a dedicated ephemeral broker, not the default port")
    os.environ.update(RABBITMQ_HOST="127.0.0.1", RABBITMQ_PORT=str(port), RABBITMQ_VHOST="/",
                      HF_HUB_OFFLINE="1", TOKENIZERS_PARALLELISM="false")
    broker = configure_project_contracts(build_rabbit_broker())
    try:
        broker.setup()
        if any(q.ready or q.consumers for q in broker.stats()):
            raise RuntimeError("Test broker must be empty and isolated")
        with tempfile.TemporaryDirectory() as directory, socket.socket() as listener:
            tmp = Path(directory)
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            base = f"http://127.0.0.1:{listener.getsockname()[1]}/api/v1/"
            env = dict(os.environ, ISFEED_DB=str(tmp / "test.sqlite3"), ISFEED_API=base)
            fd = listener.fileno()
            with subprocess.Popen([PYTHON, "-m", "uvicorn", "review_api.app:app",
                                   "--fd", str(fd), "--no-access-log"], cwd=BE, env=env,
                                  pass_fds=(fd,)) as server, httpx.Client(base_url=base, trust_env=False) as client:
                try:
                    until(lambda: client.get("jobs").status_code == 200, server, timeout=15)
                    exercise(client, broker, env, tmp)
                finally:
                    server.terminate()
    finally:
        broker.shutdown()


if __name__ == "__main__":
    main()
