"""Destructive fault injection for a dedicated, empty, local test broker only."""

import json
import os
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta
from uuid import uuid4

import httpx

from case_processing.memory import RecordingNotifyPort
from consume_cases import consume_one
from review_api.bg_adapter import handle_registered
from review_api.store import Store
from message_broker.project_contracts import SchemaValidation, configure_project_contracts
from message_broker.rabbitmq import build_rabbit_broker
from verification.live_api import VerificationAPI

ML = Path(__file__).resolve().parents[1]
BE = ML.parent / "BECode" / "BE_Daev_Sprint3"
PYTHON = sys.executable
CRASH = 86


def crash_before_ack():
    """Only the child process exits. No graceful AMQP close and no synthetic nack."""
    from message_broker.connection_handler import AckAfterProcessing
    from ml_worker.__main__ import main

    def stop(self, channel, delivery):
        assert channel.is_pending(delivery.delivery_tag)
        print(delivery.message.message_id, flush=True)
        os._exit(CRASH)

    AckAfterProcessing.on_processed = stop
    main()


def until(probe, process, timeout=90):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Child exited with {process.returncode}")
        try:
            if probe():
                return
        except httpx.ConnectError:
            pass
        time.sleep(0.1)
    raise TimeoutError("Service did not reach expected state")


