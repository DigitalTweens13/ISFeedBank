import pytest
from uuid import uuid4
from review_api.store import Store
from review_api.outbox import LabelingInput, enqueue, dispatch

def test_bridge(tmp_path):
    pytest.importorskip('message_broker')
    from message_broker import build_feedback_broker
    from message_broker.project_contracts import configure_project_contracts
    broker=configure_project_contracts(build_feedback_broker())
    api=broker.connect('api_backend').channel()
    worker=broker.connect('labeling_worker').channel()
    store=Store(tmp_path/'db.sqlite')
    task=LabelingInput(review_id=uuid4(),text='Отзыв',source='api_batch',rating=1,published_at='2026-12-19T00:00:00Z')
    enqueue(store,task)
    assert dispatch(store,lambda e: api.basic_publish('reviews.labeling',e))==1
    delivery=worker.basic_get('reviews.labeling')
    assert delivery.message.body==task.event()
    worker.basic_ack(delivery.delivery_tag)
