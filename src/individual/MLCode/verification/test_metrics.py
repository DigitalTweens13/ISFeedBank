import unittest

from .metrics import coverage, index, quality


def part(fragment_id, topic, sentiment, start, end):
    return {"fragment_id": fragment_id, "topic_id": topic, "sentiment": sentiment,
            "start": start, "end": end}


def review(review_id, fragments, pairs):
    return {"review_id": review_id, "status": "complete", "fragments": fragments,
            "pairs": [{"topic_id": topic, "sentiment": label} for topic, label in pairs]}


class MetricsTests(unittest.TestCase):
    def test_micro_f1_accuracy_and_negative_recall(self):
        texts, topics = {"01": "ABC DEF GHI", "02": "ABC"}, {1, 2, 3, 4}
        gold = [
            review("01", [part("ga", 1, "negative", 0, 3), part("gb", 2, "positive", 4, 7),
                          part("gc", 3, "negative", 8, 11)],
                   [(1, "negative"), (2, "positive"), (3, "negative")]),
            review("02", [part("gd", 1, "negative", 0, 3)], [(1, "negative")]),
        ]
        predicted = [
            review("01", [part("pa", 1, "positive", 0, 3), part("pb", 2, "positive", 4, 7),
                          part("pc", 2, "positive", 4, 7), part("pd", 4, "negative", 8, 11)],
                   [(1, "positive"), (2, "positive"), (4, "negative")]),
            review("02", [part("pe", 1, "negative", 0, 3)], [(1, "negative")]),
        ]
        result = quality(index(gold, texts, topics, human=True), index(predicted, texts, topics))
        self.assertEqual(result["topic_counts"], {"tp": 3, "fn": 1, "fp": 1})
        self.assertEqual(result["F12"]["value"], 6 / 8)
        self.assertEqual(result["F13"]["value"], 2 / 3)
        self.assertEqual(result["F14"]["value"], 1 / 3)
        self.assertEqual(result["negative_missed_topic"], 1)
        self.assertEqual(result["negative_wrong_sentiment"], 1)
        self.assertEqual(result["diagnostics"]["topic_no_matching_assignment_on_overlap"], 1)
        self.assertEqual(result["diagnostics"]["sentiment_no_matching_label_on_overlap"], 1)

    def test_mixed_priority_null_and_explicit_numeric_other(self):
        texts, topics = {"01": "ABC DEF", "02": "ABC", "03": "ABC", "04": "ABC"}, {1, 100}
        rows = [
            review("01", [part("a", 1, "positive", 0, 3), part("b", 1, "negative", 4, 7)],
                   [(1, "negative")]),
            review("02", [part("c", 100, "neutral", 0, 3)], [(100, "neutral")]),
            review("03", [part("d", None, "negative", 0, 3)], []),
            review("04", [], []),
        ]
        checked = index(rows, texts, topics, other_id=100)
        result = coverage(checked, 100)
        self.assertEqual(result["F10"]["value"], 2 / 4)
        self.assertEqual(result["F11"]["value"], 1 / 4)
        self.assertEqual(result["subject_reviews"], 1)
        self.assertEqual(result["reviews_without_fragments"], 1)
        self.assertEqual(result["reviews_with_fragments_without_topic"], 1)
        self.assertEqual(result["fragment_coverage"], 3 / 4)
        rows[0]["pairs"][0]["sentiment"] = "positive"
        with self.assertRaisesRegex(ValueError, "pairs disagree"):
            index(rows, texts, topics)

    def test_whitespace_prediction_keeps_valid_offsets_for_diagnostics(self):
        row = review("01", [part("a", None, "neutral", 0, 1)], [])
        texts = {"01": "\u00a0"}
        result = coverage(index([row], texts, {1}), texts=texts)
        self.assertEqual(result["whitespace_only_fragments"], 1)
        self.assertEqual(result["F10"]["value"], 0)

    def test_undefined_metrics_have_reason(self):
        for result, keys in ((coverage({}), ("F10", "F11")),
                             (quality({}, {}), ("F12", "F13", "F14"))):
            for key in keys:
                with self.subTest(key=key):
                    self.assertIsNone(result[key]["value"])
                    self.assertEqual(result[key]["denominator"], 0)
                    self.assertEqual(result[key]["status"], "не проверено")
                    self.assertTrue(result[key]["reason"])

    def test_id_validation(self):
        base = review("01", [part("a", 1, "positive", 0, 3)], [(1, "positive")])
        with self.assertRaisesRegex(ValueError, "Missing"):
            index([], {"01": "ABC"}, {1})
        with self.assertRaisesRegex(ValueError, "repeated review_id"):
            index([base, base], {"01": "ABC"}, {1})
        with self.assertRaisesRegex(ValueError, "unexpected"):
            index([{**base, "review_id": 1}], {"01": "ABC"}, {1})
        with self.assertRaisesRegex(ValueError, "outside"):
            index([base], {"01": "ABC"}, {"1"})


if __name__ == "__main__":
    unittest.main()
