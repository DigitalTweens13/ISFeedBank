"""Stable-catalog inference and review-level metrics for Ц2 and Ц3."""

from collections import defaultdict
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import re

import numpy as np

from . import Catalog, Group, discover
from .taxonomy import ADMIN, BY_ID, COMPLAINTS, OTHER, PATTERNS, TOPICS, evidence

VERSION = "isfeed-topics-ru-v1"
PRIORITY = {"neutral": 0, "positive": 1, "negative": 2}
FEE = re.compile(r"комисси|переплат", re.I)


def anchors():
    return [text for topic in TOPICS for text in topic.examples] + [
        text for *_, examples in COMPLAINTS for text in examples
    ]


def _normalized_mean(vectors):
    center = vectors.mean(axis=0)
    return (center / np.linalg.norm(center)).tolist()


def make_catalog(vectors, *, encoder, revision, threshold, complaint_threshold, margin, prefix=""):
    offset = 0
    topics = []
    for topic in TOPICS:
        count = len(topic.examples)
        record = {key: value for key, value in asdict(topic).items() if key != "examples"}
        record["centroid"] = _normalized_mean(vectors[offset:offset + count])
        topics.append(record)
        offset += count
    topics.append({"id": OTHER, "key": "other", "name": BY_ID[OTHER].name,
                   "description": BY_ID[OTHER].description})
    complaints = []
    for complaint_id, topic_id, name, pattern, examples in COMPLAINTS:
        count = len(examples)
        complaints.append({"id": complaint_id, "topic_id": topic_id, "name": name,
                           "pattern": pattern, "centroid": _normalized_mean(vectors[offset:offset + count])})
        offset += count
    return {"version": VERSION, "catalog_revision": 1, "encoder": encoder, "revision": revision, "prefix": prefix,
            "max_length": 256, "topic_threshold": threshold, "complaint_threshold": complaint_threshold,
            "margin": margin, "aggregation": "negative_priority_v1",
            "other_topic_id": OTHER, "topics": topics, "complaints": complaints}


def complaint_for(catalog, candidates, clean, vector):
    """Choose a complaint type only within the assigned negative topic."""
    complaint_id = None
    matched = [item for item in candidates if item.get("pattern") and re.search(item["pattern"], clean, re.I)]
    if len(matched) == 1:
        complaint_id = matched[0]["id"]
    elif len(matched) > 1:
        complaint_id = max(matched, key=lambda item: vector @ item["centroid"])["id"]
    elif candidates:
        # With no symptom wording, require both high confidence and separation.
        ranked = sorted(((float(vector @ item["centroid"]), item["id"])
                         for item in candidates), reverse=True)
        if ranked[0][0] >= catalog["complaint_threshold"] and (
            len(ranked) == 1 or ranked[0][0] - ranked[1][0] >= catalog["margin"]
        ):
            complaint_id = ranked[0][1]
    return complaint_id


def assign_stable(catalog, fragments, vectors):
    topics = [topic for topic in catalog["topics"] if "centroid" in topic]
    if not len(fragments):
        if len(vectors):
            raise ValueError("Unexpected embeddings for empty fragment batch")
        return []
    vectors = np.asarray(vectors, dtype=np.float32)
    centers = np.asarray([topic["centroid"] for topic in topics], dtype=np.float32)
    if (vectors.ndim != 2 or vectors.shape != (len(fragments), centers.shape[1])
            or not np.isfinite(vectors).all()):
        raise ValueError("Expected one finite embedding with the catalog dimension per fragment")
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    if np.any(norms == 0):
        raise ValueError("Fragment embeddings must be nonzero")
    vectors = vectors / norms
    matrix = vectors @ centers.T
    positions = {topic["id"]: index for index, topic in enumerate(topics)}
    explicit = [evidence(item["text"]) for item in fragments]
    previous_by_review = {}
    seen_topics = defaultdict(set)
    complaints = defaultdict(list)
    for complaint in catalog["complaints"]:
        complaints[complaint["topic_id"]].append(complaint)
    output = []
    for fragment, vector, scores, candidates in zip(fragments, vectors, matrix, explicit):
        review = str(fragment["review_id"])
        text = fragment["text"]
        clean = ADMIN.split(text, maxsplit=1)[0].strip()
        previous = previous_by_review.get(review)
        topic_id = None
        if candidates:
            topic_id = max(candidates, key=lambda topic: (
                scores[positions[topic]] + (0.08 if topic not in seen_topics[review] else 0), -topic))
            previous_by_review[review] = topic_id
        elif clean and previous == 101 and FEE.search(clean):
            topic_id = 101
        elif len(clean.split()) >= 4:
            order = np.argsort(scores)
            first, second = order[-1], order[-2]
            if (scores[first] >= catalog["topic_threshold"]
                    and scores[first] - scores[second] >= catalog["margin"]):
                topic_id = topics[first]["id"]
        if topic_id is not None:
            seen_topics[review].add(topic_id)
        complaint_id = None
        if topic_id is not None and fragment["sentiment"] == "negative":
            complaint_id = complaint_for(catalog, complaints[topic_id], clean, vector)
        output.append({"fragment_id": fragment["fragment_id"], "topic_id": topic_id,
                       "complaint_id": complaint_id})
    return output


