from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from da_storage import DARepository, DashboardCache, Database, PostgresCaseRepository
from da_storage.repository import Conflict, InvalidData


def validate_dq_event(schema: dict, event: dict) -> None:
    """Check the subset of JSON Schema keywords used by the DQ event contract."""
    assert schema["type"] == "object"
    assert not (set(event) - set(schema["properties"]))
    assert set(schema["required"]).issubset(event)
    for name, value in event.items():
        spec = schema["properties"][name]
        assert isinstance(value, str)
        if "enum" in spec:
            assert value in spec["enum"]
        if spec.get("format") == "uuid":
            UUID(value)
        elif spec.get("format") == "date-time":
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            assert parsed.tzinfo is not None

DATABASE_URL = os.environ.get("DA_TEST_DATABASE_URL")
REDIS_URL = os.environ.get("DA_TEST_REDIS_URL")


@pytest.fixture(scope="module")
def app():
    if not DATABASE_URL:
        pytest.skip("set DA_TEST_DATABASE_URL to run live PostgreSQL/Redis tests")
    database = Database(DATABASE_URL)
    database.migrate()
    cache = DashboardCache(REDIS_URL, ttl_seconds=30) if REDIS_URL else None
    repo = DARepository(database, cache)
    yield repo, database, cache
    if cache:
        cache.invalidate()


def test_model_and_cross_module_flow(app):
    repo, database, cache = app
    suffix = uuid4().hex[:12]
    owner_id, direction_id = f"owner-{suffix}", f"direction-{suffix}"
    topic_negative, topic_positive = f"101-{suffix}", f"102-{suffix}"
    review_id, batch_id = uuid4(), uuid4()
    today = datetime.now(timezone.utc).date()
    published_at = datetime.combine(today, datetime.min.time(), timezone.utc)
    closed_before = repo.report_closed_cases(today, today)["closed_cases"]

    repo.upsert_owner(owner_id, "DA test owner")
    repo.upsert_direction(direction_id, f"DA test direction {suffix}", owner_id)
    repo.upsert_topic(topic_negative, "Переводы")
    repo.upsert_topic(topic_positive, "Приложение")
    repo.configure_topic_route(topic_negative, direction_id, reaction_hours=24)
    assert repo.sla_hours(topic_negative) == 24
    assert repo.sla_hours(topic_positive) == 24

    repo.create_batch(batch_id, received_at=published_at)
    text = "Перевод прошёл быстро, комиссия оказалась высокой; приложение удобно."
    positive = "Перевод прошёл быстро"
    negative = "комиссия оказалась высокой"
    second_positive = "приложение удобно"
    review_id = repo.save_review(
        review_id=review_id, source="api_batch", text=text, rating=2,
        published_at=published_at, external_id=f"external-{suffix}", batch_id=batch_id,
    )
    duplicate_id = repo.save_review(
        review_id=review_id, source="api_batch", text=text, rating=2,
        published_at=published_at, external_id=f"external-{suffix}", batch_id=batch_id,
    )
    assert duplicate_id == review_id

    fragments = [
        {"review_id": str(review_id), "fragment_id": f"{suffix}-1", "start": 0,
         "end": len(positive), "text": positive, "sentiment": "positive",
         "topic_id": topic_negative, "complaint_id": None},
        {"review_id": str(review_id), "fragment_id": f"{suffix}-2", "start": text.index(negative),
         "end": text.index(negative) + len(negative), "text": negative, "sentiment": "negative",
         "topic_id": topic_negative, "complaint_id": "fee"},
        {"review_id": str(review_id), "fragment_id": f"{suffix}-3", "start": text.index(second_positive),
         "end": text.index(second_positive) + len(second_positive), "text": second_positive,
         "sentiment": "positive", "topic_id": topic_positive, "complaint_id": None},
    ]
    events = repo.save_ml_results(review_id, fragments)
    assert len(events) == 1
    assert events[0]["event_type"] == "case_created"
    assert repo.save_ml_results(review_id, fragments) == []  # retried ML result does not duplicate a case

    with database.transaction() as db:
        saved_pairs = db.execute(
            "SELECT topic_id,sentiment FROM review_topic WHERE review_id=%s ORDER BY topic_id", (review_id,)
        ).fetchall()
        assert {row["topic_id"]: row["sentiment"] for row in saved_pairs} == {
            topic_negative: "negative", topic_positive: "positive",
        }
        cases = db.execute("SELECT case_id,created_at FROM feedback_case WHERE review_id=%s", (review_id,)).fetchall()
        assert len(cases) == 1

    case_id = cases[0]["case_id"]
    candidates = PostgresCaseRepository(database).owner_candidates(f"DA test direction {suffix}")
    assert [(item.owner_id, item.open_cases) for item in candidates] == [(owner_id, 0)]
    due_at = datetime.now(timezone.utc) + timedelta(hours=24)
    assert PostgresCaseRepository(database).assign(str(case_id), owner_id, due_at) is True
    assert PostgresCaseRepository(database).assign(str(case_id), owner_id, due_at) is False
    assert repo.change_case_status(
        case_id, to_status="in_progress", expected_version=2, author_id=owner_id,
    ) == 3
    assert repo.change_case_status(
        case_id, to_status="closed", expected_version=3, author_id=owner_id,
    ) == 4
    with pytest.raises(Conflict):
        repo.change_case_status(case_id, to_status="rejected", expected_version=3, author_id=owner_id)

    report = repo.report_closed_cases(today, today)
    assert report["closed_cases"] == closed_before + 1
    assert report["avg_reaction_hours"] >= 0
    dashboard = repo.dashboard(today, today)
    assert dashboard["cached"] is False
    assert dashboard["topics"] and sum(dashboard["sentiment"].values()) == pytest.approx(1.0)
    if cache:
        assert repo.dashboard(today, today)["cached"] is True
        next_review_id = uuid4()
        repo.save_review(
            review_id=next_review_id, source="file_import", text="Проверка сброса кэша",
            rating=4, published_at=datetime.now(timezone.utc), external_id=f"cache-{suffix}",
        )
        assert repo.dashboard(today, today)["cached"] is False

    published: list[dict] = []
    assert repo.dispatch_case_events(published.append) >= 2  # includes this review's creation and closure events
    schema_path = Path(__file__).resolve().parents[4] / "src/individual/DQCode/DQ_Zatsepina_Sprint3/message_broker/schemas/cases.events.v1.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    for event in published:
        validate_dq_event(schema, event)
    assert {"case_created", "case_closed"}.issubset({item["event_type"] for item in published})
    assert repo.dispatch_case_events(published.append) == 0

    registration = repo.register_push_device(owner_id, f"token-{suffix}", "ios", "apns")
    with database.transaction() as db:
        saved = db.execute(
            "SELECT employee_id,platform,provider FROM push_device_registration WHERE registration_id=%s",
            (registration,),
        ).fetchone()
    assert saved == {"employee_id": owner_id, "platform": "ios", "provider": "apns"}


def test_f30_rejects_route_without_owner(app):
    repo, _, _ = app
    suffix = uuid4().hex[:12]
    topic_id, direction_id = f"topic-{suffix}", f"direction-{suffix}"
    repo.upsert_topic(topic_id, "Unrouted topic")
    repo.upsert_direction(direction_id, f"Direction without owner {suffix}")
    with pytest.raises(InvalidData, match="F30"):
        repo.configure_topic_route(topic_id, direction_id)
    with pytest.raises(InvalidData):
        repo.configure_topic_route(topic_id, direction_id, reaction_hours=0)
