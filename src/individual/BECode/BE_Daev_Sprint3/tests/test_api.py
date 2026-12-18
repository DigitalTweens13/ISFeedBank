import json
from pathlib import Path
from uuid import uuid4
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
