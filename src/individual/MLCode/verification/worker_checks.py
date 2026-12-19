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
    task = dict(review_id=str(uuid4()), text="Карта заблокирована", source="api_batch",
                rating=5, published_at="2026-12-19T13:00:00+03:00")
    models = Mock()
    fragments = [dict(review_id=task["review_id"], fragment_id="f1",
        text=task["text"], start=0, end=len(task["text"]), sentiment="negative")]
    assignments = [dict(fragment_id="f1", topic_id="102", complaint_id=None)]
    models.predict.return_value = fragments, assignments
    models.resume.return_value = assignments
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
    models.predict.assert_called_once()
    assert models.resume.call_count == int(stage == "fragments")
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
    models.predict.assert_not_called()
    assert client.get("jobs/" + task["review_id"]).json()["status"] == "queued"


def test_repeated_failure_goes_to_dlq_without_false_completion(pipeline, monkeypatch):
    client, models, broker, channel, api, task = pipeline
    original = client.request

    def unavailable(method, url, **kwargs):
        if method == "PUT" and url.endswith("/assignments"):
            raise TimeoutError("API unreachable")
        return original(method, url, **kwargs)

    monkeypatch.setattr(client, "request", unavailable)
    api.basic_publish("reviews.labeling", task)
    assert channel.drain_events() == 3
    assert broker.labeling_queue.stats().dead_lettered == 1
    assert broker.labeling_queue.stats().acked == 0
    assert not len(broker.cases_queue)
    models.predict.assert_called_once()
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
    models.predict.assert_called_once()
    models.resume.assert_not_called()


def test_restore_source_order_before_topic_inference(monkeypatch):
    from ml_worker.models import Models
    from review_topics import quality_cli

    models = Models.__new__(Models)
    models.catalog, models.encoder = {}, Mock()
    ordered = [dict(start=i * 10, fragment_id=f"r-{i}") for i in range(1, 13)]
    infer = Mock(return_value=[{"fragments": []}])
    monkeypatch.setattr(quality_cli, "infer", infer)
    models.resume({"review_id": "r"}, sorted(ordered, key=lambda item: item["fragment_id"]))
    infer.assert_called_once_with(models.catalog, models.encoder, ["r"], ordered)


def test_resume_reproduces_links_only_for_matching_spans():
    from ml_worker.models import Models

    review = dict(review_id="r", text="Карта и вклад")
    fragments = [dict(fragment_id="r:ctx2:000001", start=0, end=13, text=review["text"],
                      review_id="r", sentiment="positive")]
    links = [dict(fragment_id="r:ctx2:000001", topic_id=t, complaint_id=None) for t in ("102", "106")]
    models = Models.__new__(Models)
    models.predict = Mock(return_value=(fragments, links))
    assert models.resume(review, fragments) == links
    with pytest.raises(ValueError, match="Stored fragments"):
        models.resume(review, [dict(fragments[0], sentiment="neutral")])
    assert models.resume(review, []) == []


def test_model_exception_does_not_ack_or_save_fragments(pipeline):
    client, models, broker, channel, api, task = pipeline
    models.predict.side_effect = RuntimeError("Inference unavailable")
    api.basic_publish("reviews.labeling", task)
    assert channel.drain_events() == 3
    assert broker.labeling_queue.stats().dead_lettered == 1
    assert broker.labeling_queue.stats().acked == 0
    assert client.get("jobs/" + task["review_id"]).json()["status"] == "queued"


def test_waiting_and_negation_have_opposite_polarity():
    from ml_worker.polarity import reconcile

    assert reconcile("В офисе пришлось ждать час", "neutral", "negative") == "negative"
    assert reconcile("В офисе не пришлось ждать", "neutral", "negative") == "positive"
    assert reconcile("Ждать не пришлось, перевод не дошёл", "neutral", "positive") == "negative"


def test_cash_refusal_requires_withdrawal_context():
    from ml_worker.cash import find_candidates

    def windows(text):
        return [dict(start=0, end=len(text))]

    cash = "В кассе отказали в выдаче наличных"
    other = "В отделении отказали в выдаче карты"
    assert find_candidates(cash, windows(cash))[0]["quote"] == cash
    assert not find_candidates(other, windows(other))


