"""Generate one ISFeedBank verification protocol and preserve its evidence."""

import argparse
import csv
import hashlib
import json
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
import unittest
from zoneinfo import ZoneInfo

from review_annotation.acceptance import RULE, read_jsonl
from review_annotation.split import MANIFEST
from .metrics import FORMULAS, THRESHOLDS, coverage, index, quality, ratio


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def parse():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "catalog", "output", "sentiment-encoder", "topic-encoder"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    for name in ("backend-python", "predictions", "gold", "annotator-a", "annotator-b",
                 "annotation-record", "frozen-config", "prediction-record", "reuse-measured-run", "split-manifest"):
        parser.add_argument(f"--{name}", type=Path)
    parser.add_argument("--threads", type=int, default=8)
    parser.add_argument("--quality-only", action="store_true", help="run only quality inference")
    parser.add_argument("--freeze-only", action="store_true")
    parser.add_argument("--skip-inference", action="store_true",
                        help="score only supplied JSONL; Ц2 and Ц5 remain unverified")
    parser.add_argument("--model-version", default="rumodernbert-small-ridge-rules-v2")
    args = parser.parse_args()
    for name in ("catalog", "sentiment_encoder", "topic_encoder"):
        setattr(args, name, getattr(args, name).absolute())
    if not all(path.is_dir() for path in (args.sentiment_encoder, args.topic_encoder)):
        parser.error("Provide local encoder directories to freeze model files")
    if args.reuse_measured_run and (args.freeze_only or args.skip_inference or args.quality_only or args.predictions or args.gold):
        parser.error("--reuse-measured-run is only for a functional Ц2/Ц5 replay")
    if args.quality_only and not args.gold:
        parser.error("--quality-only requires --gold")
    if args.threads < 1:
        parser.error("--threads must be positive")
    return args


def archive(source, destination):
    shutil.copyfile(source, destination)


def source_texts(path):
    result = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for record in csv.DictReader(stream):
            review = record["review_id"]
            if not review:
                raise ValueError("CSV contains an empty review_id")
            result.setdefault(review, record["text"])
    return result


def make_config(args, split, source_sha, topics, other_id):
    from importlib.metadata import version

    root = Path(__file__).resolve().parents[1]
    code = [path for group in ("review_annotation", "review_topics", "verification")
            for path in (root / group).glob("*.py")]
    code.append(root / "review_annotation" / "seed.json")
    return {
        "source_sha256": source_sha, "sample_version": split["version"],
        "split_sha256": digest(getattr(args, "split_manifest", None) or MANIFEST), "catalog_sha256": digest(args.catalog),
        "catalog_version": json.loads(args.catalog.read_text()).get("version"),
        "catalog_topics": sorted(topics, key=lambda x: (type(x).__name__, x)),
        "other_topic_id": other_id,
        "model_version": args.model_version, "threads": args.threads,
        "package_versions": {name: version(name) for name in ("torch", "transformers", "numpy")},
        "sentiment_encoder": str(args.sentiment_encoder), "topic_encoder": str(args.topic_encoder),
        "encoder_files_sha256": {
            name: {str(path.relative_to(directory)): digest(path)
                   for path in sorted(directory.rglob("*")) if path.is_file()}
            for name, directory in (("sentiment", args.sentiment_encoder), ("topics", args.topic_encoder))
        },
        "code_sha256": {str(path.relative_to(root)): digest(path) for path in sorted(code)},
        "aggregation": RULE, "thresholds": {k: list(v) for k, v in THRESHOLDS.items()},
        "formulas": FORMULAS, "cx2_sample": "all unique IDs outside cx3, lexicographic",
        "cx5_sample": "first 250 outside cx3 by sha256(cx5-v1:<review_id>), then ID",
    }


