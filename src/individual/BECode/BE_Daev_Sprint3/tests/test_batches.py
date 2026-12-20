"""Contract checks for the mounted W02 panel. Never use the shared database."""
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.site import panel
from packages.contracts.pydantic.api import BatchReport, BatchStatusDto
from review_api.store import Store
from tests.test_api import session_headers

UPLOAD = '/api/v1/feedback/batches'
STATUS = '/api/v1/review-batches/'
ROW = dict(external_id='учебный-1', text='Тестовый отзыв', published_at='2026-12-01T10:00:00+03:00', rating=4)


@pytest.fixture
def feed(tmp_path):
    store = Store(tmp_path / 'batch.sqlite')
    with TestClient(panel(store)) as c:
        yield c, store


def send(c, rows, **extra):
    return c.post(UPLOAD, json=dict(reviews=rows, **extra), headers=session_headers(c, 'cx_analyst'))


@pytest.mark.parametrize('role,code', [(None, 401), ('admin', 403),
                                       ('product_owner', 403), ('head_of_direction', 403)])
def test_wrong_role_cannot_read_or_write(feed, role, code):
    c, store = feed
    headers = session_headers(c, role, None if role == 'admin' else 'cards') if role else {}
    assert c.post(UPLOAD, headers=headers, json={'reviews': [ROW]}).status_code == code
    assert c.get(STATUS + str(uuid4()), headers=headers).status_code == code
    assert c.get('/api/v1/panel/evidence/' + str(uuid4()), headers=headers).status_code == code
    task = dict(ROW, source='api_batch', review_id=str(uuid4()))
    del task['external_id']
    assert c.post('/api/v1/labeling-tasks', headers=headers, json=task).status_code == code
    del task['source']
    assert c.post('/api/v1/reviews', headers=headers, json=task).status_code == code
    with store.transaction() as db:
        for table in ('reviews', 'review_batch', 'review_batch_item', 'labeling_outbox'):
            assert db.execute('SELECT count(*) FROM ' + table).fetchone()[0] == 0


def check_persistence(c, store, reopen):
    data = [dict(ROW, author='Private', text='Почта example@example.invalid'), dict(ROW, external_id='2')]
    report = send(c, data)
    assert report.status_code == 202, report.text
    result = BatchReport.model_validate(report.json())
    assert (result.accepted, result.rejected, result.markup_queued) == (2, 0, True)
    assert send(c, data).json() == report.json()
    key = str(result.batch_id)
    with store.transaction() as db:
        jobs = [r[0] for r in db.execute('SELECT review_id FROM review_batch_item WHERE batch_id=? ORDER BY position', (key,))]
        payloads = [r[0] for r in db.execute('SELECT payload FROM labeling_outbox WHERE review_id in (?,?)', jobs)]
        assert len(payloads) == 2
        assert all('Private' not in p and 'example.invalid' not in p for p in payloads)
        if getattr(db, 'postgres', False):
            assert db.execute('SELECT count(*) FROM public.review WHERE first_batch_id=?', (key,)).fetchone()[0] == 2

    def state(client):
        answer = client.get(STATUS + key, headers=session_headers(client, 'cx_analyst'))
        status = BatchStatusDto.model_validate(answer.json())
        return status.state, status.progress

    assert state(c) == ('queued', 0)
    store.annotate(jobs[0], [])
    assert state(c) == ('labeling', 0)
    store.assign(jobs[0], [])
    assert state(c) == ('labeling', 50)
    with TestClient(panel(reopen())) as other:
        assert state(other) == ('labeling', 50)
        store.annotate(jobs[1], [])
        store.assign(jobs[1], [])
        assert state(other) == ('done', 100)
    assert send(c, data).json() == report.json()
    assert state(c) == ('done', 100)


def test_progress_across_restart(feed):
    c, store = feed
    check_persistence(c, store, lambda: Store(store.path))


def test_conflict_rolls_back_whole_batch(feed):
    c, store = feed
    first = send(c, [ROW]).json()['batch_id']
    bad = send(c, [dict(ROW, external_id='new'), dict(ROW, text='Другой текст')])
    assert bad.status_code == 422
    assert bad.json()['detail'][0]['loc'][-1] == '1'
    assert send(c, [dict(ROW, external_id='new')], batch_id=first).status_code == 422
    assert send(c, [ROW, ROW]).status_code == 422
    assert send(c, [dict(ROW, source='unknown')]).status_code == 422
    assert send(c, []).status_code == 422
    assert send(c, [ROW] * 1001).status_code == 422
    with store.transaction() as db:
        for table in ('reviews', 'review_batch', 'review_batch_item', 'labeling_outbox'):
            assert db.execute('SELECT count(*) FROM ' + table).fetchone()[0] == 1


