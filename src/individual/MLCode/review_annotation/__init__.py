"""Extract and classify sentiment-bearing spans from Russian bank reviews."""

import re
from typing import Callable, Literal, NotRequired, TypedDict

Sentiment = Literal["positive", "neutral", "negative"]
LABELS = ("positive", "neutral", "negative")


class Review(TypedDict):
    review_id: str | int
    text: str
    published_at: str
    title: NotRequired[str | None]
    rating: NotRequired[int | float | None]
    url: NotRequired[str | None]


class Fragment(TypedDict):
    review_id: str | int
    fragment_id: str
    start: int
    end: int
    text: str
    sentiment: Sentiment


_BOUNDARY = re.compile(
    r"[,;]\s*(?:но|зато|однако|а)\s+|;|[.!?…]+(?=\s|$)|[\r\n]+",
    re.IGNORECASE,
)
_COORDINATION = re.compile(
    r",?\s+и\s+(?=(?:(?:(?!\bи\b)[^,.;!?]){0,80}\b(?:пришлось|не\s+(?:приш[её]л\w*|работает|закрыл\w*|отвеча\w*))\b))",
    re.IGNORECASE,
)
_NEW_BOUNDARY = re.compile(
    rf"{_BOUNDARY.pattern}|{_COORDINATION.pattern}|"
    r"(?<!\d)\.(?=(?-i:[А-ЯЁ]))|,\s*(?=(?:заявку\s+отклонили|сегодня\s+как\s+вижу)\b)",
    re.IGNORECASE,
)
_BOILERPLATE = re.compile(
    r"оставьте отзыв, чтобы пользователи выбрали лучший банк", re.IGNORECASE
)
_TRIM = " \t\r\n,;:.!?…"


def spans(text: str, *, baseline: bool = False) -> list[tuple[int, int]]:
    result = []
    start = 0
    pattern = _BOUNDARY if baseline else _NEW_BOUNDARY
    for boundary in [*pattern.finditer(text), None]:
        end = boundary.start() if boundary else len(text)
        raw = text[start:end]
        trimmed = raw.strip(_TRIM)
        if trimmed and (baseline or not _BOILERPLATE.fullmatch(trimmed)):
            left = start + len(raw) - len(raw.lstrip(_TRIM))
            result.append((left, left + len(trimmed)))
        if boundary:
            start = boundary.end()
    return result


def annotate(
    review: Review, classify: Callable[[list[str]], list[Sentiment]],
    *, baseline: bool = False,
) -> list[Fragment]:
    text = review["text"]
    ranges = spans(text, baseline=baseline)
    if not ranges:
        return []
    parts = [text[start:end] for start, end in ranges]
    labels = classify(parts)
    if len(labels) != len(parts) or any(label not in LABELS for label in labels):
        raise ValueError("Classifier must return one valid label per fragment")
    review_id = review["review_id"]
    return [
        Fragment(review_id=review_id, fragment_id=f"{review_id}-{index}",
                 start=start, end=end, text=part, sentiment=label)
        for index, ((start, end), part, label) in enumerate(
            zip(ranges, parts, labels), start=1
        )
    ]
