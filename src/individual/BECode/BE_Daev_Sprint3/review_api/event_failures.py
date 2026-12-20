"""Redacted case event ledger. The registered case remains the only source of work."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import logging
from uuid import UUID

logger = logging.getLogger("isfeed.bg")
logger.setLevel(logging.INFO)


def safe_id(value):
    if not isinstance(value, (str, UUID)):
        return None
    try:
        canonical = str(UUID(str(value)))
        return canonical if canonical == str(value).lower() else None
    except ValueError:
        return None


def audit(queue, result, case_id, *, reason="-", attempt=1, elapsed_ms=0, key="-", error=False):
    logger.log(logging.ERROR if error else logging.INFO,
               "at=%s component=bg queue=%s case_id=%s fingerprint=%s reason=%s attempt=%s result=%s duration_ms=%.2f",
               datetime.now(timezone.utc).isoformat(), queue or "bg", safe_id(case_id) or "-", key,
               reason, attempt, result, elapsed_ms)


def fingerprint(body):
    return sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def identity(case_id, review_id, occurred_at, direction):
    # Compare optional routing and the instant, never store arbitrary strings from the wire.
    return fingerprint([case_id, review_id, occurred_at.astimezone(timezone.utc).isoformat(), direction])


def record_failure(store, key, case_id, queue, reason, max_attempts):
    now = datetime.now(timezone.utc)
    retry = now + timedelta(seconds=30) if reason == "missing" and max_attempts > 1 else None
    with store.transaction(write=True) as db:
        db.execute("""
            INSERT INTO case_event_failure(fingerprint,case_id,queue_name,reason,attempts,failed_at,retry_at,result)
            VALUES(?,?,?,?,1,?,?,?) ON CONFLICT(fingerprint) DO NOTHING
        """, (key, safe_id(case_id), queue, reason, now.isoformat(), retry and retry.isoformat(),
              "waiting" if retry else "quarantine"))
        return db.execute("SELECT attempts,result FROM case_event_failure WHERE fingerprint=?", (key,)).fetchone()


def reconcile_registrations(store, now, max_attempts, limit):
    """Late registration is possible for external senders. Never reconstruct a case from the wire."""
    now = now.astimezone(timezone.utc)
    results = []
    with store.transaction(write=True) as db:
        rows = db.execute("""
            SELECT f.*, c.review_id, c.created_at, c.direction
            FROM case_event_failure f LEFT JOIN feedback_case c USING(case_id)
            WHERE f.retry_at<=? ORDER BY f.retry_at,f.fingerprint LIMIT ?
        """, (now.isoformat(), limit)).fetchall()
        for row in rows:
            key, cid = row["fingerprint"], row["case_id"]
            attempt = row["attempts"] + 1
            reason, result, retry = "missing", "quarantine", None
            if row["review_id"] is not None:
                reason = "mismatch"
                try:
                    created = datetime.fromisoformat(row["created_at"])
                    if created.utcoffset() is not None and any(
                        identity(cid, row["review_id"], created, direction) == key
                        for direction in (None, row["direction"])
                    ):
                        # Hand off to the ordinary registered-case sweep (including suppression and SLA).
                        reason, result = "registered", "resolved"
                except (TypeError, ValueError, OverflowError):
                    reason = "invalid_snapshot"
            elif attempt < max_attempts:
                result, retry = "waiting", (now + timedelta(seconds=30)).isoformat()
            db.execute("""
                UPDATE case_event_failure SET attempts=?,reason=?,failed_at=?,retry_at=?,result=?
                WHERE fingerprint=?
            """, (attempt, reason, now.isoformat(), retry, result, key))
            results.append((result, cid, reason, attempt, key))
    for result, cid, reason, attempt, key in results:
        audit("db", result, cid, reason=reason, attempt=attempt, key=key, error=result != "resolved")
