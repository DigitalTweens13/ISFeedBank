"""Fast failure-path checks with real Sprint 3 routes, SQLite and in-memory DQ."""

from functools import partial
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from message_broker import build_feedback_broker
from message_broker.project_contracts import SchemaValidation, configure_project_contracts
from review_api.app import create_app
from review_api.store import Store

from ml_worker.consumer import analyze, handle
from ml_worker.models import api_assignments


@pytest.fixture
def pipeline(tmp_path):
    task = dict(review_id=str(uuid4()), text="Перевод не дошёл", source="api_batch",
                rating=5, published_at="2026-12-19T13:00:00+03:00")
    models = Mock()
    models.fragments.return_value = [dict(review_id=task["review_id"], fragment_id="f1",
        text=task["text"], start=0, end=len(task["text"]), sentiment="negative")]
    models.assignments.return_value = [dict(fragment_id="f1", topic_id="101", complaint_id="1001")]
    broker = configure_project_contracts(build_feedback_broker())
    channel = broker.connect("labeling_worker").channel()
    api = broker.connect("api_backend").channel()
    with TestClient(create_app(Store(tmp_path / "test.db")), base_url="http://test/api/v1/") as client:
        assert client.post("labeling-tasks", json=task).status_code == 202
        channel.basic_consume("reviews.labeling", partial(
            handle, client=client, validation=SchemaValidation("reviews.labeling"),
            analyze_task=partial(analyze, client, models)))
        yield client, models, broker, channel, api, task
    broker.shutdown()


@pytest.mark.parametrize("stage", ["fragments", "assignments", "publish", "published"])
def test_resume_at_last_durable_step(pipeline, stage, monkeypatch):
    client, models, broker, channel, api, task = pipeline
    path = "jobs/" + task["review_id"]
    api.basic_publish("reviews.labeling", task)
    original = client.request

    def lose_response(method, url, **kwargs):
        response = original(method, url, **kwargs)
        if method == "PUT" and url.endswith("/" + stage):
            raise TimeoutError("Lost HTTP response after commit")
        return response

    with monkeypatch.context() as patch:
        if stage == "publish":
            patch.setattr(channel, "basic_publish", Mock(side_effect=RuntimeError("Offline")))
        else:
            patch.setattr(client, "request", lose_response)
        assert channel.drain_events(max_messages=1) == 1
        assert broker.labeling_queue.stats().requeued == 1
        assert broker.labeling_queue.stats().acked == 0
    assert client.get(path).json()["status"] == ("awaiting_topics" if stage == "fragments" else "completed")
    assert channel.drain_events() == 1
    api.basic_publish("reviews.labeling", task)
    assert channel.drain_events() == 1
    models.fragments.assert_called_once()
    models.assignments.assert_called_once()
    assert broker.labeling_queue.stats().acked == 2
    assert len(broker.cases_queue) == 1
    assert client.get(path + "/case-events").json() == []


def test_reject_conflicting_text_and_invalid_payload(pipeline):
    client, models, broker, channel, api, task = pipeline
    api.basic_publish("reviews.labeling", dict(task, text="Different"))
    assert channel.drain_events() == 1
    # Simulate another publisher bypassing the project's JSON schema.
    from message_broker.queue_labeling import LenientLabelingTaskValidation
    broker.labeling_queue.set_validation_strategy(LenientLabelingTaskValidation())
    api.basic_publish("reviews.labeling", {"review_id": task["review_id"], "text": task["text"]})
    assert channel.drain_events() == 1
    assert broker.labeling_queue.stats().dead_lettered == 2
    models.fragments.assert_not_called()
    assert client.get("jobs/" + task["review_id"]).json()["status"] == "queued"


def test_repeated_failure_goes_to_dlq_without_false_completion(pipeline):
    client, models, broker, channel, api, task = pipeline
    models.assignments.side_effect = RuntimeError("Unavailable")
    api.basic_publish("reviews.labeling", task)
    assert channel.drain_events() == 3
    assert broker.labeling_queue.stats().dead_lettered == 1
    assert broker.labeling_queue.stats().acked == 0
    assert not len(broker.cases_queue)
    models.fragments.assert_called_once()
    assert client.get("jobs/" + task["review_id"]).json()["status"] == "awaiting_topics"


def test_numeric_ids_and_nulls():
    assert api_assignments({"fragments": [
        dict(fragment_id="a", topic_id=101, complaint_id=1001, sentiment="negative"),
        dict(fragment_id="b", topic_id=None, complaint_id=None),
    ]}) == [dict(fragment_id="a", topic_id="101", complaint_id="1001"),
            dict(fragment_id="b", topic_id=None, complaint_id=None)]


def test_confirmed_publish_before_http_mark_can_repeat_with_same_id(pipeline, monkeypatch):
    client, models, broker, channel, api, task = pipeline
    api.basic_publish("reviews.labeling", task)
    original = client.request

    def before_mark(method, url, **kwargs):
        if url.endswith("/published"):
            raise TimeoutError("API unreachable before mark")
        return original(method, url, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(client, "request", before_mark)
        assert channel.drain_events(max_messages=1) == 1
        assert broker.labeling_queue.stats().acked == 0
    assert channel.drain_events() == 1
    bg = broker.connect("background_worker").channel()
    first, second = bg.basic_get("cases.events"), bg.basic_get("cases.events")
    assert first.body == second.body
    assert first.body["review_id"] == task["review_id"]
    assert client.get(f"jobs/{task['review_id']}/case-events").json() == []
    models.fragments.assert_called_once()
    models.assignments.assert_called_once()


def test_restore_source_order_before_topic_inference(monkeypatch):
    from ml_worker.models import Models
    from review_topics import quality_cli

    models = Models.__new__(Models)
    models.catalog, models.encoder = {}, Mock()
    ordered = [dict(start=i * 10, fragment_id=f"r-{i}") for i in range(1, 13)]
    infer = Mock(return_value=[{"fragments": []}])
    monkeypatch.setattr(quality_cli, "infer", infer)
    models.assignments("r", sorted(ordered, key=lambda item: item["fragment_id"]))
    infer.assert_called_once_with(models.catalog, models.encoder, ["r"], ordered)
