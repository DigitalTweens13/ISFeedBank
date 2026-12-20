"""PB-09 on a temporary API. Only the ML output and the original clock are fixtures."""
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from app.site import panel
from app.workflow import escalate
from e2e import browser, isolated_site
from services.backend.tests.test_api import complete, session_headers


def main():
    with isolated_site() as (store, _, _):
        with TestClient(panel(store)) as c:
            c.headers.update(session_headers(c, 'admin'))
            topics = '/api/v1/routing/topics'
            route = next(t for t in c.get(topics).json() if t['direction'] == 'cards')
            c.put(topics + '/' + route['topic_id'], json=dict(
                direction='cards', auto_create_case=True, owner_id='audit-owner',
                reaction_hours=3, expected=route,
            )).raise_for_status()
            complete(c, [(route['topic_id'], 'Карта заблокирована')])
            c.headers.update(session_headers(c, 'head_of_direction', 'cards'))
            item, = c.get('/api/v1/cases').json()
            assert item['reaction_hours'] == 3 and item['target_owner_id'] == 'audit-owner'
            key = item['case_id']
            created = datetime.now(timezone.utc) - timedelta(hours=3, seconds=3)
            with store.transaction(write=True) as db:
                db.execute('UPDATE feedback_case SET created_at=? WHERE case_id=?', (created.isoformat(), key))
            store.assign_case(key, item['target_owner_id'], created + timedelta(hours=3))
            with store.transaction(write=True) as db:
                for v in (1, 2):
                    db.execute('UPDATE case_history SET at=? WHERE case_id=? AND version=?',
                               ((created + timedelta(seconds=v)).isoformat(), key, v))
            escalate(store)
            escalate(store)
            result = c.get('/api/v1/cases/' + key).json()
            assert result['status'] == 'escalated' and result['version'] == 3
        browser('head_sync')


if __name__ == '__main__':
    main()
