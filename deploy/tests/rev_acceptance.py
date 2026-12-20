"""Role and latency checks on a disposable panel. Run from deploy after . ./env.sh."""
import argparse
import csv
import json
import os
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic
from unittest.mock import Mock, patch
from uuid import NAMESPACE_URL, uuid5

from fastapi.testclient import TestClient

import consume_cases
import message_broker
from app import serve
from app.pipeline import drain_failures
from app.site import panel
from app.workflow import monitor
from case_processing.memory import RecordingNotifyPort
from message_broker.project_contracts import SchemaValidation, configure_project_contracts
from message_broker.rabbitmq import build_rabbit_broker
from message_broker.rabbitmq.connection_handler import StaticCredentials
from ml_worker.consumer import analyze, handle
from review_api.outbox import dispatch
from review_api.store import Store

sys.path.append(str(Path(message_broker.__file__).resolve().parents[1] / 'tests'))
from fake_pika import FakeRabbitServer, make_pika

DATE = '2026-12-01'
INTAKE = 'labeling-tasks'
N = 500
LABELS = [
    ('102', 'negative', 'Карта заблокирована.'),
    ('108', 'negative', 'Мобильное приложение зависает.'),
    ('101', 'negative', 'Перевод задержан.'),
    ('109', 'positive', 'В офисе помогли.'),
]
OWNERS = {'102': ('cards', 6), '108': ('mobile_app', 24)}
TEXT = ' '.join(x[2] for x in LABELS) + ' test@example.invalid'


def review(i):
    return dict(review_id=str(uuid5(NAMESPACE_URL, f'isfeedbank/rev/{i}')), source='file_import',
                rating=2, published_at=DATE + 'T09:00:00Z', text=TEXT)


class Predictions:
    """Replace only the trained models. Use the actual ML consumer and REST calls."""
    def __init__(self):
        self.calls = 0

    def predict(self, review):
        self.calls += 1
        rid, text = review['review_id'], review['text']
        assert 'example.invalid' not in text and '█' in text
        fragments, assignments = [], []
        for topic, sentiment, span in LABELS:
            start = text.index(span)
            key = rid + '-' + topic
            fragments.append(dict(fragment_id=key, review_id=rid, text=span, start=start,
                                  end=start + len(span), sentiment=sentiment))
            assignments.append(dict(fragment_id=key, topic_id=topic, complaint_id=None))
        return fragments, assignments


def session(api, role, direction=None):
    token = api.post('demo/session', json=dict(role=role, direction=direction)).raise_for_status().json()
    return {'Authorization': 'Bearer ' + token['access_token']}


def admin_checks(api):
    headers = session(api, 'admin')
    path = 'routing/topics/102'
    valid = dict(auto_create_case=True, direction='cards', reaction_hours=6)
    for bad in [dict(direction=None), dict(reaction_hours=0), dict(reaction_hours=-1)]:
        assert api.put(path, headers=headers, json=valid | bad).status_code == 422
    assert api.put('routing/directions/cards/owner', headers=headers, json={'owner_id': ' '}).status_code == 422
    route = api.put(path, headers=headers, json=valid).raise_for_status().json()
    assert route['owner_id'] == 'demo-cards' and route['reaction_hours'] == 6


def upload(api, store, analyst):
    received = {}
    responses = []
    for i in range(N):
        item = review(i)
        rid = item['review_id']
        received[rid] = monotonic()
        result = api.post(INTAKE, headers=analyst, json=item)
        responses.append(monotonic() - received[rid])
        assert result.status_code == 202 and result.json()['status'] == 'queued'
    retry = api.post(INTAKE, headers=analyst, json=review(1))
    assert retry.status_code == 202 and retry.json()['review_id'] == review(1)['review_id']
    conflict = api.post(INTAKE, headers=analyst, json=dict(review(1), text='Изменённый текст'))
    assert conflict.status_code == 409 and conflict.json()['detail']
    invalid = api.post(INTAKE, headers=analyst, json=dict(review('bad'), rating=0))
    assert invalid.status_code == 422 and invalid.json()['detail'][0]['loc'][-1] == 'rating'
    with store.transaction() as db:
        for table in ('reviews', 'labeling_outbox'):
            rows = db.execute('SELECT payload FROM ' + table).fetchall()
            assert len(rows) == N and all('example.invalid' not in row[0] for row in rows)
    print(f'reviews={N} 202 max={max(responses):.3f}s')
    return received


