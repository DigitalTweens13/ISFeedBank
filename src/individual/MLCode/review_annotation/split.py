"""Freeze review IDs without emitting source review content."""

import argparse
import csv
import hashlib
import json
from pathlib import Path

SEED = "20261201"
MANIFEST = Path(__file__).with_name("split_ids.json")


def build(source: Path) -> dict:
    with source.open(encoding="utf-8-sig", newline="") as stream:
        ids = {row["review_id"] for row in csv.DictReader(stream)}
    if "" in ids or len(ids) < 400:
        raise ValueError("Expected at least 400 distinct nonempty IDs")

    def rank(review_id):
        return hashlib.sha256(f"{SEED}:{review_id}".encode()).hexdigest(), review_id

    ordered = sorted(ids, key=rank)
    return {
        "version": "cx3-ids-v1",
        "seed": SEED,
        "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "acceptance_status": "awaiting_double_annotation",
        "acceptance": ordered[:300],
        "development": ordered[300:400],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    manifest = build(args.source)
    if args.check:
        if manifest != json.loads(MANIFEST.read_text()):
            parser.error("Source or ID manifest changed")
        print("300 acceptance IDs, 100 development IDs, intersection 0")
    else:
        print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