def test_unresolved_account_block_needs_negative_evidence():
    from ml_worker.accounts import account_rules
    from review_annotation import spans

    text = "Получил решение об отмене ареста. Арест всё ещё действует."
    pairs = {}
    account_rules(text, pairs, [], {spans(text)[1]: "neutral"})
    assert not pairs
    account_rules(text, pairs, [], {spans(text)[1]: "negative"})
    assert pairs[106]["quote"] == text.rstrip(".")


def test_service_refusal_preserves_customer_quote():
    from ml_worker.service import service_rules
    from review_annotation import spans

    text = "Причину отказа назвать отказались."
    pairs = {100: dict(topic_id=100, sentiment="neutral", quote=text)}
    service_rules(text, pairs, {spans(text)[0]: "negative"})
    assert pairs == {109: dict(topic_id=109, sentiment="negative", quote=text.rstrip("."))}


def test_resume_context_version_keeps_pre_upgrade_decisions():
    from ml_worker.models import Models

    review = dict(review_id="r", text="Обратился через чат в приложении")
    fragments = [dict(fragment_id="r:ctx:000001", start=0, end=len(review["text"]),
                      text=review["text"], review_id="r", sentiment="negative")]
    links = [dict(fragment_id="r:ctx:000001", topic_id="108", complaint_id=None)]
    models = Models.__new__(Models)
    models._predict = Mock(return_value=(fragments, links))
    assert models.resume(review, fragments) == links
    models._predict.assert_called_once_with(review, scoped=False)


@pytest.mark.parametrize("topic,other,quote", [
    (101, 102, "Отказались оформить карту без перевода на счёт"),
    (102, 101, "Перевод на карту задержали"),
    (102, 107, "После получения карты не начислили бонус"),
    (103, 105, "Ежемесячно вношу оплату по кредиту"),
    (108, 109, "Написал через чат в приложении банка"),
])
def test_incidental_subject_does_not_inherit_the_complaint(topic, other, quote):
    from ml_worker.scope import refine

    pair = dict(quote=quote, sentiment="negative")
    assert refine({topic: pair, other: pair}, []) == {other: pair}
    assert refine({topic: pair}, []) == {topic: pair}


@pytest.mark.parametrize("topic,quote,issue", [
    (102, "Пришёл перевод на карту", "Карта заблокирована"),
    (103, "Вношу оплату по кредиту", "Оплата не проходит"),
    (108, "Заявка на сайте", "Приложение зависает при входе"),
    (101, "Заявление о переводе заработной платы", "Перевод задержали"),
])
def test_independent_product_issue_survives_channel_filter(topic, quote, issue):
    from ml_worker.scope import refine

    pairs = {topic: dict(quote=quote, sentiment="negative"),
             109: dict(quote="Оператор грубил", sentiment="negative")}
    windows = [dict(quote=issue, explicit={topic})]
    assert refine(pairs, windows) == pairs
    assert refine(dict(reversed(list(pairs.items()))), windows) == pairs


@pytest.mark.parametrize("topic,quote,old,new", [
    (103, "Оплата в метро не проходит", "neutral", "negative"),
    (103, "Оплата прошла без ошибок", "positive", "positive"),
    (102, "Оформление карты слишком сложное", "positive", "negative"),
    (108, "В приложении можно посмотреть выписку", "negative", "neutral"),
    (108, "В приложении удобный интерфейс", "negative", "positive"),
    (108, "В приложении удобный интерфейс, но оно зависает", "negative", "negative"),
])
def test_topic_outcome(topic, quote, old, new):
    from ml_worker.scope import refine

    pairs = {topic: dict(quote=quote, sentiment=old)}
    result = refine(pairs, [])
    assert result[topic]["sentiment"] == new
    assert pairs[topic]["sentiment"] == old


def test_before_after_gate_requires_strict_recall_and_fewer_false_positives():
    from verification.compare_worker import check_improvement

    def report(detected, extra):
        scores = dict(gold_negative_pairs=20, detected_negative_pairs=detected,
                      predicted_negative_pairs=detected + extra)
        return dict(sha256={"worksheet": "same"}, versions={}, threads=4,
                    all=scores, main=scores, challenge=scores)

    old = report(18, 8)
    check_improvement(old, report(18, 5))
    with pytest.raises(ValueError, match="exceed"):
        check_improvement(old, report(17, 1))
    with pytest.raises(ValueError, match="did not decrease"):
        check_improvement(old, report(19, 8))
    with pytest.raises(ValueError, match="Different"):
        check_improvement(old, dict(report(18, 5), sha256={"worksheet": "other"}))
