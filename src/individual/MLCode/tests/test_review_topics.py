import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from review_topics import Catalog, assign, discover, fit


class ReviewTopicsTest(unittest.TestCase):
    def test_annotation_contract_and_complaint_scope(self):
        fixture = Path(__file__).parent.parent / "review_annotation" / "examples.json"
        data = json.loads(fixture.read_text(encoding="utf-8"))
        fragments = data["fragments"]
        for fragment in fragments:
            self.assertEqual(data["review"]["text"][fragment["start"]:fragment["end"]],
                             fragment["text"])
        vectors = np.array([[1, 0], [1, 0.1]], dtype=np.float32)
        catalog = fit(fragments, vectors, "test", topic_count=1)
        self.assertEqual(assign(catalog, fragments, vectors, "test"), [
            {"fragment_id": fragments[0]["fragment_id"], "topic_id": 1, "complaint_id": None},
            {"fragment_id": fragments[1]["fragment_id"], "topic_id": 1, "complaint_id": 1},
        ])
        self.assertEqual(assign(catalog, fragments[:1], [[0, 1]], "test"), [
            {"fragment_id": fragments[0]["fragment_id"], "topic_id": None, "complaint_id": None},
        ])
        with self.assertRaises(ValueError):
            assign(catalog, fragments, vectors, "another model")

    def test_discovery_preserves_catalog_and_is_repeatable(self):
        known = [{"review_id": "known", "fragment_id": "known-1", "text": "Перевод",
                  "sentiment": "negative"}]
        unknown = [
            {"review_id": str(i), "fragment_id": f"{i}-1", "text": "Банкомат",
             "sentiment": "negative"}
            for i in range(3)
        ]
        catalog = fit(known, [[1, 0]], "test", topic_count=1)
        vectors = [[0, 1]] * 3
        self.assertIs(discover(catalog, [unknown[0]] * 3, vectors, "test", candidates=1), catalog)
        updated = discover(catalog, unknown, vectors, "test", candidates=1)
        self.assertEqual(updated.topics[:1], catalog.topics)
        self.assertEqual(updated.complaints[:1], catalog.complaints)
        self.assertEqual([(group.id, group.topic_id) for group in updated.complaints],
                         [(1, 1), (2, 2)])
        with TemporaryDirectory() as directory:
            path = Path(directory) / "catalog.json"
            updated.save(path)
            reopened = Catalog.load(path)
        self.assertEqual(reopened, updated)
        self.assertIs(discover(reopened, unknown, vectors, "test", candidates=1), reopened)
