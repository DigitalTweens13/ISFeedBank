"""Validate the frozen JSONL contracts and compute acceptance metrics."""

from collections import Counter

from review_annotation import LABELS
from review_annotation.acceptance import RULE, aggregate, score


THRESHOLDS = {
    "F10": (">=", 0.95), "F11": ("<=", 0.15), "F12": (">=", 0.70),
    "F13": (">=", 0.75), "F14": (">=", 0.85), "P03": ("<=", 180),
}
FORMULAS = {
    "F10": "reviews with at least one non-null topic / all unique input reviews",
    "F11": "reviews with explicit other / all unique input reviews",
    "F12": "2 TP / (2 TP + FP + FN), on distinct (review_id, topic_id)",
    "F13": "matching labels / matched topic pairs",
    "F14": "gold negative pairs predicted negative / all gold negative pairs",
    "P03": "wall-clock seconds from the frozen input packet to complete predictions",
}


def ratio(requirement, numerator, denominator, reason):
    op, threshold = THRESHOLDS[requirement]
    value = numerator / denominator if denominator else None
    status = "не проверено"
    if value is not None:
        passed = value >= threshold if op == ">=" else value <= threshold
        status = "выполнено" if passed else "не выполнено"
    return {"value": value, "numerator": numerator, "denominator": denominator,
            "reason": None if denominator else reason, "status": status}


def index(rows, texts, topics, *, human=False, other_id=None):
    """Check ID types, coordinates and pair aggregation against the frozen input."""
    result = {}
    seen_fragments = set()
    for row in rows:
        review = row["review_id"]
        if type(review) is not str or review not in texts or review in result:
            raise ValueError(f"{review!r}: unexpected or repeated review_id")
        if human and row.get("status") != "complete":
            raise ValueError(f"{review}: annotation is not complete")
        if not isinstance(row["fragments"], list) or not isinstance(row["pairs"], list):
            raise ValueError(f"{review}: fragments and pairs must be lists")
        human_spans = set()
        for part in row["fragments"]:
            topic, sentiment = part["topic_id"], part["sentiment"]
            start, end = part["start"], part["end"]
            if topic is None:
                if human:
                    raise ValueError(f"{review}: a gold fragment requires a topic")
            elif type(topic) not in (int, str) or topic not in topics:
                raise ValueError(f"{review}: topic {topic!r} is outside the frozen catalog")
            if (sentiment not in LABELS or type(start) is not int or type(end) is not int
                    or not 0 <= start < end <= len(texts[review])
                    or (human and not texts[review][start:end].strip())):
                raise ValueError(f"{review}: invalid sentiment or fragment coordinates")
            if "text" in part and part["text"] != texts[review][start:end]:
                raise ValueError(f"{review}: fragment text does not match the CSV")
            if human:
                key = (topic, start, end)
                if key in human_spans:
                    raise ValueError(f"{review}: duplicate human span")
                human_spans.add(key)
            else:
                fragment = part["fragment_id"]
                if not isinstance(fragment, str) or not fragment or fragment in seen_fragments:
                    raise ValueError(f"{review}: duplicate or invalid fragment_id")
                seen_fragments.add(fragment)
            complaint = part.get("complaint_id")
            if complaint is not None and (type(complaint) not in (int, str) or complaint == ""
                                          or sentiment != "negative"):
                raise ValueError(f"{review}: invalid complaint_id")
        supplied = {}
        for pair in row["pairs"]:
            topic = pair["topic_id"]
            if type(topic) not in (int, str) or topic not in topics or topic in supplied:
                raise ValueError(f"{review}: invalid or duplicate topic pair")
            supplied[topic] = pair["sentiment"]
        if other_id in supplied and len(supplied) > 1:
            raise ValueError(f"{review}: other cannot coexist with a subject topic")
        if supplied != aggregate(row["fragments"]):
            raise ValueError(f"{review}: supplied pairs disagree with {RULE}")
        result[review] = row
    if result.keys() != texts.keys():
        raise ValueError(f"Missing prediction or annotation rows for {len(texts.keys() - result.keys())} IDs")
    return result


