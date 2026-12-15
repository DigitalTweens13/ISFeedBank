import argparse
import json
from pathlib import Path
import sys

from . import LABELS, annotate
from .candidate import ContextSentiment
from .model import DEFAULT_MODEL, RuModernBertSentiment


def metrics(expected, actual, label_index):
    classes = {}
    for label in LABELS:
        gold = {item for item in expected if item[label_index] == label}
        predicted = {item for item in actual if item[label_index] == label}
        correct = len(gold & predicted)
        classes[label] = {
            "support": len(gold),
            "precision": correct / len(predicted) if predicted else 0,
            "recall": correct / len(gold) if gold else 0,
            "f1": 2 * correct / (len(gold) + len(predicted)) if gold or predicted else 0,
        }
    return {
        "classes": classes,
        "macro_f1": sum(row["f1"] for row in classes.values()) / len(LABELS),
    }


def evaluate(classify, *, baseline=False):
    rows = json.loads(Path(__file__).with_name("manual_eval.json").read_text(
        encoding="utf-8"
    ))
    gold, predicted = set(), set()
    for review_id, (text, fragments) in enumerate(rows, start=1):
        cursor = 0
        for part, label in fragments:
            start = text.index(part, cursor)
            cursor = start + len(part)
            gold.add((review_id, start, cursor, label))
        review = {"review_id": review_id, "text": text, "published_at": "2026-12-01"}
        predicted.update(
            (review_id, item["start"], item["end"], item["sentiment"])
            for item in annotate(review, classify, baseline=baseline)
        )
    ordered = sorted(gold)
    labels = classify([rows[rid - 1][0][start:end] for rid, start, end, _ in ordered])
    direct_gold = {(index, item[3]) for index, item in enumerate(ordered)}
    direct_predictions = set(enumerate(labels))
    matched = len({item[:3] for item in gold} & {item[:3] for item in predicted})
    return {
        "reviews": len(rows),
        "manual_fragments": len(gold),
        "predicted_fragments": len(predicted),
        "matching_spans": matched,
        "span_precision": matched / len(predicted),
        "span_recall": matched / len(gold),
        "sentiment_on_manual_spans": metrics(direct_gold, direct_predictions, 1),
        "end_to_end_exact_span_and_sentiment": metrics(gold, predicted, 3),
    }


def main():
    parser = argparse.ArgumentParser(description="Annotate a JSON review from stdin")
    parser.add_argument("--encoder", default=DEFAULT_MODEL)
    parser.add_argument("--evaluate", action="store_true")
    version = parser.add_mutually_exclusive_group()
    version.add_argument("--baseline", action="store_true")
    version.add_argument("--candidate", action="store_true", help="Use context v3 sentiment")
    args = parser.parse_args()
    classifier = RuModernBertSentiment(args.encoder)
    classify = classifier.predict_baseline if args.baseline else classifier
    if args.candidate:
        classify = ContextSentiment(classifier)
    if args.evaluate:
        result = evaluate(classify, baseline=args.baseline)
    else:
        result = annotate(json.load(sys.stdin), classify, baseline=args.baseline)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