def check_provenance(args, config):
    paths = (args.annotator_a, args.annotator_b, args.gold)
    if not all(paths) or not args.annotation_record or not args.frozen_config:
        raise ValueError("Official Ц3 requires two annotations, adjudicated gold, record and frozen config")
    if len({path.resolve() for path in paths}) != 3:
        raise ValueError("Provide three separate annotation files")
    frozen = json.loads(args.frozen_config.read_text())
    if frozen["configuration"] != config:
        raise ValueError("Versions, sample, rules or thresholds differ from the frozen configuration")
    record = json.loads(args.annotation_record.read_text())
    if not (record.get("independent") is True
            and record.get("annotator_a") and record.get("annotator_b")
            and record["annotator_a"] != record["annotator_b"] and record.get("adjudicator")
            and record.get("rule_approved") is True):
        raise ValueError("Missing evidence of independent annotators, adjudication or rule approval")
    frozen_at = datetime.fromisoformat(frozen["frozen_at"])
    submitted_a = datetime.fromisoformat(record["annotator_a_submitted_at"])
    submitted_b = datetime.fromisoformat(record["annotator_b_submitted_at"])
    adjudicated = datetime.fromisoformat(record["adjudicated_at"])
    if not (frozen_at <= min(submitted_a, submitted_b) <= max(submitted_a, submitted_b) <= adjudicated):
        raise ValueError("Freeze, independent submission and adjudication dates are inconsistent")
    for key, path in zip(("annotator_a", "annotator_b", "gold"), paths):
        if record[f"{key}_sha256"] != digest(path):
            raise ValueError(f"{key} does not match the independent annotation record")
    if record["catalog_sha256"] != config["catalog_sha256"] or record["sample_version"] != config["sample_version"]:
        raise ValueError("Annotation record refers to a different catalog or sample")
    return paths


def protocol(results, output):
    rows = ["| Требование | Порог | Факт | Статус | Артефакт проверки |",
            "| --- | --- | --- | --- | --- |"]
    for entry in results:
        name, threshold, metric, artifact = entry
        value = metric["value"]
        if value is None:
            fact = metric["reason"]
        elif isinstance(value, bool):
            fact = "пройдено" if value else "ошибка"
        elif name.startswith("Ц5"):
            fact = f"{value:.2f} с"
        else:
            display = f"{value:.2%}" if name.startswith("Ц2") else f"{value:.4f}"
            fact = f"{display} ({metric['numerator']}/{metric['denominator']})"
        link = f"[{artifact}]({artifact})" if (output / artifact).is_file() else "—"
        rows.append(f"| {name} | {threshold} | {fact} | {metric['status']} | {link} |")
    (output / "protocol.md").write_text("# Протокол проверки ISFeedBank\n\n" + "\n".join(rows)
                                       + "\n", encoding="utf-8")


def pending(reason):
    return {"value": None, "status": "не проверено", "reason": reason}