def check_registration(store, rid):
    with store.transaction() as db:
        rows = db.execute('SELECT * FROM feedback_case WHERE review_id=?', (rid,)).fetchall()
    assert len(rows) == len(OWNERS) and {r['topic_id'] for r in rows} == OWNERS.keys(), rid
    for row in rows:
        direction, hours = OWNERS[row['topic_id']]
        assert row['direction'] == direction and row['owner_id'] == 'demo-' + direction, rid
        assert row['version'] == 2 and row['reaction_hours'] == hours
        assert datetime.fromisoformat(row['due_at']) == datetime.fromisoformat(row['created_at']) + timedelta(hours=hours)
    return {r['topic_id']: r['case_id'] for r in rows}


def run_load(api, store, server, broker, model, timings):
    admin_checks(api)
    analyst = session(api, 'cx_analyst')
    producer = broker.connect('api_backend').channel()
    worker = broker.connect('labeling_worker').channel()
    bg = broker.connect('background_worker').channel()
    labels, cases = SchemaValidation('reviews.labeling'), SchemaValidation('cases.events')
    sink = RecordingNotifyPort()
    received = upload(api, store, analyst)
    assert len(received) == N and not model.calls
    finished, links = {}, {}
    for i in range(N):
        if i % 100 == 0:
            assert dispatch(store, lambda msg: producer.basic_publish('reviews.labeling', msg)) == 100
        task = worker.basic_get('reviews.labeling')
        rid = task.body['review_id']
        assert rid in received and rid not in finished
        handle(worker, task, validation=labels, analyze_task=lambda msg: analyze(api, model, msg), client=api)
        worker.basic_ack(task.delivery_tag)
        if i == 249:
            with TestClient(panel(Store(store.path)), base_url=api.base_url) as fresh:
                answer = fresh.get('panel/snapshot', headers=session(fresh, 'cx_analyst')).raise_for_status().json()
                assert sum(r['status'] == 'completed' for r in answer) == 250
                assert sum(r['status'] == 'queued' for r in answer) == 250
        if i == N - 1:
            event = bg.basic_get('cases.events')
            bg.basic_nack(event.delivery_tag, requeue=False)
            assert server.messages('cases.events.dlq') == 1
            assert store.get_job(rid).status == 'completed'
            assert store.get_case(event.body['case_id']).owner_id is None
            print('job completed, DLQ=1, assignment pending')
        consume_cases.consume_batch(bg, cases, store, sink)
        if i == N - 1:
            consume_cases.consume_dlq(bg, cases, store, sink)
        # No missing assignment may disappear from the denominator.
        links[rid] = check_registration(store, rid)
        finished[rid] = monotonic() - received[rid]
    assert received.keys() == finished.keys() and model.calls == N
    assert len(sink.sent) == len({n.case_id for n in sink.sent}) == 2 * N
    with store.transaction() as db:
        assert db.execute('SELECT count(*) FROM case_history').fetchone()[0] == 4 * N
        assert db.execute('SELECT count(*) FROM case_outbox WHERE sent=1').fetchone()[0] == 2 * N
    if timings:
        with timings.open('x', newline='') as stream:
            out = csv.writer(stream)
            out.writerow(['review_id', 'case_102', 'case_108', 'elapsed_s'])
            for rid, elapsed in finished.items():
                out.writerow([rid, links[rid]['102'], links[rid]['108'], f'{elapsed:.6f}'])
    durations = list(finished.values())
    print(f'{len(durations)} reviews, {len(sink.sent)} assignments, median={median(durations):.3f}s '
          f'max={max(durations):.3f}s')
    assert median(durations) <= 300 and max(durations) <= 900
    before = store.get_case(links[rid]['102'])
    api.put('routing/topics/102', headers=session(api, 'admin'),
            json=dict(auto_create_case=True, direction='cards', reaction_hours=12)).raise_for_status()
    assert store.get_case(before.case_id) == before
    return list(links.values())


