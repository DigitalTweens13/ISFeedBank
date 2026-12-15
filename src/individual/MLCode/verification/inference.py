"""Run full inference with the current annotation model and topic catalog."""

import csv
import json
import os
import platform
import subprocess
import tempfile
from importlib.metadata import version
from pathlib import Path
from time import perf_counter

from review_annotation.acceptance import aggregate
from review_annotation.model import MODEL_VERSION, RuModernBertSentiment
from review_topics import Catalog, assign
from review_topics.__main__ import csv_fragments
from review_topics.embedding import Embedder


def run(source, ids, catalog_path, sentiment_encoder, topic_encoder, threads):
    import torch

    torch.set_num_threads(threads)
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    sentiment = RuModernBertSentiment(sentiment_encoder)
    stable = "other_topic_id" in catalog
    if stable:
        from review_topics.quality import assign_stable, review_rows
        from review_topics.quality_cli import configured_embedder, encode_fragments

        embedding = configured_embedder(catalog, local_encoder=topic_encoder)
    else:
        legacy_catalog = Catalog.load(catalog_path)
        embedding = Embedder(topic_encoder)
    with source.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        fields = reader.fieldnames
        selected = {}
        for row in reader:
            if row["review_id"] in ids:
                selected.setdefault(row["review_id"], row)
    if selected.keys() != set(ids):
        raise ValueError("CSV is missing IDs from the frozen package")

    cpu = Path("/proc/cpuinfo").read_text().splitlines()
    memory = Path("/proc/meminfo").read_text().splitlines()
    storage = subprocess.run(
        ["findmnt", "-n", "-o", "SOURCE,FSTYPE", "-T", tempfile.gettempdir()],
        capture_output=True, text=True, check=False,
    ).stdout.strip()
    with tempfile.TemporaryDirectory() as temporary:
        packet = Path(temporary) / "packet.csv"
        with packet.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows(selected[review_id] for review_id in ids)
        before = os.getloadavg()
        start = perf_counter()
        fragments = csv_fragments(packet, sentiment)
        annotated = perf_counter()
        vectors = (encode_fragments(catalog, embedding, fragments) if stable
                   else embedding([fragment["text"] for fragment in fragments]))
        embedded = perf_counter()
        if stable:
            assignments = assign_stable(catalog, fragments, vectors)
            predictions = list(review_rows(ids, fragments, assignments, other_id=catalog["other_topic_id"]))
        else:
            assignments = assign(legacy_catalog, fragments, vectors, embedding.key)
            predictions = legacy_rows(ids, fragments, assignments)
        end = perf_counter()

    return predictions, {
        "reviews": len(ids), "fragments": len(fragments), "seconds": end - start,
        "segmentation_and_sentiment_seconds": annotated - start,
        "topic_embedding_seconds": embedded - annotated,
        "assignment_and_pair_aggregation_seconds": end - embedded,
        "platform": platform.platform(), "python": platform.python_version(),
        "cpu": next(line.split(":", 1)[1].strip() for line in cpu if line.startswith("model name")),
        "memory": memory[0], "logical_cpus_available": len(os.sched_getaffinity(0)),
        "packet_storage": storage, "encoder_files_loaded_before_timing": True,
        "loads_before_1_5_15min": before, "loads_after_1_5_15min": os.getloadavg(),
        "topology": "single local process, CPU only, no remote inference calls",
        "versions": {package: version(package) for package in ("torch", "transformers", "numpy")},
        "threads": threads, "model_version": MODEL_VERSION,
        "topic_encoder_key": embedding.key,
        "sentiment_encoder": sentiment_encoder,
        "model_state": "local encoders loaded; sentiment head initialized; no input warm-up",
        "timed_scope": "packet read, segmentation, sentiment, topic embeddings, assignments, pairs",
    }


def legacy_rows(ids, fragments, assignments):
    rows = {review_id: [] for review_id in ids}
    indexed = {item["fragment_id"]: item for item in assignments}
    if len(indexed) != len(assignments):
        raise ValueError("Repeated assignment ID")
    for item in fragments:
        result = indexed.pop(item["fragment_id"])
        rows[item["review_id"]].append({
            key: item[key] for key in ("fragment_id", "start", "end", "sentiment")
        } | result)
    if indexed:
        raise ValueError("Assignment for an unknown fragment ID")
    return [
        {"review_id": review_id, "fragments": parts, "pairs": [
            {"topic_id": topic, "sentiment": label} for topic, label in aggregate(parts).items()
        ]} for review_id, parts in rows.items()
    ]


def write_jsonl(path, rows):
    with path.open("w", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
