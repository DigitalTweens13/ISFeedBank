"""Optional replay of the masked open set. Retain only aggregate results."""

import hashlib
import json
from pathlib import Path
from uuid import uuid4

from collections import Counter
import os

from case_processing.memory import RecordingNotifyPort
from consume_cases import consume_one
from review_api.bg_adapter import handle_registered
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


def verify_open(get, bg, tasks, expected, store):
    predicted, pending, unrouted, registered = {}, {}, set(), set()
    directions, reasons = Counter(), Counter()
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
        assert {d["topic_id"] for d in result["routing"]} == {
            topic for topic, label in computed.items() if label == "negative"}
        for decision in result["routing"]:
            topic = decision["topic_id"]
            if decision["unrouted_negative"]:
                assert decision["case_id"] is None and decision["direction"] is None
                unrouted.add((key, topic))
                reasons[decision["reason"]] += 1
            else:
                direction = decision["direction"]
                assert direction == {"102": "cards", "105": "mortgage", "108": "mobile_app",
                                     "109": "branches"}[topic]
                registered.add((row["review_id"], int(topic)))
                pending[decision["case_id"]] = (key, topic, direction)
                directions[direction] += 1
    digest = fingerprint(predicted)
    assert digest == expected["pairs_sha256"], "API and offline topic/sentiment pairs differ"
    dashboard = get("analytics/dashboard?date_from=2026-12-18&date_to=2026-12-18")["selected"]
    assert dashboard["reviews"] == len(tasks)
    for label in ("negative", "positive", "neutral"):
        assert dashboard[label] == len({rid for (rid, _), v in predicted.items() if v == label})

    assert len(registered) == len(pending) == dashboard["registered_cases"]
    assert len(unrouted) == dashboard["unrouted_negatives"]
    assert len(pending) + len(unrouted) == expected["all"]["predicted_negative_pairs"]
    rows = get("analytics/unrouted-negatives?date_from=2026-12-18&date_to=2026-12-18&limit=500")
    assert {(r["review_id"], r["topic_id"]) for r in rows} == unrouted
    cases = [c for c in get("cases?limit=500") if c["review_id"] in tasks]
    assert {c["case_id"]: (c["review_id"], c["topic_id"], c["direction"]) for c in cases} == pending
    sink = RecordingNotifyPort()
    count = len(pending)
    validation = SchemaValidation("cases.events")
    while pending:
        delivery, assignment = consume_one(bg, validation, store, sink)
        event = delivery.body
        key, topic, direction = pending.pop(event["case_id"])
        assert key == event["review_id"] and direction == event["direction"]
        assert assignment.owner_id == "demo-" + direction
        assert handle_registered(store, event, sink) is None
    assigned = [c for c in get("cases?limit=500") if c["review_id"] in tasks]
    assert len(assigned) == len(sink.sent) == count
    assert all(c["owner_id"] == c["target_owner_id"] and c["due_at"] and c["version"] == 2 for c in assigned)
    report = dict(reviews=len(tasks), fragments=fragments, assignments=links, reviews_with_shared_spans=shared,
                  pairs=len(predicted), pairs_sha256=digest, matches_offline=True, analytics=dashboard,
                  events=count, assignments_bg=len(assigned), recorded_notifications=len(sink.sent),
                  by_direction=dict(directions), unrouted_by_reason=dict(reasons))
    # Optional post-run audit. Gold labels never enter the broker or the worker.
    if reference := os.environ.get("ISFEED_OPEN_REFERENCE"):
        path = Path(reference)
        assert hashlib.sha256(path.read_bytes()).hexdigest() == expected["sha256"]["reference"]
        negatives = {(r["review_id"], int(p["topic_id"])) for r in read(path)
                     for p in r["pairs"] if p["sentiment"] == "negative"}
        report["registered_matching_negative_pairs"] = len(registered & negatives)
        report["registered_without_negative_match"] = len(registered - negatives)
    return report
