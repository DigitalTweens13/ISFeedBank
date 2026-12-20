"""Isolated test with two fresh synthetic cards and no dependency on the demo clock."""
from datetime import datetime, timedelta
from fastapi.testclient import TestClient
from app.site import panel
from e2e import browser, isolated_site
from services.backend.tests.test_api import complete, session_headers

with isolated_site() as (store, out, tmp):
    with TestClient(panel(store)) as client:
        for text in ['Карта заблокирована','Карту не доставили']:
            complete(client,[('102',text)])
        client.headers.update(session_headers(client,"product_owner","cards"))
        rows=client.get('/api/v1/cases').json()
        assert len(rows)==2
        for row in rows:
            due=datetime.fromisoformat(row['created_at'])+timedelta(hours=row['reaction_hours'])
            store.assign_case(row['case_id'],row['target_owner_id'],due)
    browser('offline')
