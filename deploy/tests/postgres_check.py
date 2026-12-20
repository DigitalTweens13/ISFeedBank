"""Integration check. Run explicitly on a new disposable PostgreSQL database."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import os
import psycopg
from fastapi.testclient import TestClient
from app.site import panel
from app.workflow import monitor
from case_processing.memory import RecordingNotifyPort
from da_storage import DashboardCache
from review_api.bg_adapter import handle_registered
from review_api.postgres import PostgresStore
from tests.test_api import complete, session_headers


def run():
    url = os.environ['PANEL_TEST_DATABASE_URL']
    redis = os.environ['PANEL_TEST_REDIS_URL']
    with psycopg.connect(url) as connection:
        if connection.execute("SELECT 1 FROM pg_tables WHERE schemaname='public'").fetchone():
            raise RuntimeError("Only a new test database is allowed")
    store = PostgresStore(url, redis)
    with TestClient(panel(store)) as c:
        _, result = complete(c, [('102', 'Карта заблокирована'), ('108', 'Сайт недоступен')])
        assert [x['reason'] for x in result['routing']] == ['registered','outside_scope']
        analyst = session_headers(c, 'cx_analyst')
        admin = session_headers(c, 'admin')
        owner = session_headers(c, 'product_owner', 'cards')
        def snapshot():
            return c.get('/api/v1/panel/snapshot',headers=analyst).json()
        first=snapshot()
        before=store.cache.client.info('stats')['keyspace_hits']
        assert snapshot()==first and store.cache.client.info('stats')['keyspace_hits']>before
        store.cache=DashboardCache('unix:///nonexistent-isfeedbank-test/redis.sock')
        assert snapshot()==first
        cases='/api/v1/cases'
        item=c.get(cases,headers=owner).json()[0]
        key=item['case_id']
        due=datetime.fromisoformat(item['created_at'])+timedelta(hours=item['reaction_hours'])
        store.assign_case(key,item['target_owner_id'],due)
        path=cases+'/'+key+'/status'
        cmd=dict(expected_version=2,role='product_owner',direction='cards',
                 owner=item['target_owner_id'],to_status='in_progress')
        with ThreadPoolExecutor(max_workers=2) as pool:
            codes=list(pool.map(lambda _: c.patch(path,json=cmd,headers=owner).status_code, range(2)))
        assert sorted(codes)==[200,409],codes
        store.cache=DashboardCache(redis)
        assert snapshot()[0]['decisions'][0]['status']=='in_progress'
        topics='/api/v1/routing/topics'
        original=next(t for t in c.get(topics,headers=admin).json() if t['topic_id']=='102')
        data=dict(expected=original,owner_id='owner-next',direction='cards',auto_create_case=True,reaction_hours=6)
        assert c.put(topics+'/102',headers=admin,json=data).status_code==200
        assert c.put(topics+'/102',headers=admin,json=data).status_code==409
        assert store.da.sla_hours('102')==6
        _, manual = complete(c, [('102', 'Не работает карта')], rest=True)
        manual_id = manual['routing'][0]['case_id']
        job, lost = complete(c, [('102', 'Не выдали карту')])
        event, = c.get(job+'/case-events').json()
        assert store.mark_case_published(lost['review_id'], event['case_id'])
    restarted = PostgresStore(url,redis)
    assert restarted.get_case(key).version==3
    assert restarted.get_case(key).target_owner_id==item['target_owner_id']
    assert restarted.get_case(key).reaction_hours==24
    assert next(t for t in restarted.list_routes() if t.topic_id=='102').owner_id=='owner-next'
    restarted.set_owner('cards', 'another-owner')
    sink = RecordingNotifyPort()
    registered = restarted.get_case(event['case_id'])
    clock = registered.created_at + timedelta(minutes=1)
    with ThreadPoolExecutor(max_workers=2) as pool:
        recovery = pool.submit(monitor, restarted, sink, clock)
        delivery = pool.submit(handle_registered, store, event, sink)
        recovery.result()
        delivery.result()
    assert len(sink.sent) == 2
    for case_id in (manual_id, event['case_id']):
        case = restarted.get_case(case_id)
        assert case.owner_id == 'owner-next' and case.version == len(case.history) == 2
        assert case.due_at == case.created_at + timedelta(hours=6)
    monitor(restarted, sink, registered.created_at + timedelta(hours=7))
    assert restarted.get_case(manual_id).status == 'escalated'
    assert restarted.get_case(event['case_id']).status == 'escalated'
    assert restarted.get_case(key).status == 'in_progress'
    assert len(sink.sent) == 2
    from app.serve import prepare_dataset
    try:
        prepare_dataset(restarted, 'example', True)
    except RuntimeError:
        pass
    else:
        raise AssertionError('Refused to mix demo and private rows')
    print('OK: DA, Redis hit and outage, concurrent status update, stale route, restart')


if __name__=='__main__':
    run()
