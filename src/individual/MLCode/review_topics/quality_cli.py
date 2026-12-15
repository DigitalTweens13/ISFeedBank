"""Inference, development preparation and append-only discovery for the stable catalog."""

import argparse
import csv
import json
import random
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

from .__main__ import csv_fragments
from .embedding import Embedder
from .quality import VERSION, assign_stable, extend_catalog, metrics, read_json, review_rows, sha256


def select_source(source, manifest, split, classifier):
    if sha256(source) != manifest["source_sha256"]:
        raise ValueError("CSV checksum differs from the frozen sample")
    ids = manifest[split]
    wanted = set(ids)
    selected = {}
    with Path(source).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        fields = reader.fieldnames
        for row in reader:
            review_id = row["review_id"]
            if review_id in wanted and selected.setdefault(review_id, row)["text"] != row["text"]:
                raise ValueError(f"Different source texts for review {review_id}")
    if selected.keys() != wanted:
        raise ValueError("Source is missing expected IDs")
    with NamedTemporaryFile(mode="w", encoding="utf-8", newline="") as packet:
        writer = csv.DictWriter(packet, fields)
        writer.writeheader()
        writer.writerows(selected[review_id] for review_id in ids)
        packet.flush()
        return csv_fragments(packet.name, classifier)



def legacy_training_fragments(source):
    """Regenerate the original 256-review training sample for paired benchmarks."""
    with source.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    boundary = re.compile(r"[,;]\s*(?:но|зато|однако|а)\s+|;|[.!?…]+(?=\s|$)|[\r\n]+", re.I)
    fragments = []
    for row in random.Random(42).sample(rows, 256):
        for part in boundary.split(row["review"] or ""):
            text = part.strip(" \t\r\n,;:.!?…")
            if text:
                fragments.append({"review_id": row[""], "text": text})
    return fragments


def configured_embedder(catalog, local_encoder=None):
    if catalog["version"] != VERSION:
        raise ValueError(f"Unsupported catalog version {catalog['version']}")
    if local_encoder and catalog.get("weights_sha256"):
        checkpoint = Path(local_encoder) / "model.safetensors"
        if sha256(checkpoint) != catalog["weights_sha256"]:
            raise ValueError("Local weights differ from the frozen checkpoint")
    encoder = local_encoder or catalog["encoder"]
    return Embedder(encoder, max_length=catalog["max_length"],
                    revision=None if local_encoder else catalog["revision"], dtype=catalog.get("dtype"))


def encode_fragments(catalog, encoder, fragments):
    return encoder([catalog["prefix"] + item["text"] for item in fragments])


def infer(catalog, encoder, review_ids, fragments):
    vectors = encode_fragments(catalog, encoder, fragments)
    assignments = assign_stable(catalog, fragments, vectors)
    return list(review_rows(review_ids, fragments, assignments, other_id=catalog["other_topic_id"]))


def _write(path, payload):
    with path.open("x", encoding="utf-8") as stream:
        stream.write(payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--threads", type=int, default=4)
    commands = parser.add_subparsers(dest="command", required=True)
    training = commands.add_parser("prepare-training")
    training.add_argument("source", type=Path)
    training.add_argument("output", type=Path)
    prepare = commands.add_parser("prepare")
    prepare.add_argument("source", type=Path)
    prepare.add_argument("manifest", type=Path)
    prepare.add_argument("output", type=Path)
    prepare.add_argument("--split", choices=("development", "acceptance"), required=True)
    prepare.add_argument("--sentiment-encoder", default="deepvk/RuModernBERT-small")
    for command in ("infer", "discover"):
        operation = commands.add_parser(command)
        operation.add_argument("catalog", type=Path)
        operation.add_argument("fragments", type=Path)
        operation.add_argument("output", type=Path)
        operation.add_argument("--local-encoder")
    inference, discovery = commands.choices["infer"], commands.choices["discover"]
    inference.add_argument("--manifest", type=Path)
    inference.add_argument("--split", choices=("development", "acceptance"))
    inference.add_argument("--catalog-sha256")
    discovery.add_argument("--topics", type=int, required=True)
    discovery.add_argument("--min-reviews", type=int, default=3)
    discovery.add_argument("--method", choices=("kmeans", "emeans"), default="emeans")
    args = parser.parse_args()
    if args.command == "prepare-training":
        _write(args.output, json.dumps(legacy_training_fragments(args.source), ensure_ascii=False))
        return
    import torch

    torch.set_num_threads(args.threads)
    if args.command == "prepare":
        from review_annotation.model import RuModernBertSentiment

        fragments = select_source(args.source, read_json(args.manifest), args.split,
                                  RuModernBertSentiment(args.sentiment_encoder))
        _write(args.output, json.dumps(fragments, ensure_ascii=False))
        return
    catalog = read_json(args.catalog)
    if args.command == "infer":
        if bool(args.manifest) != bool(args.split):
            parser.error("--manifest and --split must be supplied together")
        if args.catalog_sha256 and sha256(args.catalog) != args.catalog_sha256:
            parser.error("Catalog checksum differs from the frozen catalog")
    fragments = read_json(args.fragments)
    encoder = configured_embedder(catalog, args.local_encoder)
    if args.command == "discover":
        updated = extend_catalog(catalog, fragments, encode_fragments(catalog, encoder, fragments),
                                 candidates=args.topics, min_reviews=args.min_reviews, method=args.method)
        if updated is not catalog:
            _write(args.output, json.dumps({**updated, "parent_sha256": sha256(args.catalog)},
                                          ensure_ascii=False, indent=2) + "\n")
        print(json.dumps({"new_topic_ids": [item["id"] for item in
                                          updated["topics"][len(catalog["topics"]):]]}))
        return
    roster = (read_json(args.manifest)[args.split] if args.manifest else
              list(dict.fromkeys(str(item["review_id"]) for item in fragments)))
    rows = infer(catalog, encoder, roster, fragments)
    _write(args.output, "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
    print(json.dumps(metrics(rows, other_id=catalog["other_topic_id"]), ensure_ascii=False))


if __name__ == "__main__":
    main()
