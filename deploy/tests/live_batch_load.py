"""Ц1. Local ML, actual AMQP, fresh PostgreSQL. No external inference or simulated clock."""
import os
from statistics import median
import sys
from threading import Event, Thread
from time import monotonic, sleep

import httpx
from app.pipeline import pipeline
from app.workflow import monitor
from case_processing.memory import RecordingNotifyPort
from case_dlq_check import isolated, PRIMARY, DLQ
from e2e import isolated_site, process
from review_api.outbox import dispatch
from review_api.postgres import PostgresStore

N = 500
ROWS = [
    dict(external_id=f"control-{i}", published_at="2026-12-18T12:00:00+03:00", rating=2,
         text=("Карта заблокирована. Мобильное приложение не работает. Ипотеку одобрили быстро."
               if i % 2 else "Карту заблокировали. В мобильное приложение невозможно войти."))
    for i in range(N)
]


def run():
    with isolated() as (store, broker):
        with isolated_site(store), httpx.Client(base_url=os.environ["ISFEED_API"], timeout=30, trust_env=False) as c:
            grant = c.post("demo/session", json={"role": "cx_analyst"}).raise_for_status().json()
            c.headers["Authorization"] = "Bearer " + grant["access_token"]
            start = monotonic()
            accepted = c.post("feedback/batches", json={"reviews": ROWS})
            assert accepted.status_code == 202, accepted.status_code
            batch = accepted.json()
            assert batch["accepted"] == N
            status = "review-batches/" + batch["batch_id"]
            assert c.get(status).json()["state"] == "queued"
            print(f"202 in {monotonic()-start:.3f}s", flush=True)
            c.delete("demo/session").raise_for_status()
            api = broker.connect("api_backend")
            producer = api.channel()
            assert dispatch(store, lambda task: producer.basic_publish("reviews.labeling", task), limit=50) == 50
            api.close()
        # The HTTP server has stopped with 50 jobs queued and 450 durable outbox records.
        db = PostgresStore(os.environ["PANEL_TEST_DATABASE_URL"])
        with isolated_site(db) as (_, out, tmp), process(
            [sys.executable, "-m", "ml_worker"], out / "worker.log", os.environ
        ) as worker:
            reader = broker.connect("background_worker")
            bg = reader.channel()
            while True:
                assert worker.poll() is None and monotonic()-start < 120, "Missing first case"
                delivery = bg.basic_get(PRIMARY)
                if delivery:
                    bg.basic_nack(delivery.delivery_tag, requeue=False)
                    assert any(q.name == DLQ and q.ready for q in broker.stats())
                    reader.close()
                    break
                sleep(.1)

            stop = Event()
            thread = Thread(target=pipeline, args=(db, stop), daemon=True)
            thread.start()
            samples = {}
            tick = monotonic()
            try:
                while monotonic()-start <= 900:
                    assert worker.poll() is None and thread.is_alive()
                    if monotonic() >= tick:
                        monitor(db, RecordingNotifyPort())
                        tick = monotonic() + 5
                    with db.transaction() as conn:
                        rows = conn.execute("""
                            SELECT review_id FROM feedback_case
                            GROUP BY review_id HAVING COUNT(*)=2
                            AND COUNT(DISTINCT topic_id)=2 AND bool_and(topic_id IN ('102','108'))
                            AND bool_and(owner_id IS NOT NULL AND owner_id=target_owner_id
                                AND version=2 AND due_at IS NOT NULL
                                AND due_at=created_at+reaction_hours*interval '1 hour')
                        """).fetchall()
                        state = conn.execute("SELECT state,progress FROM review_batch").fetchone()
                    elapsed = monotonic()-start
                    for row in rows:
                        samples.setdefault(row[0], elapsed)
                    if state["state"] == "failed":
                        raise AssertionError("Labeling failed")
                    if state["state"] == "done" and len(samples) == N:
                        break
                    sleep(.25)
            finally:
                stop.set()
                thread.join(10)
            with db.transaction() as conn:
                expected = {r[0] for r in conn.execute("SELECT review_id FROM review_batch_item")}
                assert conn.execute("SELECT COUNT(*) FROM case_history").fetchone()[0] == N * 4
                assert conn.execute("SELECT COUNT(*) FROM case_outbox WHERE sent=1").fetchone()[0] == N * 2
                assert conn.execute("SELECT COUNT(*) FROM review_topic WHERE topic_id='105' AND sentiment='positive'").fetchone()[0] == N // 2
            assert len(expected) == N and samples.keys() == expected, f"Missing {N-len(samples)} reviews"
            assert state["state"] == "done" and state["progress"] == 100
            assert not any(q.ready for q in broker.stats())
            if path := os.environ.get("TEST_TIMINGS_CSV"):
                with open(path, "x", encoding="utf-8") as file:
                    print("review_id,elapsed_seconds", file=file)
                    for key, seconds in sorted(samples.items()):
                        print(f"{key},{seconds:.6f}", file=file)
            times = list(samples.values())
            print(f"{N} reviews, {N*2} cases, 1 DLQ, 0 missing, median={median(times):.3f}s max={max(times):.3f}s")
            assert median(times) <= 300 and max(times) <= 900


if __name__ == "__main__":
    run()
