"""The caller owns the transaction for both job state and progress."""


def refresh_batch(db, batch_id):
    counts = dict((r[0], r[1]) for r in db.execute("""
        SELECT status, count(*) FROM review_batch_item JOIN reviews USING (review_id)
        WHERE batch_id=? GROUP BY status
    """, (batch_id,)))
    size = sum(counts.values())
    finished = counts.get("completed", 0) + counts.get("failed", 0)
    if "failed" in counts:
        state = "failed"
    elif finished == size:
        state = "done"
    elif "awaiting_topics" in counts or finished:
        state = "labeling"
    else:
        state = "queued"
    db.execute("UPDATE review_batch SET state=?, progress=? WHERE batch_id=?",
               (state, finished * 100 // size, batch_id))


def refresh_review(db, review_id):
    for row in db.execute("SELECT batch_id FROM review_batch_item WHERE review_id=?", (review_id,)).fetchall():
        refresh_batch(db, row[0])
