"""Produce two blinded CX3 annotation packets locally (requires natasha)."""

import argparse
import hashlib
import json
from pathlib import Path
import re

from .acceptance import load_source
from .split import MANIFEST

CATALOG_SHA = "db5c5e73d9c57b89e02cd7952809f0110de6b6071a52b5f201ab8d5768c4a43c"
MASK = "█"

PATTERNS = (
    r"(?:\b(?:https?|ftp)\s*:\s*/\s*/|\bwww\.)[^\s<>]+",
    r"(?<![\w@])(?:[\w-]+\.)+(?:ru|рф|su|com|net|org|io|me|biz|bank|info|online|pro|app|site|ly|cc)\b(?:[/#?][^\s<>]*)?",
    r"\b[\w.+%-]+@[\w.-]+\.[\w-]+",
    r"(?<!\w)@[\w.\-]+",
    r"(?<!\w)\+?\d(?:[ \t\u00a0().–-]*\d){6,}(?!\w)",
    r"\b[\d*хx•]{4,}(?:[ \t\u00a0-]+[\d*хx•]{4,}){2,}\b",
    r"\b(?:паспорт\w*|снилс|инн|фио|код из смс|номер (?:карты|сч[её]та|договора|заявки|обращения)|заявк[аиу]|обращени[еяю]|договор\w*)\s*(?:№|#|:|[-–])?\s*(?=[\w/-]*\d)[\w/-]{3,}\b",
    r"(?:№|#)\s*[A-Za-zА-Яа-яЁё]*\d[\w/-]{3,}",
    r"\b(?:дата рождения|родил(?:ся|ась))\s*:?\s*\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\b",
    r"\b(?:ул(?:ица)?\.?|проспект|пр-т|переулок|пер\.|шоссе|набережная|наб\.)\s+[А-ЯЁа-яё][А-ЯЁа-яё\d .,-]{1,60}?\s*,?\s*(?:д(?:ом)?\.?\s*)?\d+[\w/]*(?:\s*,?\s*(?:кв(?:артира)?\.?|офис|корп(?:ус)?\.?)\s*\d+)?",
    r"(?<!\w)[А-ЯЁ][а-яё]{1,20}-[а-яё]{1,6}(?:\s+[А-ЯЁ][а-яё]+){0,2}(?!\w)",
    r"(?<!\w)[А-ЯЁ][а-яё]{2,}\s+[А-ЯЁ]\.\s*(?:[А-ЯЁ]\.)?",
    r"(?<!\w)[А-ЯЁ]\.\s*[А-ЯЁ]\.(?:\s*[А-ЯЁ][а-яё]{2,})?",
    r"\b(?:поставлю|поставил[аи]?|ставлю|моя оценка|оценка)\s*[:—-]?\s*(?:[0-5]\s*(?:из\s*5|/\s*5|зв[её]зд\w*|балл\w*)|[0-5](?!\w))",
    r"[★☆⭐]+",
)
EXPRESSIONS = tuple(re.compile(pattern, 0 if index in (10, 11, 12) else re.I)
                    for index, pattern in enumerate(PATTERNS))

_ROLE_NAME = re.compile(
    r"(?i:\b(?:сотрудни\w+|представител\w+|курьер\w*|менеджер\w*|специалист\w*|"
    r"оператор\w*|зовут)\s+)"
    r"((?!(?:Газпромбанк|Банк|Представител))[А-ЯЁ][а-яё]{2,}(?:\s+[А-ЯЁ][а-яё]{2,})?)"
)
_STREET_NAME = re.compile(
    r"(?i:\b(?:ул(?:ица|ице|ицы|ицу)?\.?|проспект\w*|шоссе|переул\w*)\s+)"
    r"((?:[А-ЯЁ][а-яё-]+[ \t]*){1,3})"
)


def redact(text, ner):
    hidden = set()
    for pattern in EXPRESSIONS:
        for match in pattern.finditer(text):
            start, end = match.span()
            hidden.update(range(start, end))
    for pattern in (_ROLE_NAME, _STREET_NAME):
        for match in pattern.finditer(text):
            start, end = match.span(1)
            hidden.update(range(start, end))
    doc = ner(text)
    for span in doc.spans:
        if span.type in {"PER", "LOC"}:
            hidden.update(range(span.start, span.stop))
    return "".join(MASK if index in hidden and char not in "\r\n" else char
                   for index, char in enumerate(text))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("catalog", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    if hashlib.sha256(args.catalog.read_bytes()).hexdigest() != CATALOG_SHA:
        parser.error("Unexpected catalog checksum")

    from natasha import Doc, NewsEmbedding, NewsNERTagger, Segmenter

    segmenter = Segmenter()
    tagger = NewsNERTagger(NewsEmbedding())

    def tag(text):
        doc = Doc(text)
        doc.segment(segmenter)
        doc.tag_ner(tagger)
        return doc

    manifest = json.loads(MANIFEST.read_text())
    acceptance = manifest["acceptance"]
    development = json.loads(Path(__file__).with_name("development_labels.json").read_text())
    dev_ids = {row["review_id"] for row in development}
    assert dev_ids <= set(manifest["development"]) and not dev_ids.intersection(acceptance)
    texts = load_source(args.source, set(acceptance) | dev_ids, manifest["source_sha256"])
    redacted = {rid: redact(text, tag) for rid, text in texts.items()}
    for rid, text in texts.items():
        masked = redacted[rid]
        if len(masked) != len(text) or any(
            old != new and (new != MASK or old in "\r\n") for old, new in zip(text, masked)
        ):
            raise ValueError(f"{rid}: incompatible redaction offsets")

    args.destination.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name in ("annotator_a", "annotator_b"):
        with (args.destination / f"{name}.jsonl").open("x", encoding="utf-8") as stream:
            for rid in acceptance:
                stream.write(json.dumps({"review_id": rid, "text": redacted[rid],
                                         "status": "pending", "fragments": [], "pairs": []},
                                        ensure_ascii=False) + "\n")

    example_indices = (2, 3, 6, 7, 16, 17)
    examples = []
    fragments = [(row["review_id"], span) for row in development for span in row["fragments"]]
    for index in example_indices:
        rid, span = fragments[index]
        examples.append({**span, "text": redacted[rid][span["start"]:span["end"]]})
    print(json.dumps({"acceptance_rows": len(acceptance),
                      "masked_reviews": sum(texts[rid] != redacted[rid] for rid in acceptance),
                      "examples": examples}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
