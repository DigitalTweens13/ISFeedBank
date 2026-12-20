"""Destructive test only on an empty test_* DB and dedicated rev*/test* Rabbit vhost."""
from contextlib import contextmanager
from datetime import timedelta
import os
from pathlib import Path
import subprocess
import sys
import time
from unittest.mock import patch
from urllib.parse import urlparse

import psycopg
from fastapi.testclient import TestClient

from app.site import panel
from case_processing.memory import RecordingNotifyPort
from consume_cases import consume_dlq
from message_broker.core import AccessDeniedError
from message_broker.project_contracts import SchemaValidation, configure_project_contracts
from message_broker.rabbitmq import build_rabbit_broker
from review_api.postgres import PostgresStore
from tests.test_api import complete

PRIMARY = 'cases.events'
DLQ = PRIMARY + '.dlq'


@contextmanager
def isolated():
    url = os.environ['PANEL_TEST_DATABASE_URL']
    if (not urlparse(url).path.startswith('/test_')
            or not os.environ['RABBITMQ_VHOST'].startswith(('test_', 'rev045'))
            or os.environ['RABBITMQ_HOST'] != '127.0.0.1'):
        raise RuntimeError('Use a new local test vhost and database')
    with psycopg.connect(url) as conn:
        if conn.execute("SELECT 1 FROM pg_tables WHERE schemaname='public'").fetchone():
            raise RuntimeError('Test database is not empty')
    broker = configure_project_contracts(build_rabbit_broker())
    try:
        broker.setup()
        if any(q.ready or q.consumers for q in broker.stats()):
            raise RuntimeError('Test queues are not empty')
        yield PostgresStore(url), broker
    finally:
        broker.shutdown()


def wait_for_dlq(channel, expected):
    # RabbitMQ may still be routing a NACK or requeuing an unacked delivery.
    # Observe the queue without taking the message away from the consumer.
    deadline = time.monotonic() + 5
    while True:
        ready = channel.queue_declare(queue=DLQ, passive=True).method.message_count
        if ready == expected:
            return
        if ready > expected:
            raise AssertionError(f'{DLQ}: expected {expected} ready, got {ready}')
        if time.monotonic() >= deadline:
            raise TimeoutError(f'{DLQ}: expected {expected} ready, got {ready}')
        time.sleep(.02)


def run():
    with isolated() as (store, broker):
        with TestClient(panel(store)) as c:
            job, result = complete(c, [('102', 'Карта заблокирована'), ('108', 'Приложение не работает')])
            events = c.get(job + '/case-events').raise_for_status().json()
            assert len(events) == 2 and result['review_id'] == events[0]['review_id']
        bg = broker.connect('background_worker').channel()
        try:
            bg.basic_publish(PRIMARY, events[0])
        except AccessDeniedError:
            pass
        else:
            raise AssertionError('BG must not publish case events')

        worker = broker.connect('labeling_worker')
        publisher = worker.channel()
        raw = worker.raw.channel()
        raw.confirm_delivery()

        def dead_letter(event, *, expected=1):
            publisher.basic_publish(PRIMARY, event)
            delivery = bg.basic_get(PRIMARY)
            assert delivery.body == event
            bg.basic_nack(delivery.delivery_tag, requeue=False)
            wait_for_dlq(raw, expected)

        for event in events:
            assert store.mark_case_published(event['review_id'], event['case_id'])
        with store.transaction(write=True) as db:
            db.execute("UPDATE labeling_outbox SET sent=1 WHERE review_id=?", (result['review_id'],))

        dead_letter(events[0])
        sink = RecordingNotifyPort()
        validation = SchemaValidation(PRIMARY)
        # Close a real AMQP channel between the DB commit and the first ACK.
        with patch.object(bg, 'basic_ack', side_effect=ConnectionError('lost ACK')):
            try:
                consume_dlq(bg, validation, store, sink)
            except ConnectionError:
                pass
            else:
                raise AssertionError('Missing delivery')
        first = store.get_case(events[0]['case_id'])
        assert len(sink.sent) == 1 and first.version == 2
        bg.close()
        wait_for_dlq(raw, 1)
        bg = broker.connect('background_worker').channel()
        with patch.object(bg, 'basic_ack', wraps=bg.basic_ack) as ack:
            consume_dlq(bg, validation, PostgresStore(os.environ['PANEL_TEST_DATABASE_URL']), sink)
            ack.assert_called_once()
        assert len(sink.sent) == 1 and store.get_case(first.case_id) == first

        raw.basic_publish(exchange='', routing_key=DLQ, mandatory=True, body=b'{"private-marker":')
        dead_letter(events[1], expected=2)
        # Keep the actual scheduler and pipeline. Bind Uvicorn only on a spare
        # loopback port and prove from the audit trail which path won.
        env = dict(os.environ, ISFEED_STORAGE='postgres', DATABASE_URL=os.environ['PANEL_TEST_DATABASE_URL'],
                   INITIAL_DATA='empty', SHARED_DEMO='0')
        code = """
import uvicorn
from app.serve import main
run = uvicorn.run
uvicorn.run = lambda app, **kw: run(app, **(kw | {"host": "127.0.0.1", "port": 0}))
main()
"""
        child = subprocess.Popen([sys.executable, '-c', code], env=env, stderr=subprocess.PIPE, text=True)
        try:
            for _ in range(100):
                if child.poll() is not None:
                    raise RuntimeError('Pipeline exited early')
                second = store.get_case(events[1]['case_id'])
                if second.owner_id and not any(q.ready for q in broker.stats()):
                    break
                time.sleep(.1)
            else:
                raise TimeoutError('Pipeline did not drain DLQ')
        finally:
            child.terminate()
            _, audit = child.communicate(timeout=15)
        assert "private-marker" not in audit
        assert any("queue=cases.events.dlq" in line and second.case_id in line and "result=assigned" in line
                   for line in audit.splitlines()), "DLQ assignment was not confirmed by app.serve"
        assert second.version == len(second.history) == 2
        assert second.owner_id == second.target_owner_id
        assert second.due_at == second.created_at + timedelta(hours=second.reaction_hours)
        with store.transaction() as db:
            failure, = db.execute('SELECT * FROM case_event_failure').fetchall()
            assert failure['reason'] == 'invalid_json' and failure['result'] == 'quarantine'
            assert 'private-marker' not in str(failure)
            assert db.execute('SELECT status FROM reviews').fetchone()[0] == 'completed'
        dead_letter(events[1])
        cli = Path(os.environ['TEAM']) / 'BECode/BE_Daev_Sprint3/consume_cases.py'
        for flags in ([], ['--recover-only']):
            local = env if not flags else dict(env, RABBITMQ_PORT='1')
            output = subprocess.check_output([sys.executable, cli, *flags], env=local, timeout=30, text=True)
            assert output.strip().endswith(': 0'), output
        assert store.get_case(first.case_id) == first and store.get_case(second.case_id) == second
        assert not any(q.ready for q in broker.stats())
        print('OK: RabbitMQ DLX, lost ACK, restart, quarantine, pipeline, CLI, offline sweep, queues empty')


if __name__ == '__main__':
    run()
