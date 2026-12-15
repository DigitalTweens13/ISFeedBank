"""Validate double annotation and calculate pair-level acceptance metrics."""

import argparse
import csv
import hashlib
import json
from pathlib import Path

from . import LABELS
from .split import MANIFEST

RULE = "negative_priority_v1"
PRIORITY = {"neutral": 0, "positive": 1, "negative": 2}


def aggregate(fragments):
    """Aggregate only assigned topic IDs within a single review."""
    pairs = {}
    for fragment in fragments:
        topic = fragment["topic_id"]
        sentiment = fragment["sentiment"]
        if topic is not None and PRIORITY[sentiment] > PRIORITY.get(pairs.get(topic), -1):
            pairs[topic] = sentiment
    return pairs


def score(gold, predictions):
    """Keys are (review_id, topic_id); empty denominators are undefined."""
    matched = gold.keys() & predictions.keys()
    negatives = {key for key, label in gold.items() if label == "negative"}
    correct = sum(gold[key] == predictions[key] for key in matched)
    found_negative = sum(predictions.get(key) == "negative" for key in negatives)
    predicted_negative = sum(label == "negative" for label in predictions.values())
    return {
        "sentiment_accuracy": correct / len(matched) if matched else None,
        "correct_sentiment_pairs": correct,
        "matched_topic_pairs": len(matched),
        "negative_recall": found_negative / len(negatives) if negatives else None,
        "gold_negative_pairs": len(negatives),
        "detected_negative_pairs": found_negative,
        "missed_negative_topics": len(negatives - predictions.keys()),
        "negative_precision": found_negative / predicted_negative if predicted_negative else None,
        "predicted_negative_pairs": predicted_negative,
    }


def read_jsonl(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def load_source(path, ids, expected_hash):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected_hash:
        raise ValueError("CSV checksum differs from the frozen sample")
    texts = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for record in csv.DictReader(stream):
            review_id = record["review_id"]
            if review_id in ids:
                previous = texts.setdefault(review_id, record["text"])
                if previous != record["text"]:
                    raise ValueError(f"{review_id}: conflicting texts for one ID")
    if texts.keys() != ids:
        raise ValueError("Source is missing expected IDs")
    return texts


def validate(rows, texts, topics, *, other_topic_id=None):
    result = {}
    for row in rows:
        review_id = row["review_id"]
        if review_id not in texts or review_id in result:
            raise ValueError(f"{review_id}: unexpected or repeated review_id")
        if row.get("status") != "complete":
            raise ValueError(f"{review_id}: annotation is pending")
        original = texts[review_id]
        visible = row.get("text", original)
        if not isinstance(visible, str) or len(visible) != len(original) or any(
            old != new and (new != "█" or old in "\r\n")
            for old, new in zip(original, visible)
        ):
            raise ValueError(f"{review_id}: review text changed or offsets shifted")
        fragments = row["fragments"]
        seen = set()
        for item in fragments:
            start, end = item["start"], item["end"]
            topic, sentiment = item["topic_id"], item["sentiment"]
            if (
                type(start) is not int or type(end) is not int
                or not 0 <= start < end <= len(visible)
                or type(topic) not in (int, str) or topic not in topics or sentiment not in LABELS
            ):
                raise ValueError(f"{review_id}: invalid fragment")
            portion = visible[start:end]
            key = (topic, start, end)
            if not portion.replace("█", "").strip() or key in seen:
                raise ValueError(f"{review_id}: empty or repeated fragment")
            seen.add(key)
        supplied = {}
        for pair in row["pairs"]:
            topic = pair["topic_id"]
            if type(topic) not in (int, str) or topic not in topics or topic in supplied:
                raise ValueError(f"{review_id}: invalid or repeated topic pair")
            supplied[topic] = pair["sentiment"]
        if supplied != aggregate(fragments):
            raise ValueError(f"{review_id}: pairs disagree with {RULE}")
        if other_topic_id in supplied and len(supplied) > 1:
            raise ValueError(f"{review_id}: Other must be the only topic")
        result[review_id] = supplied
    if result.keys() != texts.keys():
        raise ValueError(f"Missing annotation for {len(texts.keys() - result.keys())} reviews")
    return result


def predictions_from_assignments(fragments, assignments):
    by_id = {}
    for item in assignments:
        fragment_id = item["fragment_id"]
        if fragment_id in by_id:
            raise ValueError(f"Repeated assignment for {fragment_id}")
        by_id[fragment_id] = item["topic_id"]
    grouped = {}
    seen = set()
    for fragment in fragments:
        fragment_id = fragment["fragment_id"]
        if fragment_id in seen:
            raise ValueError(f"Repeated fragment {fragment_id}")
        seen.add(fragment_id)
        grouped.setdefault(str(fragment["review_id"]), []).append(
            {**fragment, "topic_id": by_id.pop(fragment_id, None)}
        )
    if by_id:
        raise ValueError("Assignments include unknown fragment IDs")
    return {(review, topic): label for review, items in grouped.items()
            for topic, label in aggregate(items).items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    template = subparsers.add_parser("template")
    template.add_argument("destination", type=Path)
    check = subparsers.add_parser("validate")
    check.add_argument("source", type=Path)
    check.add_argument("catalog", type=Path)
    for name in ("annotator_a", "annotator_b"):
        check.add_argument(name, type=Path)
    check.add_argument("gold", type=Path, nargs="?")
    check.add_argument("--split-manifest", type=Path, default=MANIFEST)
    args = parser.parse_args()
    manifest_path = MANIFEST if args.command == "template" else args.split_manifest
    manifest = json.loads(manifest_path.read_text())
    ids = manifest["acceptance"]
    if args.command == "template":
        args.destination.mkdir(parents=True, exist_ok=True)
        for name in ("annotator_a", "annotator_b", "gold"):
            with (args.destination / f"{name}.jsonl").open("x", encoding="utf-8") as stream:
                for review_id in ids:
                    stream.write(json.dumps({"review_id": review_id, "status": "pending",
                                             "fragments": [], "pairs": []}) + "\n")
        return
    paths = [args.annotator_a, args.annotator_b]
    if args.gold is not None:
        paths.append(args.gold)
    if len({path.resolve() for path in paths}) != len(paths):
        parser.error("Provide separate files for each annotation")
    catalog_sha = hashlib.sha256(args.catalog.read_bytes()).hexdigest()
    if "catalog_sha256" in manifest and catalog_sha != manifest["catalog_sha256"]:
        parser.error("Catalog differs from the annotation manifest")
    catalog = json.loads(args.catalog.read_text(encoding="utf-8"))
    topics = {item["id"] for item in catalog["topics"]}
    if not topics:
        parser.error("Catalog has no topics")
    try:
        texts = load_source(args.source, set(ids), manifest["source_sha256"])
        other_topic_id = catalog.get("other_topic_id", 100 if 100 in topics else None)
        reports = [
            validate(read_jsonl(path), texts, topics, other_topic_id=other_topic_id)
            for path in paths
        ]
    except (ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    print(json.dumps({
        "review_count_per_file": len(ids),
        "gold_checked": args.gold is not None,
        "pair_counts": [sum(map(len, report.values())) for report in reports],
        "catalog_sha256": catalog_sha,
        "annotation_sha256": {name: hashlib.sha256(path.read_bytes()).hexdigest()
                              for name, path in zip(("annotator_a", "annotator_b", "gold"), paths)},
        "sample_version": manifest["version"],
        "aggregation": RULE,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