def review_rows(review_ids, fragments, assignments, *, other_id=None):
    """Build the review JSONL using the complete review roster as denominator."""
    ids = list(map(str, review_ids))
    grouped = {review_id: [] for review_id in ids}
    if len(grouped) != len(ids):
        raise ValueError("Repeated review_id in the roster")
    by_fragment = {item["fragment_id"]: item for item in assignments}
    if len(by_fragment) != len(assignments):
        raise ValueError("Repeated assignment")
    for fragment in fragments:
        item = by_fragment.pop(fragment["fragment_id"])
        grouped[str(fragment["review_id"])].append({
            **{key: fragment[key] for key in ("fragment_id", "start", "end", "sentiment")},
            "topic_id": item["topic_id"], "complaint_id": item["complaint_id"],
        })
    if by_fragment:
        raise ValueError("Unknown assigned fragment IDs")
    for review_id, items in grouped.items():
        labels = {}
        for item in items:
            topic, sentiment = item["topic_id"], item["sentiment"]
            if topic is not None and PRIORITY[sentiment] > PRIORITY.get(labels.get(topic), -1):
                labels[topic] = sentiment
        if other_id is not None and not labels and items:
            representative = max(items, key=lambda item: item["end"] - item["start"])
            representative["topic_id"] = other_id
            labels[other_id] = representative["sentiment"]
        yield {"review_id": review_id, "pairs": [
            {"topic_id": topic, "sentiment": label} for topic, label in sorted(labels.items())
        ], "fragments": items}


def metrics(rows, *, other_id=OTHER, gold=None):
    review_topics = {item["review_id"]: {pair["topic_id"] for pair in item["pairs"]} for item in rows}
    fragments = [fragment for item in rows for fragment in item["fragments"]]
    result = {
        "reviews": len(rows),
        "covered_reviews": sum(bool(topics) for topics in review_topics.values()),
        "specific_reviews": sum(bool(topics - {other_id}) for topics in review_topics.values()),
        "other_reviews": sum(other_id in topics for topics in review_topics.values()),
        "fragments": len(fragments),
        "covered_fragments": sum(fragment["topic_id"] is not None for fragment in fragments),
    }
    if gold is not None:
        if gold.keys() - review_topics.keys():
            raise ValueError("Gold contains reviews absent from predictions")
        pairs = [(set(topics), review_topics[review]) for review, topics in gold.items()]
        tp = sum(len(expected & predicted) for expected, predicted in pairs)
        fp = sum(len(predicted - expected) for expected, predicted in pairs)
        fn = sum(len(expected - predicted) for expected, predicted in pairs)
        result.update(gold_reviews=len(gold), tp=tp, fp=fp, fn=fn,
                      micro_f1=2 * tp / (2 * tp + fp + fn) if tp + fp + fn else None)
    return result


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def extend_catalog(catalog, fragments, vectors, *, candidates, min_reviews=3, method="emeans"):
    """Build a new catalog revision from previously rejected fragments."""
    rejected = [
        index for index, item in enumerate(assign_stable(catalog, fragments, vectors))
        if item["topic_id"] is None and len(ADMIN.split(fragments[index]["text"], 1)[0].split()) >= 4
    ]
    if not rejected:
        return catalog

    def as_group(row):
        return Group(row["id"], row["centroid"], [{"text": row["name"]}],
                     row.get("support", 0), row.get("topic_id"))

    previous = Catalog(
        catalog["encoder"],
        tuple(as_group(item) for item in catalog["topics"] if "centroid" in item),
        tuple(as_group(item) for item in catalog["complaints"]),
        catalog["topic_threshold"], catalog["complaint_threshold"],
    )
    updated = discover(
        previous, [fragments[index] for index in rejected], vectors[rejected],
        previous.encoder, candidates=candidates, min_reviews=min_reviews,
        min_cohesion=0.80, method=method,
    )
    if updated is previous:
        return catalog

    def serialize(group, prefix):
        references = [{key: value for key, value in item.items() if key != "text"}
                      for item in group.examples]
        return {
            "id": group.id, "name": f"{prefix} {group.id}", "centroid": group.centroid,
            "support": group.support, "references": references,
        }

    topics = [
        {**serialize(group, "Новая тема"), "key": f"discovered-{group.id}",
         "description": "Кандидат из накопленных фрагментов"}
        for group in updated.topics[len(previous.topics):]
    ]
    complaints = [
        {**serialize(group, "Новая жалоба"), "topic_id": group.topic_id}
        for group in updated.complaints[len(previous.complaints):]
    ]
    return {**catalog, "catalog_revision": catalog.get("catalog_revision", 1) + 1,
            "topics": catalog["topics"] + topics, "complaints": catalog["complaints"] + complaints}
