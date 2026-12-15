"""Prepare the 2026-12-02 evaluation split and blinded annotation worksheets."""

import argparse
from collections import defaultdict
import csv
import hashlib
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace
import unicodedata

from review_annotation.acceptance import RULE, read_jsonl
from review_annotation.blind_packet import redact
from review_annotation.split import MANIFEST
from .__main__ import digest, dump

ROOT = MANIFEST.parent.parent
CATALOG = ROOT / "review_topics/catalog_v1.json"
DIAGNOSTIC = ROOT / "verification/local_runs/2026-12-02-cx3-diagnostic/cx3_diagnostic_predictions.jsonl"
HISTORY = (
    "review_annotation/development_labels.json",
    "review_annotation/development_pair_labels.json",
    "review_topics/development_topics.json",
    "review_topics/development_negative_topics.json",
    "verification/development/pair_labels.json",
    "verification/local_runs/2026-12-02-development-comparison/gold_pairs.json",
    "verification/local_runs/2026-12-02-development-comparison-final/gold_pairs.json",
    "verification/local_runs/2026-12-02-development-comparison-v3/gold_pairs.json",
    "verification/local_runs/2026-12-02-development-comparison-v3-final/gold_pairs.json",
)
VERSION = "isfeed-eval-20261202-v1"
MARKERS = {
    "mixed_candidate": (
        r"\b(?:но|однако|зато|хотя|несмотря)\b",
        r"\b(?:спасибо|отличн\w*|удобн\w*|понравил\w*|благодар\w*|быстро|помог\w*|хорош\w*)\b",
        r"\b(?:не|нет|проблем\w*|долго|ошиб\w*|отказ\w*|задерж\w*|комисси\w*)\b",
    ),
    "negation_candidate": (
        r"\b(?:не|ни)\s+(?:\w+\s+){0,2}(?:было|мог\w*|работ\w*|получ\w*|приш\w*|"
        r"отказ\w*|смог\w*|поступ\w*|возвращ\w*|вернул\w*|ответ\w*|дош\w*)\b",
    ),
    "implicit_complaint_candidate": (
        r"\b(?:до сих пор|в который раз|в очередной раз|пришлось|"
        r"вынужден\w*|уже (?:втор\w*|трет\w*|\d+)|"
        r"(?:жду|ждал\w*)\s+(?:\w+\s+){0,3}(?:день|дня|дней|недел\w*|месяц\w*))\b",
    ),
}


def historical_ids(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if len(key) == 8 and key.isdecimal():
                yield key
            if key == "review_id":
                yield item
            else:
                yield from historical_ids(item)
    elif isinstance(value, list):
        for item in value:
            yield from historical_ids(item)


def normalized(text):
    return tuple(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text)
                            .casefold().replace("ё", "е"), flags=re.UNICODE))


def duplicate_groups(text_variants):
    """Connect all exact and near duplicate ID pairs, including alternate CSV rows."""
    parent = {rid: rid for rid in text_variants}

    def find(rid):
        while parent[rid] != rid:
            parent[rid] = parent[parent[rid]]
            rid = parent[rid]
        return rid

    def join(left, right):
        first, second = sorted((find(left), find(right)))
        parent[second] = first

    exact = {}
    postings = defaultdict(list)
    sizes = []
    for rid, variants in sorted(text_variants.items()):
        for words in sorted({normalized(text) for text in variants}):
            if words in exact:
                join(rid, exact[words])
                continue
            exact[words] = rid
            shingles = set(zip(words, words[1:], words[2:]))
            matches = defaultdict(int)
            for shingle in shingles:
                for index in postings[shingle]:
                    matches[index] += 1
            size = len(shingles)
            for index, common in matches.items():
                previous, other_size = sizes[index]
                if (5 * common >= 4 * (size + other_size - common)
                        or (common >= 12 and 10 * common >= 9 * min(size, other_size))):
                    join(rid, previous)
            for shingle in shingles:
                postings[shingle].append(len(sizes))
            sizes.append((rid, size))
    return {rid: find(rid) for rid in parent}


