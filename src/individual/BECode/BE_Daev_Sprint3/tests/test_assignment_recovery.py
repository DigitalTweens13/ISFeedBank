"""Assignment is a property of the registered case, independent of ML delivery."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi.testclient import TestClient
from case_processing import InvalidEventError
from case_processing.memory import RecordingNotifyPort
from message_broker import build_feedback_broker
from message_broker.core import MessageValidationError
from message_broker.project_contracts import SchemaValidation, configure_project_contracts
from app.site import panel
from app.workflow import monitor
from consume_cases import consume_batch, consume_one
from review_api.bg_adapter import handle_registered, recover_assignments
from review_api.contracts import Assignment, Fragment, RouteSettings
from review_api.import_csv import import_csv
from review_api.store import Store
from tests.test_api import session_headers


class AssignmentRecovery(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name) / "test.sqlite")
        self.sink = RecordingNotifyPort()
        self.client = self.enterContext(TestClient(panel(self.store)))
        self.client.headers.update(session_headers(self.client, "cx_analyst"))
        self.later = datetime.now(timezone.utc) + timedelta(minutes=2)

    def register(self, source="reviews", key=None, topics=("102",)):
        rid = key or str(uuid4())
        text = "Карта заблокирована. Приложение не работает"
        review = dict(review_id=rid, text=text, rating=1, published_at="2026-12-19T00:00:00Z")
        if source == "csv":
            path = self.store.path.with_suffix(".csv")
            path.write_text(f"review_id,date,text\n{rid},19.12.2026,{text}\n", encoding="utf-8")
            self.assertEqual(import_csv(path, self.store)["imported"], 1)
            self.assertEqual(import_csv(path, self.store)["duplicates"], 1)
        else:
            if source == "labeling-tasks":
                review["source"] = "file_import"
            for _ in range(2):
                response = self.client.post("/api/v1/" + source, json=review)
                self.assertEqual(response.status_code, 202)
        fragment = Fragment(fragment_id=rid, review_id=rid, start=0, end=len(text),
                            text=text, sentiment="negative")
        self.store.annotate(rid, [fragment])
        pairs = [Assignment(fragment_id=rid, topic_id=t, complaint_id=None) for t in topics]
        for _ in range(2):
            self.store.assign(rid, pairs)
        return self.store.get_result(rid).routing

    def event(self):
        decision, = self.register("labeling-tasks")
        rid = self.store.get_case(decision.case_id).review_id
        event, = self.store.pending_case_events(rid)
        return event

    def test_rest_csv_non_uuid_and_two_topics_without_ml_or_broker(self):
        rest = self.register(key="manual-001", topics=("101", "102", "105", "108"))
        self.assertCountEqual([d.reason for d in rest],
                              ["no_route", "registered", "outside_scope", "registered"])
        csv, = self.register("csv", "external-42")
        self.assertEqual(self.store.pending_case_events("manual-001"), [])
        monitor(Store(self.store.path), self.sink)
        monitor(self.store, self.sink)
        self.assertEqual(len(self.sink.sent), 3)
        for d in [*rest, csv]:
            if d.case_id:
                c = self.store.get_case(d.case_id)
                self.assertEqual((c.owner_id, c.version, len(c.history)), (c.target_owner_id, 2, 2))
                self.assertEqual(c.due_at, c.created_at + timedelta(hours=c.reaction_hours))
        with self.store.transaction() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM labeling_outbox").fetchone()[0], 0)

    def test_published_but_lost_event_and_late_recovery(self):
        self.store.set_route("102", RouteSettings(direction="cards", auto_create_case=True, reaction_hours=6))
        e = self.event()
        cid = e["case_id"]
        self.store.mark_case_published(e["review_id"], cid)
        self.store.set_owner("cards", "replacement")
        self.store.set_route("102", RouteSettings(direction=None, auto_create_case=False))
        before = self.store.get_case(cid)
        due = before.created_at + timedelta(hours=6)
        monitor(Store(self.store.path), self.sink, clock=due + timedelta(seconds=1))
        self.assertIsNone(handle_registered(self.store, e, self.sink))
        monitor(self.store, self.sink, clock=due + timedelta(minutes=1))
        after = self.store.get_case(cid)
        self.assertEqual((after.status, after.version, after.owner_id, after.due_at),
                         ("escalated", 3, before.target_owner_id, due))
        self.assertEqual((len(after.history), len(self.sink.sent)), (3, 2))
        self.assertEqual(self.sink.sent[-1].recipient_id, "head_of_direction:cards")

    def test_racing_event_and_sweep(self):
        e = self.event()
        def run(i):
            if i % 2:
                return handle_registered(self.store, e, self.sink)
            return recover_assignments(self.store, self.sink, clock=self.later)
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(run, range(18)))
        case = self.store.get_case(e["case_id"])
        self.assertEqual((case.version, len(case.history), len(self.sink.sent)), (2, 2, 1))

    def test_direction_optional_conflict_goes_to_dlq(self):
        e = self.event()
        validation = SchemaValidation("cases.events")
        channel = Mock()
        for bad, error in [({}, MessageValidationError), (dict(e, direction="mortgage"), InvalidEventError)]:
            channel.basic_get.return_value = SimpleNamespace(body=bad, message=SimpleNamespace(body=bad),
                                                            delivery_tag=1)
            with self.assertRaises(error):
                consume_one(channel, validation, self.store, self.sink)
            channel.basic_nack.assert_called_with(1, requeue=False)
            channel.basic_ack.assert_not_called()
        self.assertIsNone(self.store.get_case(e["case_id"]).owner_id)
        e.pop("direction")
        self.assertEqual(handle_registered(self.store, e, self.sink).owner_id, "demo-cards")
        self.assertEqual(len(self.sink.sent), 1)

    def test_failure_after_commit_before_ack_and_redelivery(self):
        e = self.event()
        channel = Mock()
        channel.basic_get.return_value = SimpleNamespace(body=e, message=SimpleNamespace(body=e), delivery_tag=1)
        validation = SchemaValidation("cases.events")
        channel.basic_ack.side_effect = [ConnectionError(), None]
        with self.assertRaises(ConnectionError):
            consume_one(channel, validation, self.store, self.sink)
        before = self.store.get_case(e["case_id"])
        _, result = consume_one(channel, validation, Store(self.store.path), self.sink)
        self.assertIsNone(result)
        self.assertEqual(self.store.get_case(e["case_id"]), before)
        self.assertEqual((before.version, len(self.sink.sent)), (2, 1))

    def test_failed_history_insert_rolls_back_then_recovers(self):
        e = self.event()
        with self.store.transaction(write=True) as db:
            db.execute("""CREATE TRIGGER broken BEFORE INSERT ON case_history
                          BEGIN SELECT RAISE(ABORT, 'history unavailable'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            handle_registered(self.store, e, self.sink)
        self.assertEqual(self.store.get_case(e["case_id"]).version, 1)
        self.assertFalse(self.sink.sent)
        with self.store.transaction(write=True) as db:
            db.execute("DROP TRIGGER broken")
        self.assertEqual(recover_assignments(Store(self.store.path), self.sink, clock=self.later), 1)

    def test_dq_durable_retry_budget_and_recovery_without_republication(self):
        e = self.event()
        broker = configure_project_contracts(build_feedback_broker())
        self.addCleanup(broker.shutdown)
        publisher = broker.connect("labeling_worker").channel()
        channel = broker.connect("background_worker").channel()
        publisher.basic_publish("cases.events", e)
        self.store.mark_case_published(e["review_id"], e["case_id"])
        validation = SchemaValidation("cases.events")
        with patch.dict("os.environ", ASSIGNMENT_MAX_ATTEMPTS="2"), patch.object(
                self.store, "assign_case", side_effect=sqlite3.OperationalError("temporary outage")):
            consume_one(channel, validation, self.store, self.sink)
            with self.store.transaction() as db:
                row = db.execute("SELECT attempts,reason,retry_at FROM assignment_failure").fetchone()
            self.assertEqual(tuple(row)[:2], (1, "temporary"))
            self.assertIsNotNone(row["retry_at"])
        self.assertIsNone(channel.basic_get("cases.events"))
        self.assertEqual(broker.cases_queue.stats().dead_lettered, 0)
        self.assertEqual(self.store.get_case(e["case_id"]).version, 1)
        self.assertEqual(recover_assignments(self.store, self.sink, clock=self.later), 1)
        self.assertEqual(len(self.sink.sent), 1)

    def test_grace_period_and_recovery_without_publication(self):
        e = self.event()
        case = self.store.get_case(e["case_id"])
        self.assertEqual(recover_assignments(self.store, self.sink, clock=case.created_at), 0)
        self.assertEqual(recover_assignments(self.store, self.sink, clock=self.later), 1)
        self.assertEqual(self.store.pending_case_events(case.review_id), [e])
        self.assertIsNone(handle_registered(self.store, e, self.sink))
        self.assertEqual(len(self.sink.sent), 1)

    def test_invalid_delivery_is_redacted_and_does_not_block_next(self):
        e = self.event()
        channel = Mock()
        invalid = dict(e, event_type="private-synthetic-marker")
        channel.basic_get.side_effect = [
            SimpleNamespace(body=body, message=SimpleNamespace(body=body), delivery_tag=tag)
            for tag, body in enumerate((invalid, e), 1)
        ] + [None]
        with self.assertLogs(level="WARNING") as logs:
            consume_batch(channel, SchemaValidation("cases.events"), self.store, self.sink)
        self.assertNotIn("private-synthetic-marker", str(logs.output))
        channel.basic_nack.assert_called_once_with(1, requeue=False)
        channel.basic_ack.assert_called_once_with(2)
        self.assertEqual(len(self.sink.sent), 1)

    def test_bad_limit_configuration_does_not_disable_recovery(self):
        for value in ("0", "invalid"):
            self.register()
            with patch.dict("os.environ", ASSIGNMENT_MAX_ATTEMPTS=value), self.assertLogs(level="ERROR"):
                self.assertEqual(recover_assignments(self.store, self.sink), 1)

    def test_recovered_case_is_actionable_by_original_owner(self):
        d, = self.register(key="csv-owner")
        self.store.set_owner("cards", "replacement")
        monitor(Store(self.store.path), self.sink)
        role = dict(role="product_owner", direction="cards", owner="demo-cards")
        grant = self.client.post("/api/v1/demo/session", json=role).raise_for_status().json()
        headers = {"Authorization": "Bearer " + grant["access_token"]}
        path = "/api/v1/cases/" + d.case_id
        detail = self.client.get(path, headers=headers).raise_for_status().json()
        self.assertEqual(detail["owner_id"], role["owner"])
        cmd = dict(role, expected_version=detail["version"], to_status="in_progress")
        result = self.client.patch(path + "/status", headers=headers, json=cmd).raise_for_status().json()
        self.assertTrue(result["first_reaction_at"])
        self.assertEqual(self.client.patch(path + "/status", headers=headers, json=cmd).status_code, 409)
        monitor(self.store, self.sink, clock=self.later + timedelta(days=2))
        case = self.store.get_case(d.case_id)
        self.assertEqual((case.status, case.escalated_at, case.version), ("in_progress", None, 3))

    def test_transient_integrity_error_respects_backoff(self):
        d, = self.register()
        with patch.object(self.store, "assign_case", side_effect=sqlite3.IntegrityError()), self.assertLogs():
            self.assertEqual(recover_assignments(self.store, self.sink, clock=self.later), 0)
        fresh = Store(self.store.path)
        self.assertEqual(recover_assignments(fresh, self.sink, clock=self.later + timedelta(seconds=29)), 0)
        self.assertEqual(recover_assignments(fresh, self.sink, clock=self.later + timedelta(seconds=30)), 1)
        self.assertEqual(fresh.get_case(d.case_id).version, 2)
        with fresh.transaction() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM assignment_failure").fetchone()[0], 0)

    def test_terminal_suppressed_and_inactive(self):
        closed, rejected, suppressed = [self.event() for _ in range(3)]
        with self.store.transaction(write=True) as db:
            db.execute("UPDATE feedback_case SET status='closed' WHERE case_id=?", (closed["case_id"],))
            db.execute("UPDATE feedback_case SET status='rejected' WHERE case_id=?", (rejected["case_id"],))
            db.execute("UPDATE case_outbox SET suppressed=1 WHERE case_id=?", (suppressed["case_id"],))
        self.store.set_route("102", RouteSettings(direction="cards", auto_create_case=False))
        self.assertEqual(self.register()[0].reason, "no_route")
        for e in (closed, rejected, suppressed):
            self.assertIsNone(handle_registered(self.store, e, self.sink))
        self.assertEqual(recover_assignments(self.store, self.sink, clock=self.later), 0)
        self.assertFalse(self.sink.sent)

    def test_missing_owner_is_bounded_and_does_not_block_others(self):
        self.store.set_owner("cards", "former")
        broken, = self.register()
        self.store.set_owner("cards", "current")
        valid, = self.register()
        # Simulate a damaged legacy DB. The deployed schema forbids this on normal writes.
        with sqlite3.connect(self.store.path) as db:
            db.execute("PRAGMA foreign_keys=OFF")
            db.execute("DELETE FROM product_owner WHERE owner_id='former'")
        with self.assertLogs(level="ERROR"):
            for i in range(6):
                recover_assignments(Store(self.store.path), self.sink,
                                    clock=self.later + timedelta(minutes=i), max_attempts=2)
        with self.store.transaction() as db:
            rows = db.execute("SELECT case_id, attempts, retry_at FROM assignment_failure").fetchall()
        self.assertEqual([tuple(r) for r in rows], [(broken.case_id, 2, None)])
        self.assertIsNone(self.store.get_case(broken.case_id).owner_id)
        self.assertEqual(self.store.get_case(valid.case_id).owner_id, "current")

    def test_notification_failure_does_not_undo_assignment(self):
        e = self.event()
        sink = Mock()
        sink.send.side_effect = ConnectionError("notification service unavailable")
        with self.assertLogs(level='ERROR') as logs:
            handle_registered(self.store, e, sink)
        self.assertIn('result=failed', str(logs.output))
        self.assertIsNone(handle_registered(self.store, e, sink))
        sink.send.assert_called_once()
        self.assertEqual(self.store.get_case(e["case_id"]).version, 2)

    def test_upgrade_v2_database_and_repeated_start(self):
        d, = self.register(key="old")
        with self.store.transaction(write=True) as db:
            db.execute("DROP TABLE IF EXISTS assignment_failure")
            db.execute("PRAGMA user_version=2")
        for _ in range(2):
            monitor(Store(self.store.path), self.sink)
        case = self.store.get_case(d.case_id)
        self.assertEqual((case.version, case.owner_id, len(self.sink.sent)), (2, "demo-cards", 1))

    def test_legacy_offset_respects_grace_and_oldest_first(self):
        older, newer = self.event(), self.event()
        now = datetime(2026, 12, 20, 11, 0, 16, tzinfo=timezone.utc)
        with self.store.transaction(write=True) as db:
            for event, created in [(older, "2026-12-20T14:00:00+03:00"),
                                   (newer, "2026-12-20T09:00:01-02:00")]:
                db.execute("UPDATE feedback_case SET created_at=? WHERE case_id=?",
                           (created, event["case_id"]))
        before = now - timedelta(seconds=2)
        self.assertEqual(recover_assignments(self.store, self.sink, clock=before), 0)
        self.assertEqual(recover_assignments(self.store, self.sink, clock=now, limit=1), 1)
        self.assertEqual(self.store.get_case(older["case_id"]).version, 2)
        self.assertEqual(recover_assignments(self.store, self.sink, clock=now), 1)
        self.assertEqual(self.store.get_case(newer["case_id"]).version, 2)

    def test_retry_uses_elapsed_time_across_offsets(self):
        d, = self.register()
        start = self.later.astimezone(timezone(timedelta(hours=3)))
        with patch.object(self.store, "assign_case", side_effect=sqlite3.IntegrityError()), self.assertLogs():
            self.assertEqual(recover_assignments(self.store, self.sink, clock=start), 0)
        for seconds, expected in [(29, 0), (30, 1)]:
            now = self.later + timedelta(seconds=seconds)
            self.assertEqual(recover_assignments(self.store, self.sink, clock=now), expected)
        self.assertEqual(self.store.get_case(d.case_id).version, 2)

    def test_corrupt_deadlines_do_not_block_other_escalations(self):
        first, second, valid = [self.register()[0] for _ in range(3)]
        monitor(self.store, self.sink)
        with self.store.transaction(write=True) as db:
            for case, due in [(first, "private-synthetic-marker"), (second, "2026-12-20T09:00:00")]:
                db.execute("UPDATE feedback_case SET due_at=? WHERE case_id=?", (due, case.case_id))
        with self.assertLogs(level="ERROR") as logs:
            monitor(self.store, self.sink, clock=self.later + timedelta(days=2))
        self.assertNotIn("private-synthetic-marker", str(logs.output))
        self.assertEqual(self.store.get_case(valid.case_id).status, "escalated")
        with self.store.transaction() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM feedback_case WHERE version=2").fetchone()[0], 2)

    def test_bad_amqp_timestamp_enters_bounded_recovery(self):
        event = self.event()
        with self.store.transaction(write=True) as db:
            db.execute("UPDATE feedback_case SET created_at=? WHERE case_id=?",
                       ("unparseable", event["case_id"]))
        with self.assertLogs(level="ERROR") as logs:
            for i in range(3):
                recover_assignments(self.store, self.sink, clock=self.later + timedelta(minutes=i),
                                    max_attempts=2)
        self.assertNotIn("unparseable", str(logs.output))
        with self.store.transaction() as db:
            failure = db.execute("SELECT attempts,retry_at FROM assignment_failure").fetchone()
        self.assertEqual(tuple(failure), (2, None))
        self.assertFalse(self.sink.sent)