def test_overlapping_uploads_and_failed_job(feed):
    c, store = feed
    headers = session_headers(c, 'cx_analyst')
    assert c.get(STATUS + str(uuid4()), headers=headers).status_code == 404
    one = send(c, [ROW]).json()['batch_id']
    two = send(c, [ROW, dict(ROW, external_id='new')], batch_id=str(uuid4())).json()['batch_id']
    with store.transaction() as db:
        assert db.execute('SELECT count(*) FROM labeling_outbox').fetchone()[0] == 2
        job = db.execute('SELECT review_id FROM review_batch_item WHERE batch_id=?', (one,)).fetchone()[0]
    store.fail(job, 'test failure')
    for key in (one, two):
        assert c.get(STATUS + key, headers=headers).json()['state'] == 'failed'


def test_parallel_retry(feed):
    c, store = feed
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: send(c, [ROW]).json()['batch_id'], range(2)))
    assert results[0] == results[1]
    with store.transaction() as db:
        assert db.execute('SELECT count(*) FROM labeling_outbox').fetchone()[0] == 1


def test_dead_letter_marks_batch_failed_before_ack(feed):
    from app.pipeline import drain_failures
    from types import SimpleNamespace
    c, store = feed
    batch = send(c, [ROW]).json()['batch_id']
    with store.transaction() as db:
        event = db.execute('SELECT payload FROM labeling_outbox').fetchone()[0]
    queue = iter([(SimpleNamespace(delivery_tag=1), None, event), (None, None, None)])
    states = []

    def ack(delivery_tag):
        states.append(c.get(STATUS + batch, headers=session_headers(c, 'cx_analyst')).json())

    drain_failures(SimpleNamespace(basic_get=lambda **_: next(queue), basic_ack=ack), store)
    assert states == [dict(batch_id=batch, state='failed', progress=100)]


def test_retry_with_returned_batch_id_and_missing_external_ids(feed):
    c, store = feed
    review = {k: v for k, v in ROW.items() if k != 'external_id'}
    rows = [review, review]
    first = send(c, rows)
    assert first.status_code == 202
    second = send(c, rows, batch_id=first.json()['batch_id'])
    assert second.json() == first.json()
    with store.transaction() as db:
        assert db.execute('SELECT count(*) FROM labeling_outbox').fetchone()[0] == 2
        assert db.execute('SELECT count(*) FROM review_batch').fetchone()[0] == 1


def test_real_panel_through_password_gateway(feed):
    import httpx
    import secrets
    from app.gateway import gateway
    api, store = feed
    origin = 'https://demo.example.test'
    password = secrets.token_urlsafe(24)
    transport = httpx.ASGITransport(app=api.app)
    with TestClient(gateway(password, origin, transport), base_url=origin) as browser:
        browser.headers.update({'Origin': origin})
        assert browser.post('/enter', data={'password': password}, follow_redirects=False).status_code == 303
        assert browser.post(UPLOAD, json={'reviews': [ROW]}).status_code == 401
        admin = session_headers(browser, 'admin')
        assert browser.post(UPLOAD, json={'reviews': [ROW]}, headers=admin).status_code == 403
        analyst = session_headers(browser, 'cx_analyst')
        answer = browser.post(UPLOAD, json={'reviews': [ROW]}, headers=analyst)
        assert answer.status_code == 202
        location = STATUS + answer.json()['batch_id']
        assert browser.get(location, headers=admin).status_code == 403
        assert browser.get(location, headers=analyst).json()['state'] == 'queued'
        with store.transaction() as db:
            key = db.execute('SELECT review_id FROM review_batch_item').fetchone()[0]
        store.annotate(key, [])
        store.assign(key, [])
        evidence = '/api/v1/panel/evidence/' + key
        assert browser.get(evidence, headers=admin).status_code == 403
        assert browser.get(evidence, headers=analyst).json() == {'fragments': [], 'assignments': []}
        assert browser.get(location, headers=analyst).json()['state'] == 'done'