def prepare(source, specification, open_dir, private_dir):
    old = json.loads(MANIFEST.read_text())
    source_sha = digest(source)
    if source_sha != old["source_sha256"]:
        raise ValueError("CSV differs from the 2 December source")
    diagnostic_ids = {row["review_id"] for row in read_jsonl(DIAGNOSTIC)}
    if len(diagnostic_ids) != 300 or diagnostic_ids != set(old["acceptance"]):
        raise ValueError("Diagnostic IDs do not match the previous 300")

    variants = defaultdict(set)
    texts = {}
    with source.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            rid, text = row["review_id"], row["text"]
            texts.setdefault(rid, text)
            variants[rid].add(text)
    prior_dev = set(old["development"])
    for filename in HISTORY:
        prior_dev.update(historical_ids(json.loads((ROOT / filename).read_text())))
    if not prior_dev <= texts.keys():
        raise ValueError("Historical development IDs are missing from the source")

    groups = duplicate_groups(variants)
    excluded = {groups[rid] for rid in prior_dev | diagnostic_ids}
    available = set(groups.values()) - excluded

    def rank(rid, domain):
        return hashlib.sha256(f"{VERSION}:{domain}:{rid}".encode()).hexdigest(), rid

    def take(count, domain, matches=lambda rid: True):
        selected = sorted((rid for rid in available if matches(rid)),
                          key=lambda rid: rank(rid, domain))[:count]
        if len(selected) != count:
            raise ValueError(f"{domain}: insufficient independent groups")
        available.difference_update(selected)
        return selected

    official = take(300, "official-main")
    main_ids = take(240, "dev-main")
    challenge = {"open": {}, "closed": {}}
    for marker, patterns in MARKERS.items():
        def matches(rid):
            return all(re.search(expression, texts[rid], re.I) for expression in patterns)

        ids = take(20, marker, matches)
        challenge["open"][marker] = ids[:10]
        challenge["closed"][marker] = ids[10:]

    if open_dir.resolve().is_relative_to(private_dir.resolve()) or private_dir.resolve().is_relative_to(open_dir.resolve()):
        raise ValueError("Open and private roots must be separate")
    if open_dir.exists() or private_dir.exists():
        raise ValueError("Use fresh output directories")
    open_dir.mkdir(mode=0o700)
    private_dir.mkdir(mode=0o700)
    catalog = json.loads(CATALOG.read_text())
    inputs = [MANIFEST, DIAGNOSTIC, *[ROOT / name for name in HISTORY],
              ROOT / "verification/README.md", DIAGNOSTIC.with_name("protocol.md"),
              DIAGNOSTIC.with_name("cx3_diagnostic_metrics.json"),
              ROOT / "review_annotation/blind_packet.py", Path(__file__)]
    audit = {
        "source_sha256": source_sha,
        "specification": {"name": specification.name, "sha256": digest(specification)},
        "input_sha256": {str(path.relative_to(ROOT)): digest(path) for path in inputs},
        "python_version": sys.version.split()[0],
        "unicode_version": unicodedata.unidata_version,
        "source_unique_ids": len(texts),
        "previous_development_ids": sorted(prior_dev),
        "diagnostic_ids": sorted(diagnostic_ids),
        "duplicate_group_by_id": groups,
        "excluded_group_count": len(excluded),
        "excluded_additional_duplicate_ids": sorted(
            rid for rid in texts if groups[rid] in excluded and rid not in prior_dev | diagnostic_ids
        ),
    }
    dump(private_dir / "sampling_audit.json", audit)

    def packet(destination, kind, main, cases):
        destination.mkdir(mode=0o700, exist_ok=kind == "open")
        ids = main + [rid for subset in cases.values() for rid in subset]
        split = {
            "version": f"{VERSION}-{kind}",
            "kind": kind,
            "source_sha256": source_sha,
            "catalog_version": catalog["version"],
            "catalog_sha256": digest(CATALOG),
            "aggregation_rule": RULE,
            "acceptance": ids,
            "main": main,
            "challenge": cases,
            "label_provenance": "pending independent human annotation and adjudication",
        }
        dump(destination / "split_ids.json", split)
        guide = ROOT / "verification/evaluation_protocol.md"
        (destination / "instructions.md").write_bytes(guide.read_bytes())
        for role in ("annotator_a", "annotator_b"):
            worksheet = destination / role
            worksheet.mkdir(mode=0o700)
            with (worksheet / "worksheet.jsonl").open("x", encoding="utf-8") as stream:
                for rid in sorted(ids, key=lambda rid: rank(rid, role)):
                    masked = redact(texts[rid], lambda _: SimpleNamespace(spans=[]))
                    row = {"review_id": rid, "text": masked, "status": "pending",
                           "fragments": [], "pairs": []}
                    stream.write(json.dumps(row, ensure_ascii=False) + "\n")
            dump(worksheet / "topics.json", [
                {"id": topic["id"], "name": topic["name"]} for topic in catalog["topics"]
            ])
            (worksheet / "instructions.md").write_bytes(guide.read_bytes())
            (worksheet / "taxonomy.md").write_bytes(
                (ROOT / "review_topics/ACCEPTANCE.md").read_bytes().split(b"## Inference")[0]
            )
        dump(destination / "annotation_record.template.json", {
            "sample_version": split["version"], "catalog_sha256": split["catalog_sha256"],
            "independent": None, "rule_approved": None, "annotator_a": None,
            "annotator_b": None, "adjudicator": None, "annotator_a_submitted_at": None,
            "annotator_b_submitted_at": None, "adjudicated_at": None,
            "annotator_a_sha256": None, "annotator_b_sha256": None, "gold_sha256": None,
        })
        dump(destination / "artifact_hashes.json", {
            str(path.relative_to(destination)): digest(path)
            for path in sorted(destination.rglob("*")) if path.is_file()
        })

    packet(open_dir, "open", main_ids[:120], challenge["open"])
    packet(private_dir / "closed", "closed", main_ids[120:], challenge["closed"])
    packet(private_dir / "official", "official", official, {})

    dump(private_dir / "artifact_hashes.json", {
        str(path.relative_to(private_dir)): digest(path)
        for path in sorted(private_dir.rglob("*")) if path.is_file()
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "specification", "open-dir", "private-dir"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.source, args.specification, args.open_dir, args.private_dir)