def exercise(client, broker, env, tmp):
    def submit(text, rating):
        task = dict(review_id=str(uuid4()), text=text, rating=rating, source="api_batch",
                    published_at="2026-12-19T13:00:00+03:00")
        for _ in range(2):
            response = client.post("labeling-tasks", json=task)
            assert response.status_code == 202 and response.json()["status"] == "queued"
        return "jobs/" + task["review_id"]

    def dispatch(count):
        result = subprocess.check_output([PYTHON, "dispatch_amqp.py"], cwd=BE, env=env,
                                         text=True, timeout=30)
        assert result.strip() == f"Published: {count}", result

    api = VerificationAPI(client)
    get = api.get

    def snapshot(path):
        return [get(path + suffix) for suffix in ("/fragments", "/assignments", "/result")]

    # Crash only after publishing two different registered cases for one review.
    routed = submit("Не могу погасить ипотеку. Приложение не работает.", 5)
    assert client.get(routed + "/result").status_code == 409
    dispatch(1)
    dispatch(0)
    child = subprocess.run(
        [PYTHON, "-c", "from verification.live_worker import crash_before_ack; crash_before_ack()"],
        cwd=ML, env=env, stdout=subprocess.PIPE, text=True, timeout=120,
    )
    assert child.returncode == CRASH, child
    message_id = child.stdout.strip().splitlines()[-1]
    assert get(routed)["status"] == "completed"
    before = snapshot(routed)
    result = before[2]
    assert [(d["topic_id"], d["direction"]) for d in result["routing"]] == [
        ("105", "mortgage"), ("108", "mobile_app")], result
    assert get(routed + "/case-events") == []
    print("Before ACK:", message_id, json.dumps(result, ensure_ascii=False), flush=True)

    mixed = submit("Спасибо за удобное приложение! Перевод не дошёл. Верните деньги.", 5)
    positive = submit("Спасибо за удобное приложение!", 1)
    empty = submit("...", 3)
    shared = submit("Удобная карта и выгодный вклад.", 5)
    fee = submit("Перевод прошёл быстро. Комиссию списали дважды.", 4)
    card = submit("Карта заблокирована.", 3)
    branch = submit("В отделении пришлось ждать два часа.", 2)
    website = submit("Сайт не работает.", 1)
    loan = submit("Не могу погасить потребительский кредит.", 1)
    chat = submit("Поддержка в чате не отвечает.", 1)
    split = submit("Приложение не работает. Перевод не дошёл.", 3)
    expected_routes = {
        routed: {"105": "mortgage", "108": "mobile_app"},
        mixed: {"101": None}, fee: {"101": None}, positive: {}, empty: {}, shared: {},
        card: {"102": "cards"}, branch: {"109": "branches"},
        website: {"108": None}, loan: {"105": None}, chat: {"109": None},
        split: {"101": None, "108": "mobile_app"},
    }
    dispatch(len(expected_routes) - 1)
    open_tasks = None
    log = tmp / "worker.log"
    with log.open("w") as stream, subprocess.Popen(
        [PYTHON, "-m", "ml_worker"], cwd=ML, env=env, stdout=stream, stderr=stream
    ) as worker:
        try:
            def finished():
                records = log.read_text()
                return (f"message_id={message_id} review_id={result['review_id']} redelivered=True" in records
                        and records.count("completed review_id=") == len(expected_routes))
            until(finished, worker)
            if directory := os.environ.get("ISFEED_OPEN_PACKET"):
                from verification.live_open import submit_open
                expected_report = json.loads(Path(os.environ["ISFEED_ML_REPORT"]).read_text())
                open_tasks = submit_open(client, dispatch, directory, expected_report)
                until(lambda: log.read_text().count("completed review_id=") == len(expected_routes) + len(open_tasks),
                      worker, timeout=360)
        finally:
            if worker.poll() is None:
                worker.send_signal(signal.SIGINT)
                try:
                    worker.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    worker.kill()
            print(log.read_text(), flush=True)
    assert worker.returncode == 0
    assert snapshot(routed) == before
    expected = {}
    for path, routes in expected_routes.items():
        response = get(path + "/result")
        decisions = response["routing"]
        assert {d["topic_id"]: d["direction"] for d in decisions} == routes, response
        assert {p["topic_id"] for p in response["pairs"] if p["sentiment"] == "negative"} == routes.keys()
        assert {d["topic_id"] for d in response["case_drafts"]} == {t for t, v in routes.items() if v}
        for decision in decisions:
            assert decision["unrouted_negative"] == (decision["direction"] is None)
            assert bool(decision["case_id"]) == bool(decision["direction"])
            if decision["case_id"]:
                expected[decision["case_id"]] = (response["review_id"], decision["direction"])
    fragments, assignments, mixed_result = snapshot(mixed)
    assert [(f["start"], f["end"], f["sentiment"]) for f in fragments] == [
        (0, 29, "positive"), (31, 47, "negative"), (49, 63, "negative")]
    assert [(a["topic_id"], a["complaint_id"]) for a in assignments] == [
        ("108", None), ("101", "1001"), (None, None)]
    assert mixed_result["pairs"] == [{"topic_id": "101", "sentiment": "negative"},
                                     {"topic_id": "108", "sentiment": "positive"}]
    assert get(positive + "/result")["pairs"] == [{"topic_id": "108", "sentiment": "positive"}]
    assert get(empty + "/result")["pairs"] == []
    assert get(empty + "/fragments") == get(empty + "/assignments") == []
    shared_spans, shared_links, shared_result = snapshot(shared)
    assert len(shared_spans) == 1
    assert {a["fragment_id"] for a in shared_links} == {shared_spans[0]["fragment_id"]}
    assert [a["topic_id"] for a in shared_links] == ["102", "106"]
    assert shared_result["pairs"] == [dict(topic_id=t, sentiment="positive") for t in ("102", "106")]
    fee_spans, fee_links, fee_result = snapshot(fee)
    assert [f["sentiment"] for f in fee_spans] == ["positive", "negative"], fee_spans
    assert [(a["topic_id"], a["complaint_id"]) for a in fee_links] == [("101", None), ("101", "1002")]
    assert fee_result["pairs"] == [dict(topic_id="101", sentiment="negative")]
    dashboard = "analytics/dashboard?date_from=2026-12-19&date_to=2026-12-19"
    analytics = get(dashboard)["selected"]
    assert (analytics["reviews"], analytics["positive"], analytics["negative"]) == (12, 3, 9), analytics
    assert analytics["registered_cases"] == len(expected) == 5 and analytics["unrouted_negatives"] == 6
    transfers = get(dashboard + "&topic_id=101")["selected"]
    assert (transfers["reviews"], transfers["positive"], transfers["negative"]) == (3, 0, 3)
    assert transfers["unrouted_negatives"] == 3 and not transfers["registered_cases"]
    bg_connection = broker.connect("background_worker")
    bg = bg_connection.channel()
    store = Store(env["ISFEED_DB"])
    notifications = RecordingNotifyPort()
    events = []
    validation = SchemaValidation("cases.events")
    # Complete the assignment, then drop the AMQP channel before the ACK.
    first = bg.basic_get("cases.events")
    validation.validate(first.message)
    first_assignment = handle_registered(store, first.body, notifications)
    assert first_assignment is not None
    bg.close()
    bg = bg_connection.channel()
    store = Store(store.path)
    redelivered = False
    for _ in range(len(expected)):
        delivery, assigned = consume_one(bg, validation, store, notifications)
        event = delivery.body
        assert expected.pop(event["case_id"]) == (event["review_id"], event["direction"])
        if event == first.body:
            assert delivery.redelivered and delivery.message.message_id == first.message.message_id
            assert assigned is None
            redelivered = True
            assigned = first_assignment
        assert assigned.owner_id == "demo-" + event["direction"]
        assert assigned.due_at == datetime.fromisoformat(event["occurred_at"]) + timedelta(hours=24)
        events.append(dict(event=event, owner=assigned.owner_id, due_at=assigned.due_at.isoformat()))
        # A fresh adapter and a new connection to the same database must deduplicate.
        assert handle_registered(Store(store.path), event, notifications) is None
        detail = api.case(event["case_id"], event["direction"])
        assert detail["owner_id"] == assigned.owner_id and detail["version"] == 2
        assert datetime.fromisoformat(detail["due_at"]) == assigned.due_at
    assert redelivered and len(notifications.sent) == len(events)
    open_report = None
    if open_tasks:
        from verification.live_open import verify_open
        open_report = verify_open(api, bg, open_tasks, expected_report, store)
    assert bg.basic_get("cases.events") is None
    bg.close()
    dispatch(0)
    stats = broker.stats()
    assert all(not q.ready and not q.consumers for q in stats), stats
    report = {
        "status": "PASS",
        "packages": {name: version(name) for name in ("torch", "transformers", "numpy", "pika", "fastapi")},
        "message_id": message_id, "redelivered": True, "result_unchanged": True,
        "case_event_redelivered": redelivered, "scenarios": len(expected_routes), "fragments": before[0], "assignments": before[1], "result": result,
        "mixed": dict(fragments=fragments, assignments=assignments, result=mixed_result),
        "split": get(split + "/result"),
        "shared": dict(fragments=shared_spans, assignments=shared_links, result=shared_result),
        "fee": dict(fragments=fee_spans, assignments=fee_links, result=fee_result),
        "analytics": analytics, "transfers": transfers, "events": events,
        "recorded_notifications": len(notifications.sent),
        "queues": [asdict(q) for q in stats],
    }
    if open_report:
        report["open"] = open_report
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if output := os.environ.get("ISFEED_TEST_REPORT"):
        with Path(output).open("x", encoding="utf-8") as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)
            stream.write("\n")


