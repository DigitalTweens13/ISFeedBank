"""Optional replay of the masked open set. Retain only aggregate results."""

import hashlib
import json
from pathlib import Path
from uuid import uuid4

from case_processing import (CaseEventConsumer, EmailOnlyChannel, FixedHoursSla,
                             NotificationDispatcher, OwnerCandidate, PrimaryOwnerStrategy, SlaCalculator)
from case_processing.memory import InMemoryCaseRepository, RecordingNotifyPort
from message_broker.project_contracts import SchemaValidation
from review_annotation.acceptance import aggregate
from verification.compare_worker import fingerprint, read


def submit_open(client, dispatch, directory, expected):
    packet = Path(directory) / "annotator_a/worksheet.jsonl"
    if (expected["model"] != "Models" or
            hashlib.sha256(packet.read_bytes()).hexdigest() != expected["sha256"]["worksheet"]):
        raise ValueError("Expected the same open worksheet as the offline worker benchmark")
    manifest = json.loads((packet.parent.parent / "split_ids.json").read_text())
    rows = read(packet)
    if manifest["kind"] != "open" or len(rows) != 150:
        raise ValueError("Only the 150-review open set is supported")
    tasks = {}
    for row in rows:
        key = str(uuid4())
        tasks[key] = row
        response = client.post("labeling-tasks", json=dict(
            review_id=key, text=row["text"], rating=3, source="api_batch",
            published_at="2026-12-18T12:00:00+03:00"))
        assert response.status_code == 202
    dispatch(100)
    dispatch(50)
    dispatch(0)
    return tasks


def verify_open(get, bg, tasks, expected):
    predicted, pending = {}, set()
    fragments = links = shared = 0
    for key, row in tasks.items():
        path = "jobs/" + key
        assert get(path)["status"] == "completed" and not get(path + "/case-events")
        result = get(path + "/result")
        spans = {f["fragment_id"]: f for f in get(path + "/fragments")}
        assignments = get(path + "/assignments")
        assert {a["fragment_id"] for a in assignments} == spans.keys()
        assert all(f["text"] == row["text"][f["start"]:f["end"]] for f in spans.values())
        fragments += len(spans)
        links += len(assignments)
        shared += int(len(assignments) > len(spans))
        computed = aggregate([dict(topic_id=a["topic_id"], sentiment=spans[a["fragment_id"]]["sentiment"])
                              for a in assignments])
        assert computed == {p["topic_id"]: p["sentiment"] for p in result["pairs"]}
        for topic, label in computed.items():
            predicted[row["review_id"], int(topic)] = label
            if label == "negative":
                pending.add((key, topic))
    digest = fingerprint(predicted)
    assert digest == expected["pairs_sha256"], "API and offline topic/sentiment pairs differ"
    dashboard = get("analytics/dashboard?date_from=2026-12-18&date_to=2026-12-18")["selected"]
    assert dashboard["reviews"] == len(tasks)
    for label in ("negative", "positive", "neutral"):
        assert dashboard[label] == len({rid for (rid, _), v in predicted.items() if v == label})

    # Synthetic owners and an in-memory sink. No production notifications.
    repo = InMemoryCaseRepository({topic: [OwnerCandidate("test-owner", 0)] for _, topic in pending})
    sink = RecordingNotifyPort()
    handler = CaseEventConsumer(repo, SlaCalculator(FixedHoursSla(24)), PrimaryOwnerStrategy(),
                                NotificationDispatcher(EmailOnlyChannel(), sink))
    count = len(pending)
    validation = SchemaValidation("cases.events")
    while pending:
        delivery = bg.basic_get("cases.events")
        assert delivery is not None
        validation.validate(delivery.message)
        event = delivery.body
        pending.remove((event["review_id"], event["direction"]))
        assert handler.handle(event).owner_id == "test-owner"
        assert handler.handle(event) is None
        bg.basic_ack(delivery.delivery_tag)
    assert len(repo.assigned) == len(sink.sent) == count
    return dict(reviews=len(tasks), fragments=fragments, assignments=links, reviews_with_shared_spans=shared,
                pairs=len(predicted), pairs_sha256=digest, matches_offline=True, analytics=dashboard,
                events=count, assignments_bg=len(repo.assigned), recorded_notifications=len(sink.sent))
