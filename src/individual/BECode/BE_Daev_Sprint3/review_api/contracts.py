from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Identifier = Annotated[str, Field(min_length=1)]
Sentiment = Literal["positive", "negative", "neutral"]
Status = Literal["queued", "awaiting_topics", "completed", "failed"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Review(Contract):
    review_id: Identifier
    text: Annotated[str, Field(min_length=1)]
    published_at: date | datetime
    title: str | None = None
    rating: Annotated[float, Field(allow_inf_nan=False)] | None = None
    url: str | None = None


class Fragment(Contract):
    review_id: Identifier
    fragment_id: Identifier
    start: int = Field(ge=0, strict=True)
    end: int = Field(gt=0, strict=True)
    text: Annotated[str, Field(min_length=1)]
    sentiment: Sentiment


class Assignment(Contract):
    fragment_id: Identifier
    topic_id: Identifier | None
    complaint_id: Identifier | None


class Job(Contract):
    job_id: Identifier
    review_id: Identifier
    status: Status
    error: str | None


class Failure(Contract):
    error: Annotated[str, Field(min_length=1)]


class Period(Contract):
    date_from: date
    date_to: date
    reviews: int
    positive: int
    negative: int
    neutral: int
    complaints: int
    complaint_share: float | None


class Change(Contract):
    complaints: int
    complaint_share: float | None


class Analytics(Contract):
    selected: Period
    previous: Period
    change: Change


class TopicPair(Contract):
    topic_id: Identifier
    sentiment: Sentiment


class CaseDraft(Contract):
    topic_id: Identifier
    fragment_ids: list[Identifier]
    complaint_ids: list[Identifier]


class ReviewResult(Contract):
    review_id: Identifier
    pairs: list[TopicPair]
    case_drafts: list[CaseDraft]
