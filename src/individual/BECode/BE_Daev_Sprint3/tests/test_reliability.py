import json
from types import SimpleNamespace
from uuid import uuid4
import pytest
from app import pipeline
from review_api.store import Store
from review_api.outbox import dispatch
from tests.test_api import complete, session_headers
from .test_workflow import desk

ROUTES = '/api/v1/routing/topics'
CASES = '/api/v1/cases'


def test_atomic_route_and_stale_editor(desk):
    store, client, path, _, _ = desk
    admin = session_headers(client, "admin")
    def current():
        return next(t for t in client.get(ROUTES).json() if t['topic_id']=='102')
    original = current()
    def change(previous, hours, owner):
        return client.put(ROUTES+'/102', headers=admin, json=dict(expected=previous, owner_id=owner,
            direction='cards',auto_create_case=True,reaction_hours=hours))
    assert change(original,6,'owner-a').status_code==200
    assert change(original,24,'owner-b').status_code==409
    updated = current()
    assert updated == dict(original,owner_id='owner-a',reaction_hours=6)
    assert change(updated,0,'invalid').status_code==422
    assert current() == updated
    assert client.get(path).json()['target_owner_id']==original['owner_id']
    _, result = complete(client,[('102','Карта заблокирована')])
    new = client.get(CASES+'/'+result['routing'][0]['case_id']).json()
    assert (new['target_owner_id'],new['reaction_hours'])==('owner-a',6)
    with store.transaction(write=True) as db:
        db.execute("""CREATE TRIGGER simulate_error BEFORE UPDATE ON topic
                    BEGIN SELECT RAISE(ABORT, 'no update'); END""")
    import sqlite3
    with pytest.raises(sqlite3.IntegrityError):
        change(updated,12,'owner-c')
    assert current()==updated


def test_filters_and_timeline_before_opening_card(desk):
    _,client,path,cmd,_=desk
    assert client.get(CASES+'?status=closed').json()==[]
    assert client.get(CASES+'?escalated=true').json()==[]
    assert client.get(CASES+'?status=unknown').status_code==422
    for i, status in enumerate(['in_progress','on_review','rejected']):
        response=client.patch(path+'/status',json=dict(cmd,to_status=status,expected_version=i+2,reason='test'))
        assert response.status_code==200
    rows=client.get(CASES+'?escalated=false&status=rejected&direction=cards').json()
    assert len(rows)==1
    assert [ev['to_status'] for ev in rows[0]['recent_events']]==['rejected','on_review','in_progress','new']
    assert all(set(ev)=={'at','to_status'} for ev in rows[0]['recent_events'])


def test_completed_job_can_resume_publication(desk):
    store,c,_,_,_=desk
    _,result=complete(c,[('108','Приложение не работает')])
    cid=result['routing'][0]['case_id']
    rid=store.get_case(cid).review_id
    with store.transaction(write=True) as db:
        db.execute("UPDATE labeling_outbox SET sent=1")
        db.execute("UPDATE case_outbox SET sent=1 WHERE review_id<>?",(rid,))
        raw=db.execute("SELECT payload FROM labeling_outbox WHERE review_id=?",(rid,)).fetchone()[0]
    queue=iter([(SimpleNamespace(delivery_tag=1),None,raw),(None,None,None)])
    ack=[]
    pipeline.drain_failures(SimpleNamespace(basic_get=lambda **_:next(queue),
        basic_ack=lambda delivery_tag:ack.append(delivery_tag)),store)
    tasks=[]
    assert ack==[1] and dispatch(Store(store.path),tasks.append)==1
    assert tasks[0]['review_id']==rid and store.get_job(rid).status=='completed'
    assert pipeline.recover_publications(store)==1
    assert dispatch(store, tasks.append)==1
    assert store.mark_case_published(rid,cid)
    assert pipeline.recover_publications(store)==0



def test_unknown_dlq_entry_does_not_hide_the_next_failure(desk):
    store, client, _, _, _ = desk
    task = dict(review_id=str(uuid4()), source='api_batch', rating=1,
                text='Тест', published_at='2026-12-19T13:00:00+03:00')
    assert client.post('/api/v1/labeling-tasks',headers=session_headers(client,'cx_analyst'), json=task).status_code == 202
    queue = iter([(SimpleNamespace(delivery_tag=1), None, b'{}'),
                  (SimpleNamespace(delivery_tag=2), None, json.dumps(task)), (None, None, None)])
    result = []
    pipeline.drain_failures(SimpleNamespace(
        basic_get=lambda **_:next(queue),
        basic_ack=lambda delivery_tag:result.append(('ack', delivery_tag)),
        basic_nack=lambda delivery_tag,requeue:result.append(('retry',delivery_tag,requeue))),store)
    assert result == [('ack',2), ('retry',1,True)]
    assert store.get_job(task['review_id']).status == 'failed'