def owner_checks(api, store, cases):
    a, b = cases[0]['102'], cases[0]['108']
    headers = session(api, 'product_owner', 'cards')
    profile = dict(role='product_owner', direction='cards', owner='demo-cards')
    path = 'cases/' + a
    cmd = dict(profile, to_status='in_progress', expected_version=2)
    assert api.get('cases/' + b, headers=headers).status_code == 404
    assert api.patch(f'cases/{b}/status', headers=headers, json=cmd).status_code == 403
    assert api.patch(f'cases/{b}/status', headers=headers,
                     json=dict(cmd, direction='mobile_app', owner='demo-mobile_app')).status_code == 403
    card = api.get(path, headers=headers).raise_for_status().json()
    assert len(card['history']) == 2 and card['version'] == 2 and '█' in card['review_text']
    assert 'example.invalid' not in card['review_text']
    with store.transaction(write=True) as db:
        db.execute("""CREATE TRIGGER broken BEFORE INSERT ON case_history
                      BEGIN SELECT RAISE(ABORT, 'no history'); END""")
    try:
        api.patch(path + '/status', headers=headers, json=cmd)
        raise AssertionError('history failure did not propagate')
    except sqlite3.IntegrityError:
        assert api.get(path, headers=headers).json() == card
    finally:
        with store.transaction(write=True) as db:
            db.execute('DROP TRIGGER broken')
    changed = api.patch(path + '/status', headers=headers, json=cmd).raise_for_status().json()
    assert changed['first_reaction_at'] and changed['version'] == len(changed['history']) == 3
    assert api.patch(path + '/status', headers=headers, json=cmd).status_code == 409
    assert api.get(path, headers=headers).json() == changed
    assert [r['case_id'] for r in api.get('cases?status=in_progress&escalated=false', headers=headers).json()] == [a]
    for version, target in enumerate(['on_review', 'in_progress', 'closed'], start=3):
        row = api.patch(path + '/status', headers=headers,
                        json=dict(cmd, to_status=target, expected_version=version)).raise_for_status().json()
        assert row['first_reaction_at'] == changed['first_reaction_at']
        assert row['version'] == len(row['history']) == version + 1
    for direction, cid in [('mobile_app', b), ('cards', cases[2]['102'])]:
        owner = session(api, 'product_owner', direction)
        for version, target in enumerate(['in_progress', 'closed'], start=2):
            change = dict(cmd, direction=direction, owner='demo-' + direction,
                          to_status=target, expected_version=version)
            api.patch(f'cases/{cid}/status', headers=owner, json=change).raise_for_status()


def busy_worker(api, store, cases, broker):
    analyst = session(api, 'cx_analyst')
    result = api.post(INTAKE, headers=analyst, json=review('busy')).raise_for_status().json()
    status = 'jobs/' + result['job_id']
    producer = broker.connect('api_backend').channel()
    worker = broker.connect('labeling_worker').channel()
    assert dispatch(store, lambda msg: producer.basic_publish('reviews.labeling', msg)) == 1
    task = worker.basic_get('reviews.labeling')
    started, release = Event(), Event()

    def blocked_predict(_):
        started.set()
        assert release.wait(20)
        raise RuntimeError('synthetic inference failure')

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(analyze, api, Mock(predict=blocked_predict), task.body)
        try:
            assert started.wait(5)
            owner_checks(api, store, cases)
            assert not future.done()
        finally:
            release.set()
        assert str(future.exception()) == 'synthetic inference failure'
    worker.basic_nack(task.delivery_tag, requeue=False)
    drain_failures(broker.connect('background_worker').raw.channel(), store)
    assert api.get(status).json()['status'] == 'failed'


def escalation(api, store, cases):
    # Arm deadlines after measuring assignment SLA, then let app.serve schedule real ticks.
    expected_ids = {row['102'] for row in cases[3:53]}
    due = datetime.now(timezone.utc) + timedelta(seconds=2)
    with store.transaction(write=True) as db:
        db.executemany('UPDATE feedback_case SET due_at=? WHERE case_id=?',
                       [(due.isoformat(), cid) for cid in expected_ids | {cases[0]['102']}])
    ticks, finished = [], Event()
    sink = Mock()
    sink.send.side_effect = [ConnectionError('synthetic failure')] + [None] * (len(expected_ids) - 1)

    def observe(current_store, notifications):
        ticks.append(monotonic())
        monitor(current_store, notifications)
        if len(ticks) == 3:
            finished.set()

    def wait_for_ticks(*args, **kwargs):
        assert finished.wait(30)

    with patch.dict(os.environ, INITIAL_DATA='empty', SHARED_DEMO='0'), \
            patch.object(serve, 'default_store', return_value=store), \
            patch.object(serve, 'pipeline', lambda _, stop: stop.wait()), \
            patch.object(serve, 'RecordingNotifyPort', return_value=sink), \
            patch.object(serve, 'monitor', observe), patch.object(serve.uvicorn, 'run', wait_for_ticks):
        serve.main()
    interval = max(b - a for a, b in zip(ticks, ticks[1:]))
    assert interval <= 60
    notes = [call.args[0] for call in sink.send.call_args_list]
    assert len(notes) == len(expected_ids) and {str(note.case_id) for note in notes} == expected_ids
    assert all(note.recipient_id == 'head_of_direction:cards' for note in notes)
    assert store.get_case(cases[0]['102']).escalated_at is None
    rows = [store.get_case(cid) for cid in expected_ids]
    for row in rows:
        assert row.version == len(row.history) == 3 and row.status == 'escalated'
        assert due < row.escalated_at <= due + timedelta(minutes=5)
    lag = max((r.escalated_at - due).total_seconds() for r in rows)
    print(f'{len(rows)} escalations, tick interval max={interval:.3f}s lag max={lag:.3f}s')
    for direction, expected in [('cards', expected_ids), ('mobile_app', set())]:
        headers = session(api, 'head_of_direction', direction)
        result = api.get('cases?escalated=true', headers=headers).raise_for_status().json()
        assert {r['case_id'] for r in result} == expected


