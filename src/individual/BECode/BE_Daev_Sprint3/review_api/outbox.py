"""Optional AMQP bridge. REST polling remains the default integration."""
import json
from datetime import datetime
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, field_validator
from typing import Literal
from .contracts import Review
from .privacy import ProtectedText

class LabelingInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    review_id: UUID
    text: ProtectedText = Field(min_length=1, max_length=20000)
    source: Literal["banki_ru", "sravni_ru", "app_store", "google_play", "file_import", "api_batch"]
    rating: int = Field(ge=1, le=5, strict=True)
    published_at: datetime
    batch_id: UUID | None = None

    @field_validator("text")
    @classmethod
    def reject_nul(cls, value):
        if "\x00" in value:
            raise ValueError("invalid review text")
        return value

    def event(self):
        if self.published_at.utcoffset() is None:
            raise ValueError("published_at must include timezone")
        if not self.text.strip():
            raise ValueError("empty review text")
        return self.model_dump(mode="json", exclude_none=True)

def enqueue(store, item):
    with store.transaction(write=True) as db:
        return enqueue_in_transaction(store, db, item)


def enqueue_in_transaction(store, db, item):
    event = item.event()
    review = Review(review_id=str(item.review_id), text=item.text, rating=item.rating, published_at=item.published_at)
    inserted = store.insert(db, review, source=item.source)
    if not inserted:
        existing = Review.model_validate_json(store.row(db, review.review_id)["payload"])
        if existing != review:
            from .store import Conflict
            raise Conflict("review_id already has different data")
    payload = json.dumps(event, ensure_ascii=False, sort_keys=True)
    row = db.execute("SELECT payload FROM labeling_outbox WHERE review_id=?", (review.review_id,)).fetchone()
    # A review can belong to several uploads. Its first delivery keeps its original batch.
    if row and (json.loads(row[0]) | {'batch_id': None}) != (event | {'batch_id': None}):
        from .store import Conflict
        raise Conflict("review_id already has different event")
    if not row:
        db.execute("INSERT INTO labeling_outbox(review_id,payload) VALUES (?,?)", (review.review_id,payload))
        if not inserted:
            # This review may have completed through REST before AMQP was requested.
            store.stage_case_events(db, review.review_id)
    return store.job(store.row(db, review.review_id))


def dispatch(store, publish, limit=100):
    # One dispatcher only. Crash after publish before marking sent can duplicate delivery.
    with store.transaction() as db:
        rows = db.execute("SELECT review_id,payload FROM labeling_outbox WHERE sent=0 ORDER BY review_id LIMIT ?", (limit,)).fetchall()
    count = 0
    for row in rows:
        publish(json.loads(row["payload"]))
        with store.transaction(write=True) as db:
            db.execute("UPDATE labeling_outbox SET sent=1 WHERE review_id=?", (row["review_id"],))
        count += 1
    return count
