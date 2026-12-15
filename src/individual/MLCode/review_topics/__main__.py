"""Command line entry points for the catalog and its integration with annotation."""

import argparse
import csv
from datetime import datetime
import fcntl
import json
from pathlib import Path
import random

from review_annotation import annotate, spans

from . import Catalog, assign, discover, fit
from .embedding import DEFAULT_MODEL, Embedder


def csv_fragments(path, classifier, *, sample=None):
    with Path(path).open(encoding="utf-8-sig", newline="") as source:
        rows = list(csv.DictReader(source))
    if sample is not None:
        rows = random.Random(42).sample(rows, min(len(rows), sample))

    # Agent 1 predicts from fragment text alone, so reviews can share encoder batches.
    reviews = []
    texts = []
    for row in rows:
        text = row.get("text", row.get("review")) or ""
        date = row.get("date", row.get("review_dttm"))
        if date and "." in date:
            date = datetime.strptime(date, "%d.%m.%Y").date().isoformat()
        review_id = row.get("review_id") or row[""]
        reviews.append({"review_id": review_id, "text": text, "published_at": date})
        texts.extend(text[start:end] for start, end in spans(text))
    ordered = sorted(range(len(texts)), key=lambda index: len(texts[index]))
    labels = [None] * len(texts)
    for offset in range(0, len(ordered), 128):
        indices = ordered[offset:offset + 128]
        for index, label in zip(indices, classifier([texts[index] for index in indices])):
            labels[index] = label
    pending = iter(labels)
    return [
        fragment for review in reviews
        for fragment in annotate(review, lambda parts: [next(pending) for _ in parts])
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--threads", type=int, default=4)
    commands = parser.add_subparsers(dest="command", required=True)
    annotation = commands.add_parser("annotate-csv")
    annotation.add_argument("input")
    annotation.add_argument("--sample", type=int)
    annotation.add_argument("--encoder", default="deepvk/RuModernBERT-small")
    for command in ("fit", "assign", "discover"):
        operation = commands.add_parser(command)
        operation.add_argument("catalog", type=Path)
        operation.add_argument("input", type=Path, help="JSON array of annotated fragments")
        operation.add_argument("--encoder", default=DEFAULT_MODEL)
        if command != "assign":
            operation.add_argument("--method", choices=("kmeans", "emeans"), default="kmeans")
            operation.add_argument("--topics", type=int, required=True)
        if command == "fit":
            operation.add_argument("--topic-threshold", type=float, default=0.45)
            operation.add_argument("--complaint-threshold", type=float, default=0.55)
        if command == "discover":
            operation.add_argument("--min-reviews", type=int, default=3)
            operation.add_argument("--min-cohesion", type=float, default=0.60)
    args = parser.parse_args()
    import torch

    torch.set_num_threads(args.threads)
    if args.command == "annotate-csv":
        from review_annotation.model import RuModernBertSentiment

        result = csv_fragments(args.input, RuModernBertSentiment(args.encoder), sample=args.sample)
    else:
        fragments = json.loads(args.input.read_text(encoding="utf-8"))
        encoder = Embedder(args.encoder)
        vectors = encoder([fragment["text"] for fragment in fragments])
        if args.command == "assign":
            result = assign(Catalog.load(args.catalog), fragments, vectors, encoder.key)
        else:
            # Serialize catalog writers through a stable lock file across atomic replacement.
            with args.catalog.with_suffix(args.catalog.suffix + ".lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                if args.command == "fit":
                    if args.catalog.exists():
                        parser.error("Catalog already exists. Use discover to append topics.")
                    catalog = fit(fragments, vectors, encoder.key, topic_count=args.topics,
                                  method=args.method, topic_threshold=args.topic_threshold,
                                  complaint_threshold=args.complaint_threshold)
                    catalog.save(args.catalog)
                    result = {"topic_ids": [topic.id for topic in catalog.topics]}
                else:
                    catalog = Catalog.load(args.catalog)
                    updated = discover(catalog, fragments, vectors, encoder.key,
                                       candidates=args.topics, min_reviews=args.min_reviews,
                                       min_cohesion=args.min_cohesion, method=args.method)
                    if updated is not catalog:
                        updated.save(args.catalog)
                    result = {"new_topic_ids": [topic.id for topic in updated.topics[len(catalog.topics):]]}
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
