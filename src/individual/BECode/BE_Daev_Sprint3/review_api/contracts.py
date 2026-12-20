from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .privacy import ProtectedText

Identifier = Annotated[str, Field(min_length=1)]
CaseId = Annotated[str, Field(json_schema_extra={"format": "uuid"})]
Sentiment = Literal["positive", "negative", "neutral"]
Status = Literal["queued", "awaiting_topics", "completed", "failed"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Review(Contract):
    review_id: Identifier
    text: Annotated[ProtectedText, Field(min_length=1)]
    published_at: date | datetime
    title: ProtectedText | None = None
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


class AnalyticsPeriod(Contract):
    date_from: date
    date_to: date
    reviews: int
    registered_cases: int
    unrouted_negatives: int
    positive: int
    negative: int
    neutral: int
    complaints: int
    complaint_share: float | None


class AnalyticsChange(Contract):
    complaints: int
    complaint_share: float | None


# Preserve the storage adapter imports and avoid schema-name collisions.
Period = AnalyticsPeriod
Change = AnalyticsChange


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


class RoutingDecision(Contract):
    topic_id: str
    case_id: CaseId | None
    direction: str | None
    unrouted_negative: bool
    reason: str


class ReviewResult(Contract):
    routing: list[RoutingDecision]
    review_id: Identifier
    pairs: list[TopicPair]
    case_drafts: list[CaseDraft]


Direction = Literal["cards", "mortgage", "mobile_app", "branches"]


class OwnerSettings(Contract):
    owner_id: Identifier = Field(pattern=r"^\S+$")


class RouteSettings(Contract):
    direction: Direction | None
    auto_create_case: bool = Field(strict=True)
    reaction_hours: int = Field(default=24, gt=0, strict=True)


class TopicRoute(RouteSettings):
    allowed_direction: Direction | None = None
    topic_id: Identifier
    name: str
    owner_id: str | None


class RouteSnapshot(TopicRoute):
    """Output always includes the resolved SLA and the allowed direction."""
    reaction_hours: int = Field(gt=0, strict=True)
    allowed_direction: Direction | None


class RouteEdit(RouteSettings):
    """Compare the original snapshot and update route and owner together."""
    expected: TopicRoute
    owner_id: Identifier = Field(pattern=r"^\S+$")
    direction: Direction


CaseStatus = Literal["new", "in_progress", "on_review", "rejected", "closed", "escalated"]


class RecentEvent(Contract):
    at: datetime
    to_status: CaseStatus


class FeedbackCase(Contract):
    case_id: CaseId
    review_id: str
    topic_id: str
    direction: Direction
    status: CaseStatus
    created_at: datetime
    target_owner_id: str
    reaction_hours: int
    owner_id: str | None
    due_at: datetime | None
    first_reaction_at: datetime | None
    escalated_at: datetime | None
    closed_at: datetime | None
    version: int


class CaseSummary(FeedbackCase):
    preview: str
    recent_events: list[RecentEvent]


class CaseEvent(Contract):
    at: datetime
    from_status: CaseStatus | None
    to_status: CaseStatus
    author_id: str
    reason: str | None


class CaseDetail(FeedbackCase):
    history: list[CaseEvent]
    review_text: str
    fragment_ids: list[str]
    complaint_ids: list[str]


class UnroutedNegative(Contract):
    review_id: str
    topic_id: str
    reason: str


# The outbox holds the original ISO strings. Keep the offset verbatim for ML retries.
class PendingCase(Contract):
    event_type: Literal["case_created"]
    case_id: CaseId
    review_id: str = Field(json_schema_extra={"format": "uuid"})
    occurred_at: str = Field(json_schema_extra={"format": "date-time"})
    direction: Direction


class PublishedCase(Contract):
    case_id: CaseId
    published: Literal[True]


class Evidence(Contract):
    fragments: list[Fragment]
    assignments: list[Assignment]
