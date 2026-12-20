import logging
from threading import Event
from case_processing.memory import RecordingNotifyPort
from consume_cases import consume_batch, consume_dlq
from review_api.outbox import dispatch
from review_api.batch_progress import update_for_review
from message_broker.project_contracts import SchemaValidation, configure_project_contracts
from message_broker.rabbitmq import build_rabbit_broker
import json


def recover_publications(store, review_id=None, *, db=None):
    """Resume via the existing worker. Completed reviews skip inference.

    Only the labeling worker may publish cases.events. Reuse its original
    task, never fabricate a second case or replay a suppressed event.
    """
    if db is None:
        with store.transaction(write=True) as conn:
            return recover_publications(store, review_id, db=conn)
    return db.execute("""
        UPDATE labeling_outbox SET sent=0
        WHERE sent=1 AND (? IS NULL OR review_id=?)
          AND review_id IN (
            SELECT o.review_id FROM case_outbox o JOIN reviews r USING(review_id)
            WHERE r.status='completed' AND o.sent=0 AND o.suppressed=0
          )
    """, (review_id,review_id)).rowcount


def pipeline(store, stop: Event):
    logging.basicConfig()
    validation = SchemaValidation('cases.events')
    # One startup sweep covers jobs acknowledged before recovery was introduced.
    startup = True
    resumed = set()
    while not stop.is_set():
        broker = configure_project_contracts(build_rabbit_broker())
        try:
            if startup:
                recover_publications(store)
                startup = False
            broker.setup()
            producer = broker.connect('api_backend').channel()
            background = broker.connect('background_worker')
            consumer = background.channel()
            failures = background.raw.channel()
            # Renew idle producer connections periodically.
            for _ in range(20):
                dispatch(store, lambda body: producer.basic_publish('reviews.labeling',body))
                notifications = RecordingNotifyPort()
                consume_batch(consumer, validation, store, notifications)
                consume_dlq(consumer, validation, store, notifications)
                drain_failures(failures,store,resumed)
                if stop.wait(1):
                    return
        except Exception as exc:
            logging.error("Ошибка очереди (%s), повтор через 3 с", type(exc).__name__)
            stop.wait(3)
        finally:
            broker.shutdown()


def drain_failures(channel,store,resumed=None):
    """Only acknowledge a terminal message after its job state is durable."""
    if resumed is None:
        resumed = set()
    deferred = []
    try:
        for _ in range(25):
            method, _, body = channel.basic_get(queue='reviews.labeling.dlq',auto_ack=False)
            if method is None:
                return
            try:
                event=json.loads(body)
                key=event['review_id']
                with store.transaction(write=True) as db:
                    original=db.execute('SELECT payload FROM labeling_outbox WHERE review_id=?',(key,)).fetchone()
                    if not original or json.loads(original[0])!=event:
                        raise ValueError('Unknown task')
                    updated = db.execute("""UPDATE reviews SET status='failed',error='Разметка не выполнена'
                                  WHERE review_id=? AND status IN ('queued','awaiting_topics')""",(key,))
                    if updated.rowcount:
                        update_for_review(db, key)
                    # Bound retries for permanently invalid events. The unsent event
                    # remains durable for the next startup even after a second DLQ.
                    if key not in resumed:
                        retry = recover_publications(store, key, db=db)
                    else:
                        retry = 0
                        logging.error("Повторная ошибка публикации. Проверьте case_outbox перед перезапуском.")
                if retry:
                    resumed.add(key)
            except (ValueError,TypeError,KeyError):
                deferred.append(method.delivery_tag)
                logging.warning('Нераспознанное сообщение оставлено в DLQ')
                continue
            channel.basic_ack(delivery_tag=method.delivery_tag)
    finally:
        # Keep malformed items unacknowledged until the rest of the batch is read.
        for tag in deferred:
            channel.basic_nack(delivery_tag=tag, requeue=True)
