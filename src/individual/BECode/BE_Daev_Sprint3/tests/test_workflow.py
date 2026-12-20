from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.site import panel
from app.pipeline import drain_failures
from app.workflow import escalate
from review_api.store import Store
from tests.test_api import complete, session_headers


@pytest.fixture
def desk(tmp_path):
    store=Store(tmp_path/'workflow.sqlite')
    with TestClient(panel(store)) as c:
        _,result=complete(c,[('102','Карта заблокирована')])
        c.headers.update(session_headers(c,"product_owner","cards"))
        item=c.get('/api/v1/cases').json()[0]
        key=item['case_id']
        owner=item['target_owner_id']
        due=datetime.fromisoformat(item['created_at'])+timedelta(hours=item['reaction_hours'])
        store.assign_case(key,owner,due)
        base='/api/v1/cases/'+key
        cmd=dict(expected_version=2,role='product_owner',direction='cards',owner=owner,to_status='in_progress')
        yield store,c,base,cmd,due


@pytest.mark.parametrize('bad,code',[
    ({'role':'head_of_direction'},403),({'owner':'another'},403),
    ({'direction':'mortgage'},403),({'expected_version':1},409),({'to_status':'closed'},422)])
def test_bad_request(desk,bad,code):
    _,c,path,cmd,_=desk
    assert c.patch(path+'/status',json=cmd|bad).status_code==code
    assert c.get(path).json()['version']==2


def test_reaction_deadline(desk):
    store,c,path,cmd,due=desk
    escalate(store,due)
    assert c.get(path).json()['status']=='new'
    for _ in range(2):
        escalate(store,due+timedelta(seconds=1))
    row=c.get(path).json()
    assert row['version']==3 and row['status']=='escalated'
    assert row['first_reaction_at'] is None
    assert len(row['history'])==3


def test_late_response(desk):
    store,c,path,cmd,_=desk
    now=datetime.now(timezone.utc)
    with store.transaction(write=True) as db:
        db.execute('UPDATE feedback_case SET created_at=?,due_at=?',
                   ((now-timedelta(hours=25)).isoformat(),(now-timedelta(hours=1)).isoformat()))
    row=c.patch(path+'/status',json=cmd).json()
    assert [h['to_status'] for h in row['history']][-2:]==['escalated','in_progress']
    assert row['first_reaction_at'] and row['escalated_at']


def test_reject_and_version(desk):
    store,c,path,cmd,due=desk
    patch=lambda x:c.patch(path+'/status',json=cmd|x)
    first=patch({}).json()
    assert patch({}).status_code==409
    reject=dict(expected_version=3,to_status='rejected')
    assert patch(reject|dict(reason='   ')).status_code==422
    assert patch(reject|dict(reason='Дубликат')).status_code==200
    escalate(store,due+timedelta(days=1))
    final=Store(store.path).get_case(first['case_id'])
    assert final.history[-1].reason=='Дубликат' and final.closed_at is None
    assert final.escalated_at is None and final.version==4


def test_failure(desk):
    store,c,path,cmd,due=desk
    event=dict(review_id=str(uuid4()),source='file_import',rating=3,
               text='Новый отзыв',published_at='2026-12-19T13:00:00+03:00')
    assert c.post('/api/v1/labeling-tasks',headers=session_headers(c,'cx_analyst'),json=event).status_code==202
    queue=iter([(SimpleNamespace(delivery_tag=1),None,json.dumps(event)),(None,None,None)])
    ack=[]
    drain_failures(SimpleNamespace(basic_get=lambda **_:next(queue),basic_ack=lambda delivery_tag:ack.append(delivery_tag)),store)
    assert store.get_job(event['review_id']).status=='failed' and ack==[1]
    assert c.post('/api/v1/labeling-tasks',headers=session_headers(c,'cx_analyst'),json=event|dict(rating=1)).status_code==409
