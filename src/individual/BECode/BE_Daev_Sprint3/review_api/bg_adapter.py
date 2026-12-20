"""One BG assignment policy for AMQP deliveries and durable case reconciliation."""
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import logging
import os
from time import monotonic
from uuid import UUID

from packages.contracts.pydantic import CasesEventV1, EventType
from pydantic import ValidationError

from case_processing import (CaseEventConsumer, CaseInfo, EmailOnlyChannel, InvalidEventError,
                             NotificationDispatcher, OwnerCandidate, PrimaryOwnerStrategy,
                             SlaCalculator, TopicSla)
from case_processing.memory import RecordingNotifyPort

from .contracts import FeedbackCase
from .event_failures import audit, identity, reconcile_registrations
from .store import InvalidAssignment, Store

logger = logging.getLogger(__name__)


class ObservedNotifyPort:
    """Best effort, only for the transaction winner and only after commit."""

    def __init__(self, port, kind):
        self.port = port
        self.kind = kind

    def send(self, notification):
        started = monotonic()
        audit("notify", "attempted", notification.case_id, reason=self.kind)
        try:
            self.port.send(notification)
        except Exception:
            outcome = "failed"
        else:
            outcome = "recorded_locally" if isinstance(self.port, RecordingNotifyPort) else "submitted"
        audit("notify", outcome, notification.case_id, reason=self.kind,
              elapsed_ms=(monotonic() - started) * 1000, error=outcome == "failed")


class RegisteredCase:
    def __init__(self, store: Store, case, retry_clock):
        self.retry_clock = retry_clock
        self.store = store
        self.case = case

    def owner_candidates(self, direction):
        if direction != self.case.direction:
            raise InvalidEventError("Unexpected product direction")
        return [OwnerCandidate(self.case.target_owner_id, 0)]

    def assign(self, case_id, owner_id, due_at):
        if case_id != self.case.case_id:
            raise InvalidEventError("Unexpected case ID")
        return self.store.assign_case(case_id, owner_id, due_at, retry_clock=self.retry_clock)


def _assign(store, case, notifications, severity=None, *, retry_clock=None):
    if not case.target_owner_id.strip() or case.created_at.utcoffset() is None:
        raise InvalidAssignment("Incomplete assignment snapshot")
    handler = CaseEventConsumer(
        RegisteredCase(store, case, retry_clock),
        SlaCalculator(TopicSla({case.direction: case.reaction_hours})),
        PrimaryOwnerStrategy(),
        NotificationDispatcher(EmailOnlyChannel(), ObservedNotifyPort(notifications, 'assignment')),
    )
    # Keep arbitrary REST review identifiers internal. Never send them as AMQP UUIDs.
    info = CaseInfo(UUID(case.case_id), case.review_id, case.created_at, severity, case.direction)
    return handler.assign_registered(info)


class MissingRegistration(InvalidEventError):
    def __init__(self, key):
        super().__init__("Missing registration")
        self.key = key


class UnsupportedEvent(InvalidEventError):
    pass


def handle_registered(store: Store, event: dict, notifications, *, queue=None):
    """Match the registered snapshot before spending any of its retry budget."""
    started = monotonic()
    try:
        parsed = CasesEventV1.model_validate(event)
        cid = str(parsed.case_id)
        key = identity(cid, str(parsed.review_id), parsed.occurred_at, parsed.direction)
    except (ValidationError, OverflowError):
        raise InvalidEventError("Invalid case event") from None
    if parsed.event_type != EventType.case_created:
        raise UnsupportedEvent("Unsupported event type")
    with store.transaction() as db:
        row = db.execute("SELECT * FROM feedback_case WHERE case_id=?", (cid,)).fetchone()
        suppressed = db.execute("SELECT 1 FROM case_outbox WHERE case_id=? AND suppressed=1", (cid,)).fetchone()
        failure = db.execute("SELECT attempts,retry_at FROM assignment_failure WHERE case_id=?", (cid,)).fetchone()
        quarantined = db.execute("""
            SELECT attempts FROM case_event_failure WHERE fingerprint=? AND result='quarantine'
        """, (key,)).fetchone()
    if quarantined:
        audit(queue, "quarantine", cid, key=key, attempt=quarantined["attempts"], reason="terminal")
        return None
    if not row:
        if suppressed:
            audit(queue, "suppressed", cid)
            return None
        raise MissingRegistration(key)
    try:
        created = datetime.fromisoformat(row["created_at"])
    except (TypeError, ValueError):
        raise InvalidEventError("Invalid creation time") from None
    if (row["review_id"] != str(parsed.review_id) or created != parsed.occurred_at
            or ("direction" in event and row["direction"] != parsed.direction)):
        raise InvalidEventError("Event differs from registered case")
    if suppressed or row["owner_id"] is not None or row["status"] != "new":
        outcome = "duplicate" if row["owner_id"] is not None else "inactive"
        audit(queue, "suppressed" if suppressed else outcome, cid)
        return None
    if failure:
        audit(queue, "deferred" if failure["retry_at"] else "exhausted", cid,
              attempt=failure["attempts"], reason="assignment_failure")
        return None
    try:
        result = _assign(store, FeedbackCase(**row), notifications, parsed.severity)
    except (ValueError, OverflowError, *store.assignment_errors, *store.temporary_errors) as exc:
        if queue is None:
            raise
        assignment_failed(store, cid, exc, datetime.now(timezone.utc), assignment_attempts(), queue, started)
        return None
    audit(queue, "assigned" if result else "skipped", cid, elapsed_ms=(monotonic() - started) * 1000)
    return result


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
    reconcile_registrations(store, now, max_attempts, limit)
    assigned = 0
    for row in store.pending_assignments(now, timedelta(seconds=15), limit):
        started = monotonic()
        try:
            case = FeedbackCase(**{k: row[k] for k in FeedbackCase.model_fields})
            if _assign(store, case, notifications, retry_clock=now) is not None:
                audit("db", "recovered", case.case_id, attempt=row["previous_attempts"] + 1,
                      elapsed_ms=(monotonic() - started) * 1000)
                assigned += 1
        except (ValueError, OverflowError, *store.assignment_errors, *store.temporary_errors) as exc:
            assignment_failed(store, row["case_id"], exc, now, max_attempts, "db", started)
    return assigned


def assignment_failed(store, cid, exc, now, limit, queue, started):
    # Leave AMQP unacked if the store cannot record the failure. Never log SQL
    # or exception messages (including Pydantic's input_value).
    reason = "temporary" if isinstance(exc, store.temporary_errors) else type(exc).__name__
    attempt = store.assignment_failed(cid, reason, now, limit)
    if attempt is not None:
        audit(queue, "exhausted" if attempt >= limit else "retry", cid,
              reason=reason, attempt=attempt, error=True, elapsed_ms=(monotonic() - started) * 1000)