def pairs(rows):
    return {(review, pair["topic_id"]): pair["sentiment"]
            for review, row in rows.items() for pair in row["pairs"]}


def coverage(rows, other_id=None, texts=None):
    counters = Counter()
    for row in rows.values():
        topic_ids = {pair["topic_id"] for pair in row["pairs"]}
        counters["themed"] += bool(topic_ids)
        counters["subject"] += bool(topic_ids - {other_id})
        counters["other"] += other_id in topic_ids
        counters["fragments"] += len(row["fragments"])
        counters["without_fragments"] += not row["fragments"]
        if texts is not None:
            counters["whitespace_fragments"] += sum(
                not texts[row["review_id"]][item["start"]:item["end"]].strip()
                for item in row["fragments"]
            )
        counters["assigned_fragments"] += sum(
            item["topic_id"] is not None for item in row["fragments"]
        )
    n = len(rows)
    return {
        "F10": ratio("F10", counters["themed"], n, "нет входных отзывов"),
        "F11": ratio("F11", counters["other"], n, "нет входных отзывов"),
        "reviews_without_topic": n - counters["themed"],
        "reviews_without_fragments": counters["without_fragments"],
        "reviews_with_fragments_without_topic": n - counters["themed"] - counters["without_fragments"],
        "share_without_topic": (n - counters["themed"]) / n if n else None,
        "subject_reviews": counters["subject"],
        "subject_share": counters["subject"] / n if n else None,
        "assigned_fragments": counters["assigned_fragments"], "fragments": counters["fragments"],
        "whitespace_only_fragments": counters["whitespace_fragments"] if texts is not None else None,
        "fragment_coverage": counters["assigned_fragments"] / counters["fragments"]
        if counters["fragments"] else None,
    }


def diagnose(gold, predictions, gold_rows, predicted_rows):
    """Locate evidence for missed and mislabeled pairs by span and label."""
    loss = Counter()
    for (review, topic), label in gold.items():
        key = review, topic
        if predictions.get(key) == label:
            continue
        actual = predicted_rows[review]["fragments"]
        expected = [part for part in gold_rows[review]["fragments"]
                    if part["topic_id"] == topic and part["sentiment"] == label]
        overlapping = [part for part in actual if any(
            part["start"] < target["end"] and target["start"] < part["end"] for target in expected
        )]
        matching_topic = [part for part in overlapping if part["topic_id"] == topic]
        if not overlapping:
            stage = "segmentation_no_overlap"
        elif not matching_topic:
            stage = "topic_no_matching_assignment_on_overlap"
        elif not any(part["sentiment"] == label for part in matching_topic):
            stage = "sentiment_no_matching_label_on_overlap"
        else:
            stage = "competing_sentiment_won_pair_aggregation"
        loss[stage] += 1
        if label == "negative":
            loss[f"negative_{stage}"] += 1
    loss["false_positive_topic_pairs"] = len(predictions.keys() - gold.keys())
    return dict(loss)


def quality(gold_rows, predicted_rows):
    gold, predicted = pairs(gold_rows), pairs(predicted_rows)
    common = len(gold.keys() & predicted.keys())
    fp, fn = len(predicted) - common, len(gold) - common
    evaluation = score(gold, predicted)
    return {
        "F12": ratio("F12", 2 * common, 2 * common + fp + fn, "нет эталонных и предсказанных пар"),
        "F13": ratio("F13", evaluation["correct_sentiment_pairs"], common, "нет совпавших по теме пар"),
        "F14": ratio("F14", evaluation["detected_negative_pairs"], evaluation["gold_negative_pairs"],
                     "нет эталонных негативных пар"),
        "topic_counts": {"tp": common, "fp": fp, "fn": fn},
        "negative_missed_topic": evaluation["missed_negative_topics"],
        "negative_wrong_sentiment": evaluation["gold_negative_pairs"]
        - evaluation["detected_negative_pairs"] - evaluation["missed_negative_topics"],
        "diagnostics": diagnose(gold, predicted, gold_rows, predicted_rows),
    }
