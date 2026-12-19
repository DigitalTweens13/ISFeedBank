import json
import sqlite3
from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4, uuid5
import pytest
from fastapi.testclient import TestClient
from review_api.app import create_app
from review_api.store import Store
from review_api.outbox import dispatch

@pytest.fixture
def client(tmp_path):
    store=Store(tmp_path/'test.db')
    with TestClient(create_app(store)) as c: yield c,store

def fixture(name): return json.loads((Path(__file__).parents[1]/'examples'/f'{name}.json').read_text(encoding='utf-8'))

def test_rest(client):
    c,_=client
    for prefix in ('','previous-'):
        review=fixture(prefix+'review'); j=review['review_id']; path=f'/api/v1/jobs/{j}'
        assert c.post('/api/v1/reviews',json=review).status_code==202
        assert c.get(path+'/result').status_code==409
        assert c.put(path+'/fragments',json=fixture(prefix+'fragments')).status_code==200
        assert c.put(path+'/assignments',json=fixture(prefix+'assignments')).status_code==200
        assert c.put(path+'/assignments',json=fixture(prefix+'assignments')).status_code==200
        assert c.get(path+'/result').status_code==200
        assert c.get(path+'/case-events').json() == []
    assert c.get('/api/v1/analytics/dashboard',params=dict(date_from='2026-06-20',date_to='2026-06-20',topic_id='transfers')).json()==fixture('analytics')

def test_outbox(client):
    c,s=client
    event=dict(review_id=str(uuid4()),text='Обезличенный отзыв',source='api_batch',rating=1,published_at='2026-12-19T00:00:00Z')
    assert c.post('/api/v1/labeling-tasks',json=event).status_code==202
    assert c.post('/api/v1/labeling-tasks',json=event).status_code==202
    assert c.post('/api/v1/labeling-tasks',json=dict(event,text='changed')).status_code==409
    def fail(e): raise RuntimeError('broker unavailable')
    with pytest.raises(RuntimeError): dispatch(s,fail)
    sent=[]
    assert dispatch(s,sent.append)==1
    assert sent[0]['review_id']==event['review_id']
    assert dispatch(s,sent.append)==0

def test_invalid(client):
    c,_=client
    assert c.post('/api/v1/labeling-tasks',json={}).status_code==422
    assert c.get('/api/v1/jobs/missing').status_code==404


def prepare_annotation(c, *, via_amqp=True):
    review_id = str(uuid4())
    task = dict(review_id=review_id, text="АБВГДЕ", source="api_batch", rating=2,
                published_at="2026-12-19T15:00:00Z")
    if via_amqp:
        assert c.post("/api/v1/labeling-tasks", json=task).status_code == 202
    else:
        review = {k: v for k, v in task.items() if k != "source"}
        assert c.post("/api/v1/reviews", json=review).status_code == 202
    path = f"/api/v1/jobs/{review_id}"
    sentiments = ["negative", "negative", "positive", "negative", "positive", "negative"]
    topics = ["101", "101", "101", "102", "103", None]
    fragments = [dict(review_id=review_id, fragment_id=f"{review_id}-{i}", start=i, end=i + 1,
                      text=task["text"][i], sentiment=sentiment)
                 for i, sentiment in enumerate(sentiments)]
    assignments = [dict(fragment_id=f["fragment_id"], topic_id=topic, complaint_id=None)
                   for f, topic in zip(fragments, topics)]
    assert c.put(path + "/fragments", json=fragments).status_code == 200
    return task, path, assignments


def test_case_events_are_stable_across_retries_and_restarts(client):
    c, store = client
    task, path, assignments = prepare_annotation(c)
    events = path + "/case-events"
    assert c.get(events).status_code == 409
    assert c.put(path + "/assignments", json=assignments).json()["status"] == "completed"
    pending = c.get(events).json()
    drafts = c.get(path + "/result").json()["case_drafts"]
    assert [e["direction"] for e in pending] == [d["topic_id"] for d in drafts] == ["101", "102"]
    for event in pending:
        assert set(event) == {"event_type", "case_id", "review_id", "occurred_at", "direction"}
        assert event["event_type"] == "case_created"
        assert event["review_id"] == task["review_id"]
        assert UUID(event["case_id"]) == uuid5(UUID(task["review_id"]), event["direction"])
        assert datetime.fromisoformat(event["occurred_at"]).utcoffset() is not None
    assert Store(store.path).pending_case_events(task["review_id"]) == pending
    case_id = pending[0]["case_id"]
    assert c.put(f"/api/v1/jobs/{uuid4()}/case-events/{case_id}/published").status_code == 404
    for _ in range(2):
        response = c.put(f"{events}/{case_id}/published")
        assert response.status_code == 200
        assert response.json() == {"case_id": case_id, "published": True}
    assert c.post("/api/v1/labeling-tasks", json=task).status_code == 202
    assert c.put(path + "/assignments", json=assignments[::-1]).status_code == 200
    assert c.get(events).json() == pending[1:]
    assert c.put(f"{events}/{pending[1]['case_id']}/published").status_code == 200
    assert c.get(events).json() == []
    assert c.get(path + "/result").json()["case_drafts"] == drafts


def test_case_outbox_failure_rolls_back_completion(client):
    c, store = client
    _, path, assignments = prepare_annotation(c)
    with store.transaction(write=True) as db:
        db.execute("""CREATE TRIGGER reject_event BEFORE INSERT ON case_outbox
                      WHEN NEW.topic_id = '102' BEGIN SELECT RAISE(ABORT, 'outbox unavailable'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="outbox unavailable"):
        c.put(path + "/assignments", json=assignments)
    assert c.get(path).json()["status"] == "awaiting_topics"
    with store.transaction() as db:
        assert db.execute("SELECT COUNT(*) FROM case_outbox").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(topic_id) FROM fragments").fetchone()[0] == 0


def test_rest_review_only_stages_events_when_amqp_requested(client):
    c, _ = client
    task, path, assignments = prepare_annotation(c, via_amqp=False)
    assert c.put(path + "/assignments", json=assignments).status_code == 200
    assert c.get(path + "/case-events").json() == []
    assert c.post("/api/v1/labeling-tasks", json=task).status_code == 202
    assert len(c.get(path + "/case-events").json()) == 2
