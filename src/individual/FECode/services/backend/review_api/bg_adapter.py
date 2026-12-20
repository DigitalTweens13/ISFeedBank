"""Optional adapter for BG's CaseEventConsumer on the shared SQLite prototype."""

from packages.contracts.pydantic import CasesEventV1, EventType
from pydantic import ValidationError

from case_processing import (CaseEventConsumer, EmailOnlyChannel, InvalidEventError, NotificationDispatcher,
                             OwnerCandidate, PrimaryOwnerStrategy, SlaCalculator, TopicSla)

from .store import Store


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


def handle_registered(store: Store, event: dict, notifications):
    """Use the immutable route from registration even after a settings change."""
    try:
        parsed = CasesEventV1.model_validate(event)
    except ValidationError as exc:
        raise InvalidEventError("Invalid case event") from exc
    if parsed.event_type != EventType.case_created:
        return None
    case = store.get_case(str(parsed.case_id))
    if (case is None or case.review_id != str(parsed.review_id) or case.direction != parsed.direction
            or case.created_at != parsed.occurred_at):
        raise InvalidEventError("Event differs from registered case")
    handler = CaseEventConsumer(
        RegisteredCase(store, case),
        SlaCalculator(TopicSla({case.direction: case.reaction_hours})),
        PrimaryOwnerStrategy(),
        NotificationDispatcher(EmailOnlyChannel(), notifications),
    )
    return handler.handle(event)
