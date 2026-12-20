"""F04–06, F29, R01, R08. Exercise the mounted client endpoint and real outbox."""
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.pipeline import drain_failures
from app.site import panel
from review_api.store import Store
from tests.test_api import session_headers

UPLOAD = "/api/v1/feedback/batches"
STATUS = "/api/v1/review-batches/"
ROW = dict(external_id="a", rating=3, text="Напишите на test@example.invalid",
           author="Private", published_at="2026-12-01T10:00:00+03:00")


def submit(c, rows, **fields):
    return c.post(UPLOAD, json=dict(reviews=rows, **fields), headers=session_headers(c, "cx_analyst"))


def check_batch(store, reopen):
    with TestClient(panel(store)) as c:
        data = [ROW, dict(ROW, external_id="b")]
        with ThreadPoolExecutor(2) as pool:
            responses = list(pool.map(lambda _: submit(c, data), range(2)))
        assert all(r.status_code == 202 for r in responses)
        assert responses[0].json() == responses[1].json()
        batch = responses[0].json()["batch_id"]
        with store.transaction() as db:
            keys = [r[0] for r in db.execute("SELECT review_id FROM review_batch_item WHERE batch_id=? ORDER BY position", (batch,))]
            for key in keys:
                event = db.execute("SELECT payload FROM labeling_outbox WHERE review_id=?", (key,)).fetchone()[0]
                assert "Private" not in event and "example.invalid" not in event
                assert "example.invalid" not in store.row(db, key)["payload"]
            if getattr(db, "postgres", False):
                assert db.execute("SELECT COUNT(*) FROM public.review WHERE first_batch_id=?", (batch,)).fetchone()[0] == 2

        def verify(client, state, progress):
            result = client.get(STATUS + batch, headers=session_headers(client, "cx_analyst"))
            assert result.json() == dict(batch_id=batch, state=state, progress=progress)

        verify(c, "queued", 0)
        first, second = keys
        store.annotate(first, [])
        verify(c, "labeling", 0)
        store.assign(first, [])
        verify(c, "labeling", 50)
    restarted = reopen()
    with TestClient(panel(restarted)) as c:
        verify(c, "labeling", 50)
        restarted.annotate(second, [])
        restarted.assign(second, [])
        verify(c, "done", 100)
        assert submit(c, data).json() == responses[0].json()
        verify(c, "done", 100)


def test_progress(tmp_path):
    store = Store(tmp_path / "intake.sqlite")
    check_batch(store, lambda: Store(store.path))


def test_atomic_conflict_and_validation(tmp_path):
    store = Store(tmp_path / "atomic.sqlite")
    with TestClient(panel(store)) as c:
        batch = submit(c, [ROW]).json()["batch_id"]
        other = dict(ROW, external_id="new")
        conflict = submit(c, [other, dict(ROW, text="Изменённый текст")])
        assert conflict.status_code == 422
        issue, = conflict.json()["detail"]
        assert issue["type"] == "review_conflict" and issue["loc"][-1] == "1"
        assert submit(c, [other], batch_id=batch).status_code == 422
        for bad in ([], [ROW] * 1001, [ROW, ROW], [dict(ROW, text="invalid\x00text")], [dict(ROW, source="unknown")],
                    [dict(ROW, rating=True)], [dict(ROW, published_at="2026-01-01")]):
            assert submit(c, bad).status_code == 422
        with store.transaction() as db:
            for table in ("reviews", "review_batch", "review_batch_item", "labeling_outbox"):
                assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 1
        anonymous = [{k: v for k, v in ROW.items() if k != "external_id"}] * 2
        report = submit(c, anonymous).json()
        assert submit(c, anonymous, batch_id=report["batch_id"]).json() == report


def test_sqlite_batch_constraints(tmp_path):
    store = Store(tmp_path / "constraints.sqlite")
    with store.transaction(write=True) as db:
        with pytest.raises(sqlite3.IntegrityError, match="Invalid batch"):
            db.execute("INSERT INTO review_batch(batch_id,state,received_at,accepted_count,progress,markup_queued) "
                       "VALUES ('bad','unknown',CURRENT_TIMESTAMP,1,0,1)")
        db.execute("INSERT INTO review_batch(batch_id,state,received_at,accepted_count,progress,markup_queued) "
                   "VALUES ('ok','queued',CURRENT_TIMESTAMP,1,0,1)")
        for progress in (-1, 101):
            with pytest.raises(sqlite3.IntegrityError, match="Invalid batch"):
                db.execute("UPDATE review_batch SET progress=?", (progress,))


def test_labeling_failure_committed_before_ack(tmp_path):
    store = Store(tmp_path / "fail.sqlite")
    with TestClient(panel(store)) as c:
        keys = [submit(c, [ROW], batch_id=str(uuid4())).json()["batch_id"] for _ in range(2)]
        with store.transaction() as db:
            payload, = db.execute("SELECT payload FROM labeling_outbox").fetchall()
        queue = iter([(SimpleNamespace(delivery_tag=1), None, payload[0]), (None, None, None)])
        seen = []

        def ack(delivery_tag):
            for key in keys:
                result = c.get(STATUS + key, headers=session_headers(c, "cx_analyst"))
                seen.append((result.json()["state"], result.json()["progress"]))

        drain_failures(SimpleNamespace(basic_get=lambda **_: next(queue), basic_ack=ack), store)
        assert seen == [("failed", 100)] * 2
