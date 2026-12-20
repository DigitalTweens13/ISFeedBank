"""One BG assignment policy for AMQP deliveries and durable case reconciliation."""
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import logging
import os
from uuid import UUID

from packages.contracts.pydantic import CasesEventV1, EventType
from pydantic import ValidationError

from case_processing import (CaseEventConsumer, CaseInfo, EmailOnlyChannel, InvalidEventError,
                             NotificationDispatcher, OwnerCandidate, PrimaryOwnerStrategy,
                             SlaCalculator, TopicSla)

from .contracts import FeedbackCase
from .store import InvalidAssignment, Store

logger = logging.getLogger(__name__)


class RegisteredCase:
    def __init__(self, store: Store, case):
        self.store = store
        self.case = case

    def owner_candidates(self, direction):
        if direction != self.case.direction:
            raise InvalidEventError("Unexpected product direction")
        return [OwnerCandidate(self.case.target_owner_id, 0)]

    def assign(self, case_id, owner_id, due_at):
        if case_id != self.case.case_id:
            raise InvalidEventError("Unexpected case ID")
        return self.store.assign_case(case_id, owner_id, due_at)


def _assign(store, case, notifications, severity=None):
    if not case.target_owner_id.strip() or case.created_at.utcoffset() is None:
        raise InvalidAssignment("Incomplete assignment snapshot")
    handler = CaseEventConsumer(
        RegisteredCase(store, case),
        SlaCalculator(TopicSla({case.direction: case.reaction_hours})),
        PrimaryOwnerStrategy(),
        NotificationDispatcher(EmailOnlyChannel(), notifications),
    )
    # Keep arbitrary REST review identifiers internal. Never send them as AMQP UUIDs.
    info = CaseInfo(UUID(case.case_id), case.review_id, case.created_at, severity, case.direction)
    return handler.assign_registered(info)


def handle_registered(store: Store, event: dict, notifications):
    """Validate message identity before using the immutable registration snapshot."""
    try:
        parsed = CasesEventV1.model_validate(event)
    except ValidationError as exc:
        raise InvalidEventError("Invalid case event") from exc
    if parsed.event_type != EventType.case_created:
        return None
    try:
        case = store.get_case(str(parsed.case_id))
        if (case is None or case.review_id != str(parsed.review_id)
                or ("direction" in event and case.direction != parsed.direction)
                or case.created_at != parsed.occurred_at):
            raise InvalidEventError("Event differs from registered case")
        return _assign(store, case, notifications, parsed.severity)
    except (InvalidAssignment, ValidationError, OverflowError) as exc:
        raise InvalidEventError("Invalid registered assignment") from exc


@lru_cache(maxsize=1)
def _attempt_limit(raw):
    try:
        attempts = int(raw)
    except ValueError:
        attempts = 0
    if attempts > 0:
        return attempts
    logger.error("Invalid ASSIGNMENT_MAX_ATTEMPTS, using 3 attempts")
    return 3


def assignment_attempts():
    return _attempt_limit(os.environ.get("ASSIGNMENT_MAX_ATTEMPTS", "3"))


def recover_assignments(store: Store, notifications, *, clock=None, limit=100, max_attempts=None):
    """Repair one bounded batch without a broker, a review payload or ML inference."""
    now = clock or datetime.now(timezone.utc)
    if max_attempts is None:
        max_attempts = assignment_attempts()
    if max_attempts < 1 or limit < 1:
        raise ValueError("Recovery limits must be positive")
    assigned = 0
    for row in store.pending_assignments(now, timedelta(seconds=15), limit):
        try:
            case = FeedbackCase(**row)
            if _assign(store, case, notifications) is not None:
                assigned += 1
        except (ValueError, OverflowError, *store.assignment_errors) as exc:
            # Do not log review content or validation input. Operational DB failures
            # propagate to the scheduler and do not exhaust individual retry budgets.
            reason = str(exc) if isinstance(exc, InvalidAssignment) else type(exc).__name__
            attempt = store.assignment_failed(row["case_id"], reason, now, max_attempts)
            logger.error("Assignment failed case_id=%s reason=%s attempt=%s limit=%s",
                         row["case_id"], reason, attempt, max_attempts)
    return assigned
