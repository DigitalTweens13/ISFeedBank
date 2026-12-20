"""Atomic ReviewBatch intake with stable IDs shared with the existing web client."""
from hashlib import sha256
import json
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import ValidationError

from packages.contracts.pydantic.api import BatchReport, BatchStatusDto, ReviewBatch
from review_api.access import Actor
from review_api.batch_progress import refresh_batch
from review_api.contracts import Evidence
from review_api.outbox import LabelingInput, stage
from review_api.responses import errors
from review_api.store import Conflict

router = APIRouter(prefix="/api/v1", tags=["feedback"])


def stable_id(parts):
    data = json.dumps(parts, ensure_ascii=False, separators=(",", ":")).encode()
    raw = bytearray(sha256(data).digest()[:16])
    raw[6] = 128 | (raw[6] & 15)
    raw[8] = 128 | (raw[8] & 63)
    return UUID(bytes=bytes(raw))


def reject(index, message, kind="value_error"):
    return HTTPException(422, [{"loc": ["body", "reviews", str(index)], "msg": message, "type": kind}])


def tasks(batch, batch_id):
    seen = set()
    for index, row in enumerate(batch.reviews):
        source = row.source or "file_import"
        external = row.external_id
        if external is None:
            external = str(stable_id([str(batch_id), index + 1]))
        key = stable_id(["ISFeedBank", source, external])
        if key in seen or not external.strip() or not row.text.strip() or "\x00" in row.text:
            raise reject(index, "Проверьте текст и уникальность идентификатора")
        seen.add(key)
        try:
            yield LabelingInput(review_id=key, batch_id=batch_id, source=source,
                                text=row.text, published_at=row.published_at, rating=row.rating)
        except ValidationError:
            raise reject(index, "Проверьте источник и данные отзыва") from None


@router.post("/feedback/batches", status_code=202, operation_id="uploadFeedbackBatch",
             responses=errors(401, 403, 422))
def upload(batch: ReviewBatch, actor: Actor, request: Request) -> BatchReport:
    actor.require("cx_analyst")
    key = batch.batch_id or stable_id(["ISFeedBank.batch", [
        [r.source or "file_import", r.external_id, r.text, r.rating, r.published_at.isoformat()]
        for r in batch.reviews
    ]])
    bid = str(key)
    items = list(tasks(batch, key))
    ids = [str(item.review_id) for item in items]
    store = request.app.state.store
    with store.transaction(write=True) as db:
        inserted = db.execute("""
            INSERT INTO review_batch(batch_id, state, received_at, accepted_count, rejected_count,
                                     progress, markup_queued)
            VALUES (?, 'received', CURRENT_TIMESTAMP, ?, 0, 0, TRUE) ON CONFLICT(batch_id) DO NOTHING
        """, (bid, len(ids))).rowcount
        if not inserted:
            existing = db.execute("SELECT review_id FROM review_batch_item WHERE batch_id=? ORDER BY position",
                                  (bid,)).fetchall()
            if ids != [row[0] for row in existing]:
                raise HTTPException(422, [{"loc": ["body", "batch_id"], "msg": "Номер пакета занят",
                                           "type": "batch_conflict"}])
        for index, item in enumerate(items):
            try:
                stage(store, db, item)
            except Conflict:
                raise reject(index, "Данные отзыва изменились", "review_conflict") from None
        if inserted:
            db.executemany("INSERT INTO review_batch_item(batch_id,position,review_id) VALUES (?,?,?)",
                           [(bid, pos, rid) for pos, rid in enumerate(ids, 1)])
            if getattr(db, "postgres", False):
                db.execute("""
                    UPDATE public.review SET first_batch_id=? WHERE first_batch_id IS NULL AND review_id IN
                    (SELECT uid FROM panel.reviews JOIN panel.review_batch_item USING(review_id) WHERE batch_id=?)
                """, (bid, bid))
            refresh_batch(db, bid)
    return BatchReport(batch_id=key, accepted=len(ids), rejected=0, warnings=[], markup_queued=True)


@router.get("/review-batches/{batch_id}", operation_id="getReviewBatchStatus",
            responses=errors(401, 403, 404, 422))
def progress(batch_id: UUID, actor: Actor, request: Request) -> BatchStatusDto:
    actor.require("cx_analyst")
    with request.app.state.store.transaction() as db:
        row = db.execute("""
            SELECT state, progress FROM review_batch WHERE batch_id=?
            AND batch_id IN (SELECT batch_id FROM review_batch_item)
        """, (str(batch_id),)).fetchone()
    if not row:
        raise HTTPException(404, "Пакет не найден")
    return BatchStatusDto(batch_id=batch_id, state=row["state"], progress=row["progress"])


@router.get("/panel/evidence/{job_id}", responses=errors(401, 403, 404, 409, 422))
def evidence(job_id: str, actor: Actor, request: Request) -> Evidence:
    actor.require("cx_analyst")
    store = request.app.state.store
    return Evidence(fragments=store.get_fragments(job_id), assignments=store.get_assignments(job_id))
