"""Prepare the open packet's spreadsheet input and import completed copies."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from review_annotation import LABELS
from review_annotation.acceptance import aggregate, load_source, read_jsonl, validate

ROOT = Path(__file__).resolve().parents[1]
PACKET = Path(__file__).with_name("local_runs") / "2026-12-02-evaluation-open"
CATALOG = ROOT / "review_topics" / "catalog_v1.json"
COMPLETE = "Готово"
NAMES_AND_PLACES = re.compile(
    r"(?<!\w)(?:Авловский|Александр[ау]?|Алексе[йюя]|Альбин[ауе]|Андреевич\w*|Анн[ауе]|"
    r"Арт[её]м[ау]?|Василин[ауе]|Виктор(?:ия|ию|ии|а|у|ом)?|Владимир\w*|"
    r"Дарь[яюе]|Денис[ау]?|Дим[аеу]|Дмитри[йюя]|Екатерин[аыеу]|Иль[яеию]|"
    r"Ирин[ауе]|Карин[ауе]|Качадов\w*|Кристин[аеуы]|Ксени[яию]|Любовь|"
    r"Марин[ауеы]|Надежд[аыуе]|Наталь[яеюи]|Ольг[ауеи]|Олес[яиюе]|Пав[е]?л(?:а|ом|у)?|"
    r"Подшибякин\w*|Регин[ауе]|Резед[ауе]|Роман[ау]?|Серге[йяем]+|"
    r"Станислав[ау]?|Татьян[ауеы]|Юли[яию]|"
    r"Нижн\w+\s+Новгород\w*|Нов\w+\s+Уренго\w*|Санкт[- ]Петербург\w*|"
    r"Балаших\w*|Барнаул\w*|Дмитров\w*|Екатеринбург\w*|Казан[ьи]|"
    r"Красногорск\w*|Краснодар\w*|Краснокамск\w*|Москв\w*|"
    r"Новосибирск\w*|Новоуральск\w*|Омск\w*|Оренбург\w*|"
    r"Первоуральск\w*|Петербург\w*|Челябинск\w*|Алтайский|Выборгский|"
    r"Гагарина|Гримау|Гудзон|Дзержинского|Коровинское|Кутузовский|Ленина|"
    r"Марксистский|Московск\w*|Райкина|Рязанского)(?!\w)", re.I
)
EXTRA = (
    re.compile(r"[\w.+%-]+@[\w.-]+", re.I),
    re.compile(r"(?<!\w)(?:[\d*хx•]*\d[\d*хx•]*[*хx•][\d*хx•]+|\*\d{4})(?!\w)", re.I),
    re.compile(r"(?<!\w)(?:[A-Z]\.\s+)?(?:I-n|Lin)(?!\w)"),
    re.compile(r"(?<!\w)[А-Яа-яЁё][–-](?:ий|ой|ая|ва|ву|ые)(?!\w)"),
    re.compile(r"(?i)\b(?:проспект\w*|пр-кт|шоссе|дом|д\.)[ \t,]*(?:дом[ \t]+)?\d+[а-яa-z/\d]*"),
    re.compile(r"█+[ \t]+\d+[а-яa-z/\d]*(?![\w.,])", re.I),
    re.compile(r"(?i)\bбанки\.ру\b"),
    re.compile(r"(?i)\b[1-5]\s*(?:/|из)\s*5\b"),
    re.compile(r"(?i)\b[1-5]\s+зв[её]зд\w*\b"),
)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def display_text(text):
    for pattern in (NAMES_AND_PLACES, *EXTRA):
        text = pattern.sub(lambda match: re.sub(r"[^\r\n]", "█", match[0]), text)
    return text


def normalize(text):
    return text.replace("\r\n", "\n").replace("\r", "\n")


def inputs(source):
    hashes = json.loads((PACKET / "artifact_hashes.json").read_text())
    for name in ("split_ids.json", *(f"annotator_{s}/worksheet.jsonl" for s in "ab")):
        if digest(PACKET / name) != hashes[name]:
            raise ValueError(f"Контрольная сумма пакета изменилась: {name}")
    manifest = json.loads((PACKET / "split_ids.json").read_text())
    ids = manifest["acceptance"]
    if manifest["kind"] != "open" or len(ids) != 150 or len(set(ids)) != 150:
        raise ValueError("Ожидался открытый пакет из 150 уникальных ID")
    if digest(CATALOG) != manifest["catalog_sha256"]:
        raise ValueError("Изменился каталог тем")
    catalog = json.loads(CATALOG.read_text())
    original = load_source(source, set(ids), manifest["source_sha256"])
    packets = {}
    for side in "AB":
        rows = read_jsonl(PACKET / f"annotator_{side.lower()}" / "worksheet.jsonl")
        if len(rows) != len(ids) or {r["review_id"] for r in rows} != set(ids):
            raise ValueError(f"{side}: неполный набор ID")
        packets[side] = {}
        for row in rows:
            rid = row["review_id"]
            masked = display_text(row["text"])
            raw = original[rid]
            if len(masked) != len(raw) or any(
                old != new and (new != "█" or old in "\r\n")
                for old, new in zip(raw, masked)
            ):
                raise ValueError(f"{rid}: маска сдвигает координаты")
            packets[side][rid] = masked
    if packets["A"] != packets["B"]:
        raise ValueError("Тексты разметчиков различаются")
    return ids, catalog, original, packets


def interval(text, quote, occurrence):
    visible = normalize(text)
    quote = normalize(quote)
    matches = [match.start() for match in
               re.finditer(r"(?=" + re.escape(quote) + ")", visible)]
    if occurrence is None and len(matches) == 1:
        occurrence = 1
    if type(occurrence) is not int or not 1 <= occurrence <= len(matches):
        raise ValueError(f"Совпадений цитаты: {len(matches)}. Проверьте цитату и номер совпадения")
    start = matches[occurrence - 1]
    end = start + len(quote)
    boundaries = [0, *(match.end() for match in re.finditer(r"\r\n|[\s\S]", text))]
    return boundaries[start], boundaries[end]


def import_book(path, side, ids, catalog, original, masked, *, expected_title=None):
    from openpyxl import load_workbook

    book = load_workbook(path, read_only=True, data_only=False)
    try:
        reviews = book["Отзывы"]
        if reviews["B2"].value != (expected_title or f"Открытый пакет · {side}"):
            raise ValueError(f"Ожидалась книга {side}")
        seen = set()
        for number, (rid, text, status) in enumerate(
            reviews.iter_rows(min_row=6, min_col=2, max_col=4, values_only=True), 6
        ):
            if (rid, text, status) == (None, None, None):
                continue
            if rid not in masked or rid in seen:
                raise ValueError(f"Отзывы, строка {number}: неизвестный или повторный ID")
            if not isinstance(text, str) or normalize(text) != normalize(masked[rid]):
                raise ValueError(f"Отзывы, строка {number}: текст изменён")
            if status != COMPLETE:
                raise ValueError(f"Отзывы, строка {number}: выберите «{COMPLETE}»")
            seen.add(rid)
        if seen != set(ids):
            raise ValueError(f"Отзывы: отсутствует {len(set(ids) - seen)} ID")

        fragments = {rid: [] for rid in ids}
        topics = {topic["id"] for topic in catalog["topics"]}
        topic_inputs = {f'{topic["id"]} — {topic["name"]}': topic["id"]
                        for topic in catalog["topics"]}
        for number, (rid, topic, sentiment, quote, occurrence) in enumerate(
            book["Фрагменты"].iter_rows(min_row=6, min_col=2, max_col=6), 6
        ):
            cells = (rid, topic, sentiment, quote, occurrence)
            if all(cell.value is None for cell in cells):
                continue
            try:
                if any(cell.data_type == "f" for cell in cells):
                    raise ValueError("Вводите значения без формул")
                rid, topic, sentiment, quote, occurrence = (cell.value for cell in cells)
                if isinstance(rid, int):
                    rid = str(rid)
                if rid not in masked:
                    raise ValueError("Неизвестный ID")
                if type(topic) is str:
                    topic = topic_inputs.get(topic)
                if type(topic) is not int or topic not in topics or sentiment not in LABELS:
                    raise ValueError("Выберите тему из каталога и тональность из списка")
                if not isinstance(quote, str) or not quote.replace("█", "").strip():
                    raise ValueError("Вставьте содержательную точную цитату")
                start, end = interval(masked[rid], quote, occurrence)
                fragments[rid].append(dict(topic_id=topic, start=start, end=end,
                                           sentiment=sentiment))
            except ValueError as error:
                raise ValueError(f"Фрагменты, строка {number}: {error}") from error
        rows = []
        for rid in ids:
            spans = fragments[rid]
            pairs = [dict(topic_id=topic, sentiment=label)
                     for topic, label in sorted(aggregate(spans).items())]
            rows.append(dict(review_id=rid, status="complete", fragments=spans, pairs=pairs))
        validate([{**row, "text": masked[row["review_id"]]} for row in rows],
                 original, topics, other_topic_id=catalog["other_topic_id"])
        return rows
    finally:
        book.close()


def write_jsonl(path, rows):
    # Publish only a fully written file, preserving any prior submissions.
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent) as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
        stream.flush()
        os.link(stream.name, path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("prepare")
    convert = commands.add_parser("import")
    convert.add_argument("side", choices=["A", "B"])
    convert.add_argument("workbook", type=Path)
    convert.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        ids, catalog, original, packets = inputs(args.source)
        if args.command == "prepare":
            definitions = {}
            for line in (PACKET / "annotator_a" / "taxonomy.md").read_text().splitlines():
                fields = [part.strip() for part in line.split("|")]
                if len(fields) == 5 and fields[1].isdigit():
                    definitions[int(fields[1])] = fields[3]
            print(json.dumps({
                "topics": [[t["id"], t["name"], definitions[t["id"]]]
                           for t in sorted(catalog["topics"], key=lambda t: t["id"])],
                "reviews": {side: [[rid, normalize(text)] for rid, text in rows.items()]
                            for side, rows in packets.items()},
            }, ensure_ascii=False))
            return
        rows = import_book(args.workbook, args.side, ids, catalog, original, packets[args.side])
        write_jsonl(args.output, rows)
        print(f"{args.side}: проверено и записано {len(rows)} отзывов")
    except (ValueError, KeyError, OSError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
