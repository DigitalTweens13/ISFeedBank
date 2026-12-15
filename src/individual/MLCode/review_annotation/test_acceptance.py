import unittest

from . import spans
from .acceptance import predictions_from_assignments, score, validate


class AcceptanceTest(unittest.TestCase):
    def test_pair_metrics_include_missing_negative_topics(self):
        fragments = [
            {"review_id": "r", "fragment_id": "f1", "sentiment": "positive"},
            {"review_id": "r", "fragment_id": "f2", "sentiment": "negative"},
            {"review_id": "r", "fragment_id": "f3", "sentiment": "negative"},
        ]
        predictions = predictions_from_assignments(fragments, [
            {"fragment_id": "f1", "topic_id": 1},
            {"fragment_id": "f2", "topic_id": 1},
            {"fragment_id": "f3", "topic_id": None},
        ])
        result = score({("r", 1): "negative", ("r", 2): "negative"}, predictions)
        self.assertEqual(predictions, {("r", 1): "negative"})
        self.assertEqual(result["sentiment_accuracy"], 1.0)
        self.assertEqual(result["negative_recall"], 0.5)
        self.assertEqual(result["missed_negative_topics"], 1)

    def test_completed_annotation_must_match_fragments(self):
        row = {
            "review_id": "r", "status": "complete",
            "fragments": [{"topic_id": 1, "start": 2, "end": 6, "sentiment": "neutral"}],
            "pairs": [{"topic_id": 1, "sentiment": "neutral"}],
        }
        self.assertEqual(validate([row], {"r": "🙂 факт"}, {1}), {"r": {1: "neutral"}})
        row["pairs"][0]["sentiment"] = "positive"
        with self.assertRaisesRegex(ValueError, "pairs disagree"):
            validate([row], {"r": "🙂 факт"}, {1})

    def test_other_is_exclusive_but_empty_review_is_allowed(self):
        row = {"review_id": "r", "status": "complete", "fragments": [], "pairs": []}
        self.assertEqual(validate([row], {"r": ""}, {100, 101}, other_topic_id=100),
                         {"r": {}})
        for topic in (100, 101):
            row["fragments"].append(
                {"topic_id": topic, "start": 0, "end": 4, "sentiment": "neutral"}
            )
            row["pairs"].append({"topic_id": topic, "sentiment": "neutral"})
        with self.assertRaisesRegex(ValueError, "Other must be the only topic"):
            validate([row], {"r": "факт"}, {100, 101}, other_topic_id=100)

    def test_masked_text_preserves_coordinates(self):
        row = {
            "review_id": "r", "text": "██ факт", "status": "complete",
            "fragments": [{"topic_id": 1, "start": 3, "end": 7, "sentiment": "neutral"}],
            "pairs": [{"topic_id": 1, "sentiment": "neutral"}],
        }
        original = {"r": "🙂а факт"}
        self.assertEqual(validate([row], original, {1}), {"r": {1: "neutral"}})
        row["fragments"][0].update(start=0, end=2)
        with self.assertRaisesRegex(ValueError, "empty or repeated"):
            validate([row], original, {1})
        row["text"] = "█ факт"
        with self.assertRaisesRegex(ValueError, "offsets shifted"):
            validate([row], original, {1})

    def test_coordination_keeps_noun_list(self):
        text = "Карта и счёт удобные и выписку пришлось ждать три дня."
        self.assertEqual([text[start:end] for start, end in spans(text)],
                         ["Карта и счёт удобные", "выписку пришлось ждать три дня"])