def main():
    args = parse()
    args.source = args.source.resolve()
    repo = Path(__file__).resolve().parents[4]
    output = args.output.resolve()
    local_runs = Path(__file__).resolve().with_name("local_runs")
    if output.is_relative_to(repo) and not output.is_relative_to(local_runs):
        raise ValueError("Save the run outside the repository or in verification/local_runs")
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    manifest = args.split_manifest or MANIFEST
    split = json.loads(manifest.read_text())
    closed = split.get("kind") == "closed"
    if args.split_manifest and split.get("kind") not in {"closed", "official"}:
        raise ValueError("Provide a closed development or official manifest")
    if args.split_manifest and digest(args.catalog) != split["catalog_sha256"]:
        raise ValueError("Catalog differs from the annotation manifest")
    if closed and not (args.freeze_only or args.quality_only):
        raise ValueError("Use --quality-only for the closed development check")
    if args.split_manifest:
        strata = split["main"] + [rid for ids in split["challenge"].values() for rid in ids]
        if strata != split["acceptance"] or (not closed and split["challenge"]):
            raise ValueError("Invalid sample strata")
    if args.gold and not args.split_manifest:
        raise ValueError("Official Ц3 requires a fresh --split-manifest after the 2 December diagnostic")
    source_sha = digest(args.source)
    if source_sha != split["source_sha256"]:
        raise ValueError("Source CSV differs from the frozen split")
    all_texts = source_texts(args.source)
    acceptance_ids = split["acceptance"]
    if len(set(acceptance_ids)) != len(acceptance_ids) or not set(acceptance_ids) <= all_texts.keys():
        raise ValueError("Invalid acceptance ID manifest")
    catalog = json.loads(args.catalog.read_text())
    catalog_ids = [item["id"] for item in catalog["topics"]]
    if (not catalog_ids or any(type(key) not in (int, str) or key == "" for key in catalog_ids)
            or len(catalog_ids) != len(set(catalog_ids))):
        raise ValueError("Invalid or repeated topic IDs in frozen catalog")
    topics = set(catalog_ids)
    other_id = catalog.get("other_topic_id", "other" if "other" in topics else None)
    if other_id is not None and (type(other_id) not in (int, str) or other_id not in topics):
        raise ValueError("other_topic_id is outside the frozen catalog")
    config = make_config(args, split, source_sha, topics, other_id)
    dump(output / "configuration.json", config)
    measured_run = args.reuse_measured_run
    if measured_run:
        original = json.loads((measured_run / "configuration.json").read_text())
        differing = {key for key, value in config.items() if original.get(key) != value}
        if differing - {"code_sha256"}:
            raise ValueError(f"Recorded inference has a different configuration: {sorted(differing)}")
        archive(measured_run / "configuration.json", output / "inference_configuration.json")
    archive(manifest, output / "split_ids.json")
    archive(args.catalog, output / "catalog.json")
    if args.freeze_only:
        dump(output / "frozen_config.json", {"configuration": config,
                                            "frozen_at": datetime.now(ZoneInfo("Europe/Moscow")).isoformat()})
        return
    results = []
    suite = unittest.defaultTestLoader.loadTestsFromName("verification.test_metrics")
    tests_ok = unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()
    dump(output / "formula_tests.json", {"passed": tests_ok})
    if not tests_ok:
        raise ValueError("Formula regression tests failed")

    integration = pending("не задан Python с зависимостями REST")
    if args.backend_python:
        command = [str(args.backend_python.absolute()), "-m", "verification.integration", str(args.source)]
        try:
            test = subprocess.run(command, capture_output=True, text=True, timeout=60)
        except subprocess.TimeoutExpired as exc:
            test = subprocess.CompletedProcess(command, 1, stderr=str(exc))
        if test.returncode:
            dump(output / "integration.json", {"command": command, "stderr": test.stderr})
            integration = {"value": False, "status": "не выполнено"}
        else:
            dump(output / "integration.json", json.loads(test.stdout))
            integration = {"value": True, "status": "выполнено"}
    results.append(("Интеграция CSV / REST", "контрольный сценарий", integration, "integration.json"))
    results.append(("Формулы Ц2 и Ц3", "контрольные примеры",
                    {"value": True, "status": "выполнено"}, "formula_tests.json"))

    cx2_ids = sorted(all_texts.keys() - set(acceptance_ids))
    cx5_ids = sorted(cx2_ids, key=lambda key: (
        hashlib.sha256(f"cx5-v1:{key}".encode()).hexdigest(), key
    ))[:250]
    dump(output / "cx2_ids.json", cx2_ids)
    dump(output / "cx5_ids.json", cx5_ids)

    official = None
    if args.gold or args.predictions:
        from review_annotation.acceptance import load_source

        cx3_texts = load_source(args.source, set(acceptance_ids), source_sha)
        if not closed and len(cx3_texts) < 300:
            raise ValueError("Official Ц3 requires at least 300 distinct review IDs")
        if not args.gold:
            raise ValueError("--predictions requires --gold")
        official = check_provenance(args, config)
        human = [index(read_jsonl(path), cx3_texts, topics, human=True, other_id=other_id) for path in official]
        if args.predictions:
            if not args.prediction_record:
                raise ValueError("External predictions require --prediction-record")
            record = json.loads(args.prediction_record.read_text())
            if record != {"frozen_config_sha256": digest(args.frozen_config),
                          "predictions_sha256": digest(args.predictions)}:
                raise ValueError("Prediction provenance does not match the frozen configuration and JSONL")
            predicted = index(read_jsonl(args.predictions), cx3_texts, topics, other_id=other_id)
        elif args.skip_inference:
            raise ValueError("--skip-inference requires precomputed --predictions for Ц3")
        else:
            predicted = None

    def infer(ids, name):
        prediction_name, timing_name = f"{name}_predictions.jsonl", f"{name}_timing.json"
        if measured_run:
            if json.loads((measured_run / f"{name}_ids.json").read_text()) != ids:
                raise ValueError(f"{name}: recorded packet IDs differ")
            prediction = read_jsonl(measured_run / prediction_name)
            timing = json.loads((measured_run / timing_name).read_text())
            if timing["reviews"] != len(ids) or timing["fragments"] != sum(
                    len(row["fragments"]) for row in prediction):
                raise ValueError(f"{name}: timing and prediction counts differ")
            archive(measured_run / prediction_name, output / prediction_name)
        else:
            from .inference import run, write_jsonl

            prediction, timing = run(args.source, ids, output / "catalog.json",
                                     str(args.sentiment_encoder), str(args.topic_encoder), args.threads)
            write_jsonl(output / prediction_name, prediction)
        if timing["model_version"] != config["model_version"]:
            raise ValueError("Loaded sentiment model version differs from the frozen configuration")
        dump(output / timing_name, timing)
        return index(prediction, {key: all_texts[key] for key in ids}, topics, other_id=other_id), timing

    coverage_metrics = {key: pending("inference пропущен") for key in ("F10", "F11")}
    speed = pending("inference пропущен")
    if not (args.skip_inference or args.quality_only):
        if len(cx5_ids) != 250:
            raise ValueError("Ц5 requires exactly 250 distinct review IDs")
        print("Ц5: " + ("проверка сохранённого замера" if measured_run else "полный inference 250 отзывов"), flush=True)
        _, timing = infer(cx5_ids, "cx5")
        speed = ratio("P03", timing["seconds"], 1, None)
        print("Ц2: " + ("проверка сохранённых предсказаний" if measured_run else f"полный inference {len(cx2_ids)} отзывов"), flush=True)
        cx2, _ = infer(cx2_ids, "cx2")
        coverage_metrics = coverage(cx2, other_id, all_texts)
        coverage_metrics["catalog_has_other"] = other_id is not None
        dump(output / "cx2_metrics.json", coverage_metrics)

    quality_metrics = {key: pending("нет согласованного эталона и двойной разметки")
                       for key in ("F12", "F13", "F14")}
    if official and closed:
        with (manifest.parent / "closed_attempt.json").open("x", encoding="utf-8") as lock:
            json.dump({"frozen_config_sha256": digest(args.frozen_config),
                       "split_sha256": config["split_sha256"],
                       "started_at": datetime.now(ZoneInfo("Europe/Moscow")).isoformat()}, lock)
        if args.predictions:
            archive(args.predictions, output / "closed_predictions.jsonl")
            archive(args.prediction_record, output / "prediction_record.json")
        else:
            predicted, _ = infer(acceptance_ids, "closed")
        if make_config(args, split, digest(args.source), topics, other_id) != config:
            raise ValueError("Frozen inputs or implementation changed during the closed check")
        strata = {"main": split["main"], "challenge": [rid for ids in split["challenge"].values()
                                                      for rid in ids], **split["challenge"]}
        scores = {}
        for stratum, ids in strata.items():
            metrics = quality({rid: human[2][rid] for rid in ids}, {rid: predicted[rid] for rid in ids})
            scores[stratum] = {key: metrics[key] for key in ("F12", "F13", "F14", "topic_counts")}
        dump(output / "closed_dev_summary.json", {
            "sample_version": split["version"], "model_version": config["model_version"],
            "frozen_config_sha256": digest(args.frozen_config),
            "annotation_record_sha256": digest(args.annotation_record),
            "official_cx3": "не проверено", "metrics": scores,
        })
        dump(output / "artifact_hashes.json", {p.name: digest(p) for p in sorted(output.iterdir())})
        print(output / "closed_dev_summary.json")
        return
    if official:
        for path, name in zip(official, ("annotator_a", "annotator_b", "gold")):
            archive(path, output / f"{name}.jsonl")
        archive(args.annotation_record, output / "annotation_record.json")
        archive(args.frozen_config, output / "frozen_config.json")
        if args.predictions:
            archive(args.predictions, output / "cx3_predictions.jsonl")
            archive(args.prediction_record, output / "prediction_record.json")
        else:
            predicted, _ = infer(acceptance_ids, "cx3")
        if make_config(args, split, digest(args.source), topics, other_id) != config:
            raise ValueError("Frozen inputs or implementation changed during the official run")
        quality_metrics = quality(human[2], predicted)
        dump(output / "cx3_metrics.json", quality_metrics)

    results.extend([
        ("Ц2 / F10 — тематическое покрытие", "≥ 95 %", coverage_metrics["F10"], "cx2_metrics.json"),
        ("Ц2 / F11 — доля «Прочее»", "≤ 15 %", coverage_metrics["F11"], "cx2_metrics.json"),
        ("Ц3 / F12 — micro-F1", "≥ 0,70", quality_metrics["F12"], "cx3_metrics.json"),
        ("Ц3 / F13 — Accuracy тональности", "≥ 0,75", quality_metrics["F13"], "cx3_metrics.json"),
        ("Ц3 / F14 — полнота негатива", "≥ 0,85", quality_metrics["F14"], "cx3_metrics.json"),
        ("Ц5 / P03 — inference 250 отзывов", "≤ 180 с", speed, "cx5_timing.json"),
    ])
    dump(output / "report.json", results)
    protocol(results, output)
    dump(output / "artifact_hashes.json", {p.name: digest(p) for p in sorted(output.iterdir())})
    print(output / "protocol.md")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError) as exc:
        raise SystemExit(str(exc)) from exc