def reports(api, store, model):
    analyst = session(api, 'cx_analyst')
    filters = {'date_from': DATE, 'date_to': DATE}
    snapshot = api.get('panel/snapshot', headers=analyst).raise_for_status().json()
    dashboard = api.get('analytics/dashboard', params=filters, headers=analyst).raise_for_status().json()['selected']
    missing = api.get('analytics/unrouted-negatives', params=filters | {'limit': 500}, headers=analyst).json()
    assert len(missing) == N and all(x['topic_id'] == '101' and x['reason'] == 'no_route' for x in missing)
    assert dashboard['reviews'] == dashboard['negative'] == dashboard['positive'] == N
    assert dashboard['registered_cases'] == 2 * N and dashboard['unrouted_negatives'] == N
    items = []
    for _ in range(3):
        params = dict(limit=500, after=items[-1]['case_id'] if items else '')
        page = api.get('cases', params=params, headers=analyst).raise_for_status().json()
        items.extend(page)
    assert len(items) == len({r['case_id'] for r in items}) == N * 2
    web = Path(__file__).resolve().parents[2] / 'src/individual/FECode/web'
    output = subprocess.check_output(['node', '--input-type=module', '-e', """
        import {activity, processing} from './src/report.ts'
        import {summarize} from './src/model.ts'
        import {readFileSync} from 'node:fs'
        const {items, snapshot, day} = JSON.parse(readFileSync(0, 'utf8'))
        const data = activity(items)
        const rows = processing(data, data.range.from, data.range.to).rows
        const {total} = summarize(snapshot, {from:day, to:day, topic:''})
        console.log(JSON.stringify({rows,total}))
    """], cwd=web, input=json.dumps(dict(items=items, snapshot=snapshot, day=DATE)), text=True)
    stats = json.loads(output)
    assert stats['total']['reviews'] == N and len(stats['rows']) == 4
    with store.transaction() as db:
        for tone in ['negative', 'positive', 'neutral']:
            count = db.execute('SELECT count(*) FROM review_topic WHERE sentiment=?', (tone,)).fetchone()[0]
            assert stats['total'][tone] == count
        for row in stats['rows']:
            times = [(datetime.fromisoformat(r[0]) - datetime.fromisoformat(r[1])).total_seconds() / 3600
                     for r in db.execute("""SELECT first_reaction_at,created_at FROM feedback_case
                                            WHERE direction=? AND status='closed'""", (row['id'],))]
            assert row['closed'] == len(times)
            if times:
                # The web client parses ISO dates at millisecond precision.
                assert abs(row['mean'] - sum(times)/len(times)) < 0.001 / 3600
                print(f"{row['id']} closed={len(times)} mean_s={row['mean'] * 3600:.3f}")
            else:
                assert row['mean'] is None
    assert model.calls == N


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--timings', type=Path, help='Create CSV for all 500 review IDs and assignment times')
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        store = Store(Path(tmp) / 'acceptance.sqlite')
        server = FakeRabbitServer()
        broker = configure_project_contracts(build_rabbit_broker(
            pika_module=make_pika(server), credentials=StaticCredentials()))
        broker.setup()
        try:
            model = Predictions()
            with TestClient(panel(store), base_url='http://testserver/api/v1/') as api:
                cases = run_load(api, store, server, broker, model, args.timings)
                busy_worker(api, store, cases, broker)
                reports(api, store, model)
                escalation(api, store, cases)
        finally:
            broker.shutdown()
        assert all(server.messages(q) == 0 for q in server.queues)
        print('OK · roles, progress, history, dashboard, report, escalation and queues')
