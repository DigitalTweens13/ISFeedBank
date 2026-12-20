"""Measure REST-style registration and the deployed five-second BG cadence on SQLite.

The synthetic labels are supplied directly. No transport or model timings are inferred.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from app.workflow import monitor
from case_processing.memory import RecordingNotifyPort
from review_api.contracts import Assignment, Fragment, Review
from review_api.store import Store


def run(path):
    store = Store(path)
    sink = RecordingNotifyPort()
    received = {}
    text = "Карта заблокирована. Приложение не работает."
    for i in range(500):
        rid = f"synthetic-{i}"
        received[rid] = monotonic()
        store.submit(Review(review_id=rid, text=text, published_at=datetime.now(timezone.utc)))
        store.annotate(rid, [Fragment(fragment_id=rid, review_id=rid, start=0, end=len(text),
                                      sentiment="negative", text=text)])
        topics = ["102", "108"] if i % 10 == 0 else ["102"]
        store.assign(rid, [Assignment(fragment_id=rid, topic_id=t, complaint_id=None) for t in topics])

    # Measure an initial backlog. Round completion up to the end of the batch
    # in which the last case for a review was assigned.
    finished = {}
    for _ in range(6):
        sleep(5)  # app.serve waits five seconds between deadline ticks
        monitor(store, sink)
        with store.transaction() as db:
            rows = db.execute("""SELECT review_id FROM feedback_case GROUP BY review_id
                                 HAVING COUNT(*)=COUNT(owner_id) AND COUNT(*)=COUNT(due_at)""").fetchall()
        observed = monotonic()
        for row in rows:
            finished.setdefault(row["review_id"], observed)
    assert finished.keys() == received.keys()
    assert len(sink.sent) == len({n.case_id for n in sink.sent}) == 550
    durations = [finished[rid] - start for rid, start in received.items()]
    print(f"SQLite, 500 reviews, 550 cases: median={median(durations):.3f}s max={max(durations):.3f}s")
    assert median(durations) <= 300 and max(durations) <= 900

    with store.transaction() as db:
        deadlines = [datetime.fromisoformat(r[0]) for r in db.execute("SELECT due_at FROM feedback_case")]
    # Controlled time here tests SLA arithmetic, not 24 hours of elapsed wall time.
    clock = max(deadlines) + timedelta(seconds=5)
    assert clock - min(deadlines) <= timedelta(minutes=5)
    start = monotonic()
    monitor(store, sink, clock=clock)
    with store.transaction() as db:
        total = db.execute("""SELECT COUNT(*) FROM feedback_case WHERE status='escalated'
                              AND escalated_at=? AND version=3""", (clock.isoformat(),)).fetchone()[0]
    assert total == 550
    print(f"Escalated {total}, simulated lag <= {(clock-min(deadlines)).total_seconds():.3f}s, "
          f"sweep wall time={monotonic()-start:.3f}s")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        run(Path(tmp) / "load.sqlite")
