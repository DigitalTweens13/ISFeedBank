"""F06 at each ingestion boundary, with synthetic fixtures only."""
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.site import panel
from review_api.import_csv import import_csv
from review_api.outbox import dispatch
from review_api.store import Store
from services.backend.tests.test_api import session_headers


@pytest.fixture
def feed(tmp_path):
    store = Store(tmp_path / "reviews.sqlite")
    with TestClient(panel(store)) as client:
        client.headers.update(session_headers(client,"cx_analyst"))
        yield client, store


@pytest.mark.parametrize("private", [
    "+7 (000) 000-00-00", "8 000 000 00 00", "0000000000", "+7 000 000‑00‑00",
    "example+test@example.invalid", "0000 0000 0000 0000", "00000000000000000000",
])
def test_mask_before_storage_and_delivery(feed, private):
    client, store = feed
    key = str(uuid4())
    text = f"Карта заблокирована.\nКонтакт {private}. Прошу помочь."
    event = dict(review_id=key, text=text, rating=1, source="file_import",
                 published_at="2026-12-19T13:00:00+03:00")
    for _ in range(2):
        assert client.post("/api/v1/labeling-tasks", json=event).status_code == 202
    with store.transaction() as db:
        for table in ("reviews", "labeling_outbox"):
            assert private not in db.execute(f"SELECT payload FROM {table}").fetchone()[0]
    sent = []
    assert dispatch(store, sent.append) == 1
    masked = sent[0]["text"]
    assert masked == text.replace(private, "█" * len(private))
    assert client.get(f"/api/v1/jobs/{key}/review").json()["text"] == masked
    assert client.get("/api/v1/panel/snapshot").json()[0]["text"] == masked


def test_rest_and_csv(feed, tmp_path):
    client, store = feed
    path = tmp_path / "input.csv"
    private = "+7 (000) 000-00-00"
    path.write_text(f"review_id,date,text,title\nfile,19.12.2026,{private},{private}\n")
    import_csv(path, store)
    result = client.post("/api/v1/reviews", json=dict(
        review_id="rest", text=private, title=private, published_at="2026-12-19"))
    assert result.status_code == 202
    for key in ("file", "rest"):
        doc = client.get(f"/api/v1/jobs/{key}/review").json()
        assert private not in doc["text"] and private not in doc["title"]


def test_public_details_are_kept(feed):
    client, _ = feed
    text = "19.12.2026 10:10 снятие 10 000 рублей, комиссия 250. Срок 24 часа."
    client.post("/api/v1/reviews", json=dict(
        review_id="dates", text=text, published_at="2026-12-19")).raise_for_status()
    assert client.get("/api/v1/jobs/dates/review").json()["text"] == text