def main():
    if not __debug__:
        raise RuntimeError("Run without -O so validation is enabled")
    port = int(os.environ["ISFEED_TEST_PORT"])
    if port == 5672:
        raise ValueError("Use a dedicated ephemeral broker, not the default port")
    os.environ.update(RABBITMQ_HOST="127.0.0.1", RABBITMQ_PORT=str(port), RABBITMQ_VHOST="/",
                      HF_HUB_OFFLINE="1", TOKENIZERS_PARALLELISM="false")
    broker = configure_project_contracts(build_rabbit_broker())
    try:
        broker.setup()
        if any(q.ready or q.consumers for q in broker.stats()):
            raise RuntimeError("Test broker must be empty and isolated")
        with tempfile.TemporaryDirectory() as directory, socket.socket() as listener:
            tmp = Path(directory)
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            base = f"http://127.0.0.1:{listener.getsockname()[1]}/api/v1/"
            env = dict(os.environ, ISFEED_DB=str(tmp / "test.sqlite3"), ISFEED_API=base)
            fd = listener.fileno()
            with subprocess.Popen([PYTHON, "-m", "uvicorn", "review_api.app:app",
                                   "--fd", str(fd), "--no-access-log"], cwd=BE, env=env,
                                  pass_fds=(fd,)) as server, httpx.Client(base_url=base, trust_env=False) as client:
                try:
                    until(lambda: client.get("jobs").status_code == 200, server, timeout=15)
                    exercise(client, broker, env, tmp)
                finally:
                    server.terminate()
    finally:
        broker.shutdown()


if __name__ == "__main__":
    main()
