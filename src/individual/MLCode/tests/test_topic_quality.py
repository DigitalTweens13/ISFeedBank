import unittest

import numpy as np

from review_topics.quality import anchors, assign_stable, extend_catalog, make_catalog, metrics, review_rows
from review_topics.taxonomy import OTHER


def fragment(review, index, text, label):
    return {"review_id": review, "fragment_id": f"{review}-{index}", "start": 0, "end": len(text),
            "text": text, "sentiment": label}


def catalog():
    vectors = np.zeros((len(anchors()), 16), dtype=np.float32)
    vectors[:, 0] = 1
    return make_catalog(vectors, encoder="test", revision="test", threshold=0.65,
                        complaint_threshold=0.87, margin=0.05)


class StableTopicQualityTest(unittest.TestCase):
    def test_explicit_other_and_empty_review_have_different_coverage(self):
        fragments = [fragment("other", 1, "Ничего конкретного", "neutral")]
        rows = list(review_rows(["other", "empty"], fragments, [
            {"fragment_id": "other-1", "topic_id": None, "complaint_id": None},
        ], other_id=OTHER))
        self.assertEqual(rows[0]["pairs"], [{"topic_id": OTHER, "sentiment": "neutral"}])
        self.assertEqual(rows[0]["fragments"][0]["topic_id"], OTHER)
        self.assertEqual(rows[1]["pairs"], [])
        outcome = metrics(rows, gold={"other": [OTHER], "empty": [101]})
        self.assertEqual(outcome["covered_reviews"], 1)
        self.assertEqual(outcome["other_reviews"], 1)
        self.assertEqual(outcome["micro_f1"], 2 / 3)

    def test_transfers_keep_delay_and_fee_as_independent_complaints(self):
        parts = [
            fragment("r", 1, "Перевод прошёл быстро", "positive"),
            fragment("r", 2, "Перевод завис после подтверждения", "negative"),
            fragment("r", 3, "комиссия оказалась выше ожидаемой", "negative"),
        ]
        vectors = np.ones((3, 16), dtype=np.float32)
        result = assign_stable(catalog(), parts, vectors)
        self.assertEqual([row["topic_id"] for row in result], [101, 101, 101])
        self.assertEqual([row["complaint_id"] for row in result], [None, 1001, 1002])
        rows = list(review_rows(["r"], parts, result, other_id=OTHER))
        self.assertEqual(rows[0]["pairs"], [{"topic_id": 101, "sentiment": "negative"}])

    def test_append_keeps_old_ids_and_sanitizes_references(self):
        before = catalog()
        fragments = [fragment(str(i), 1, "Распознавание голоса постоянно отклоняется", "negative")
                     for i in range(3)]
        vectors = np.eye(16, dtype=np.float32)[[1, 1, 1]]
        after = extend_catalog(before, fragments, vectors, candidates=1)
        for key in ("topics", "complaints"):
            self.assertEqual(after[key][:-1], before[key])
            self.assertEqual(len(after[key][-1]["references"]), 3)
            self.assertNotIn("text", after[key][-1]["references"][0])
        self.assertEqual(after["topics"][-1]["id"], 111)
        self.assertEqual(after["complaints"][-1]["id"], 1009)
        self.assertIs(extend_catalog(after, fragments, vectors, candidates=1), after)
