import argparse
import csv
import json
from datetime import datetime
from pathlib import Path

from .contracts import Review
from .store import Store, default_store


def import_csv(path: Path, store: Store) -> dict[str, int]:
    imported = duplicates = 0
    with path.open(encoding="utf-8-sig", newline="") as source, store.transaction(write=True) as db:
        reader = csv.DictReader(source)
        if not {"review_id", "date", "text"}.issubset(reader.fieldnames or ()):
            raise ValueError("CSV requires review_id, date, and text")
        for record in reader:
            try:
                review = Review(
                    review_id=record["review_id"], text=record["text"],
                    published_at=datetime.strptime(record["date"], "%d.%m.%Y").date(),
                    title=record.get("title") or None, rating=record.get("rating") or None,
                    url=record.get("url") or None,
                )
            except (TypeError, ValueError) as exc:
                raise ValueError(f"CSV line {reader.line_num}: {exc}") from exc
            if store.insert(db, review):
                imported += 1
            else:
                duplicates += 1
    return {"imported": imported, "duplicates": duplicates}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Import reviews from all_reviews.csv")
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(import_csv(args.path, default_store())))
    except (OSError, ValueError, csv.Error) as exc:
        parser.exit(1, f"{exc}\n")
