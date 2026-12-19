"""Measure production worker inference on an open development set and a fixed P03 packet."""

import argparse
import hashlib
import json
from importlib.metadata import version
from pathlib import Path
from time import perf_counter

from review_annotation.acceptance import aggregate, score
from verification.metrics import index, pairs


def read(path):
    with path.open(encoding="utf-8") as file:
        return [json.loads(line) for line in file if line.strip()]


def predict(model, review):
    rid = review["review_id"]
    fragments, assignments = model.predict(review)
    # The evaluation format has one topic per evidence row. Expand shared
    # spans here only. The HTTP API stores each shared fragment once.
    spans = {f["fragment_id"]: f for f in fragments}
    if set(spans) != {a["fragment_id"] for a in assignments}:
        raise ValueError("Missing or unexpected fragment")
    parts = []
    for i, a in enumerate(assignments):
        f = spans[a["fragment_id"]]
        if f["text"] != review["text"][f["start"]:f["end"]]:
            raise ValueError("Invalid source span")
        parts.append(dict(fragment_id=f"{rid}-{i}", start=f["start"], end=f["end"],
                          sentiment=f["sentiment"], topic_id=int(a["topic_id"]) if a["topic_id"] else None,
                          complaint_id=a["complaint_id"]))
    return dict(review_id=rid, fragments=parts, pairs=[
        dict(topic_id=k, sentiment=v) for k, v in aggregate(parts).items()
    ])


def measure(gold, predicted, ids):
    gold = {k: v for k, v in gold.items() if k[0] in ids}
    predicted = {k: v for k, v in predicted.items() if k[0] in ids}
    stats = score(gold, predicted)
    return dict(reviews=len(ids), topic_f1=2 * len(gold.keys() & predicted.keys()) / (len(gold) + len(predicted)),
                gold_pairs=len(gold), predicted_pairs=len(predicted), **stats)


def fingerprint(predicted):
    ordered = sorted((rid, topic, label) for (rid, topic), label in predicted.items())
    return hashlib.sha256(json.dumps(ordered).encode()).hexdigest()


def benchmark(model, packet, worksheet, reference, manifest):
    import torch

    start = perf_counter()
    speed_rows = read(packet)
    if len(speed_rows) != 250 or len({r["review_id"] for r in speed_rows}) != 250:
        raise ValueError("P03 requires 250 unique reviews")
    speed_predictions = [predict(model, row) for row in speed_rows]
    json.dumps(speed_predictions)
    seconds = perf_counter() - start
    print("P03 seconds", seconds, flush=True)
    records = read(worksheet)
    texts = {r["review_id"]: r["text"] for r in records}
    split = json.loads(manifest.read_text())
    main = set(split["main"])
    if (split["kind"] != "open" or len(main) != 120 or len(texts) != 150
            or set(split["acceptance"]) != texts.keys() or not main <= texts.keys() or len(records) != 150):
        raise ValueError("Expected the open development set (120 + 30)")
    topics = {r["id"] for r in model.catalog["topics"]}
    other = model.catalog["other_topic_id"]
    rows = [predict(model, dict(review_id=k, text=v)) for k, v in texts.items()]
    predicted = pairs(index(rows, texts, topics, other_id=other))
    gold = pairs(index(read(reference), texts, topics, human=True, other_id=other))
    return dict(
        model=type(model).__name__, threads=torch.get_num_threads(),
        versions={k: version(k) for k in ("torch", "transformers", "numpy")},
        sha256={k: hashlib.sha256(f.read_bytes()).hexdigest() for k, f in
                dict(packet=packet, worksheet=worksheet, reference=reference, manifest=manifest).items()},
        pairs_sha256=fingerprint(predicted), seconds_250=seconds, all=measure(gold, predicted, texts.keys()),
        main=measure(gold, predicted, main), challenge=measure(gold, predicted, texts.keys() - main),
    )


def check_improvement(before, after):
    """Compare the same frozen inputs and enforce a strict recall floor."""
    for field in ("sha256", "versions", "threads"):
        if before[field] != after[field]:
            raise ValueError(f"Different benchmark inputs: {field}")

    def false_positives(report):
        scores = report["all"]
        return scores["predicted_negative_pairs"] - scores["detected_negative_pairs"]

    for split in ("all", "main", "challenge"):
        scores = after[split]
        if 100 * scores["detected_negative_pairs"] <= 85 * scores["gold_negative_pairs"]:
            raise ValueError(f"Negative recall must exceed 85% on {split}")
    if false_positives(after) >= false_positives(before):
        raise ValueError("False positives did not decrease")


def main():
    from ml_worker.models import ContextModels, LegacyModels, Models

    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("packet", "worksheet", "reference", "manifest", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--legacy", action="store_true", help="Pre-context worker")
    modes.add_argument("--context", action="store_true", help="Contextual worker before topic disambiguation")
    parser.add_argument("--compare-to", type=Path, help="Require fewer false positives and recall above 85%%")
    args = parser.parse_args()
    model = LegacyModels() if args.legacy else ContextModels() if args.context else Models()
    report = benchmark(model, args.packet, args.worksheet, args.reference, args.manifest)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")
    print(report["all"])
    if args.compare_to:
        check_improvement(json.loads(args.compare_to.read_text()), report)


if __name__ == "__main__":
    main()
