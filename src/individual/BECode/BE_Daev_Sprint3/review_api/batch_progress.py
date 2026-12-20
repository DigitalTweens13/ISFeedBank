"""Update the durable batch status in the transaction changing a review."""


def update_batch(db, batch_id):
    counts = {row[0]: row[1] for row in db.execute("""
        SELECT r.status, count(*) FROM review_batch_item b
        JOIN reviews r USING(review_id) WHERE b.batch_id=? GROUP BY r.status
    """, (batch_id,))}
    total = sum(counts.values())
    done = counts.get('completed', 0)
    failed = counts.get('failed', 0)
    if failed:
        state = 'failed'
    elif done == total:
        state = 'done'
    elif done or counts.get('awaiting_topics'):
        state = 'labeling'
    else:
        state = 'queued'
    db.execute("UPDATE review_batch SET state=?, progress=? WHERE batch_id=?",
               (state, (done + failed) * 100 // total, batch_id))


def update_for_review(db, review_id):
    batches = db.execute("SELECT batch_id FROM review_batch_item WHERE review_id=?", (review_id,)).fetchall()
    for row in batches:
        update_batch(db, row[0])
