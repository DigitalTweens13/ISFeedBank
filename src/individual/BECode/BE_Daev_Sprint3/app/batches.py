"""W02. One ReviewBatch, one transaction and one outbox entry per distinct review."""
import hashlib
import json
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import ValidationError

from packages.contracts.pydantic.api import BatchReport, BatchStatusDto, ReviewBatch
from review_api.access import Actor
from review_api.batch_progress import update_batch
from review_api.outbox import LabelingInput, enqueue_in_transaction
from review_api.store import Conflict

router = APIRouter(prefix='/api/v1', tags=['feedback'])


def stable_id(parts):
    # Same UTF-8 bytes and UUID bits as prepareBatch in the existing web client.
    raw = json.dumps(parts, ensure_ascii=False, separators=(',', ':')).encode()
    digest = bytearray(hashlib.sha256(raw).digest()[:16])
    digest[6] = (digest[6] & 15) | 128
    digest[8] = (digest[8] & 63) | 128
    return UUID(bytes=bytes(digest))


def invalid(line, message, kind='value_error'):
    return HTTPException(422, [{'loc': ['body', 'reviews', str(line - 1)],
                                'msg': message, 'type': kind}])


def prepare(batch, batch_id):
    items = []
    seen = set()
    for line, review in enumerate(batch.reviews, 1):
        source = review.source or 'file_import'
        external = review.external_id
        if external is None:
            external = str(stable_id([str(batch_id), line]))
        key = stable_id(['ISFeedBank', source, external])
        if not external.strip() or not review.text.strip() or key in seen:
            raise invalid(line, 'Пустой текст или некорректный идентификатор')
        seen.add(key)
        try:
            item = LabelingInput(review_id=key, text=review.text, source=source,
                                 published_at=review.published_at, rating=review.rating)
        except ValidationError:
            raise invalid(line, 'Проверьте источник и данные отзыва') from None
        items.append(item)
    return items


@router.post('/feedback/batches', status_code=202, operation_id='uploadFeedbackBatch')
def upload(batch: ReviewBatch, actor: Actor, request: Request) -> BatchReport:
    actor.require('cx_analyst')
    # Resolve the batch before deriving missing external IDs. A retry may
    # supply the previously returned batch_id even when the first POST didn't.
    batch_id = batch.batch_id or stable_id(['ISFeedBank.batch', [
        [r.source or 'file_import', r.external_id, r.text, r.rating, r.published_at.isoformat()]
        for r in batch.reviews
    ]])
    items = prepare(batch, batch_id)
    keys = [str(item.review_id) for item in items]
    key = str(batch_id)
    store = request.app.state.store
    with store.transaction(write=True) as db:
        existing = db.execute('SELECT 1 FROM review_batch WHERE batch_id=?', (key,)).fetchone()
        if existing:
            prior = db.execute('SELECT review_id FROM review_batch_item WHERE batch_id=? ORDER BY position',
                               (key,)).fetchall()
            if [r[0] for r in prior] != keys:
                raise HTTPException(422, [{'loc': ['body', 'batch_id'], 'msg': 'Номер пакета занят', 'type': 'batch_conflict'}])
        else:
            db.execute("""INSERT INTO review_batch(batch_id, state, received_at, accepted_count,
                           rejected_count, progress, markup_queued)
                          VALUES (?, 'received', CURRENT_TIMESTAMP, ?, 0, 0, TRUE)""", (key, len(items)))
        for line, item in enumerate(items, 1):
            item.batch_id = batch_id
            try:
                enqueue_in_transaction(store, db, item)
            except Conflict:
                raise invalid(line, 'Данные отзыва изменились', 'review_conflict') from None
        if not existing:
            db.executemany('INSERT INTO review_batch_item(batch_id, position, review_id) VALUES (?,?,?)',
                           [(key, line, review_id) for line, review_id in enumerate(keys, 1)])
            if getattr(db, 'postgres', False):
                db.execute("""UPDATE public.review r SET first_batch_id=?
                              FROM panel.reviews p JOIN panel.review_batch_item b USING(review_id)
                              WHERE b.batch_id=? AND p.uid=r.review_id AND r.first_batch_id IS NULL""", (key, key))
            update_batch(db, key)
    return BatchReport(batch_id=batch_id, accepted=len(items), rejected=0, warnings=[], markup_queued=True)


@router.get('/review-batches/{batch_id}', operation_id='getReviewBatchStatus')
def status(batch_id: UUID, actor: Actor, request: Request) -> BatchStatusDto:
    actor.require('cx_analyst')
    with request.app.state.store.transaction() as db:
        row = db.execute("""SELECT state, progress FROM review_batch WHERE batch_id=?
                            AND EXISTS (SELECT 1 FROM review_batch_item WHERE batch_id=?)""",
                         (str(batch_id), str(batch_id))).fetchone()
    if row is None:
        raise HTTPException(404, 'Пакет не найден')
    return BatchStatusDto(batch_id=batch_id, state=row['state'], progress=row['progress'])
