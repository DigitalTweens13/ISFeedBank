import unittest

from .acceptance import aggregate
from .candidate import ContextSentiment, revise_sentiment


class ContextSentimentTest(unittest.TestCase):
    def test_scoped_negation_and_conditions(self):
        for text, expected in (
            ("Вопросов к безопасности не возникло", "positive"),
            ("Никаких сбоев не было", "positive"),
            ("Комиссия не выше ожидаемой", "neutral"),
            ("По этим картам ограничений нет", "neutral"),
            ("По этому тарифу комиссия отсутствует", "neutral"),
            ("Перевод не поступил, хотя обслуживание понравилось", "negative"),
            ("Не понравилось, что пришлось ждать", "negative"),
        ):
            with self.subTest(text=text):
                self.assertEqual(revise_sentiment(text, "negative"), expected)

    def test_topic_priority_is_unchanged(self):
        texts = ["Всё супер", "Пришлось ждать два часа", "Карту привезли быстро"]
        labels = ContextSentiment(lambda _: ["negative", "neutral", "negative"])(texts)
        self.assertEqual(labels, ["positive", "negative", "positive"])
        self.assertEqual(aggregate([{"topic_id": t, "sentiment": v}
                                    for t, v in zip((109, 109, 102), labels)]),
                         {109: "negative", 102: "positive"})
