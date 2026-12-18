import pytest
from message_broker import build_feedback_broker
from message_broker.project_contracts import configure_project_contracts
from message_broker.core import MessageValidationError
from uuid import uuid4

def test_shared_contracts():
    broker = configure_project_contracts(build_feedback_broker())
    api = broker.connect('api_backend').channel()
    worker = broker.connect('labeling_worker').channel()
    bg = broker.connect('background_worker').channel()
    task = dict(review_id=str(uuid4()), text='Отзыв', source='banki_ru', rating=1, published_at='2026-12-19T00:00:00Z')
    api.basic_publish('reviews.labeling', task)
    delivery = worker.basic_get('reviews.labeling')
    assert delivery.message.body == task
    worker.basic_ack(delivery.delivery_tag)
    event = dict(event_type='case_created', case_id=str(uuid4()), review_id=task['review_id'], occurred_at=task['published_at'])
    worker.basic_publish('cases.events', event)
    assert bg.basic_get('cases.events').message.body == event
    for bad in [dict(task, review_id='bad'), dict(task, source='collector'), dict(task, extra=True)]:
        with pytest.raises(MessageValidationError): api.basic_publish('reviews.labeling', bad)
    with pytest.raises(MessageValidationError): worker.basic_publish('cases.events', dict(event,event_type='case.created'))
