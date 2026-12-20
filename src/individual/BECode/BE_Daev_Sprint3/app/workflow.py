"""Case lifecycle for the local educational profile."""
import logging
from datetime import datetime, timezone
from uuid import UUID
from typing import get_args
from review_api.contracts import Direction

from case_processing import Channel, Notification
from case_processing.memory import RecordingNotifyPort
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from review_api.bg_adapter import ObservedNotifyPort, recover_assignments
from review_api.event_failures import safe_id

TRANSITIONS = {
    'new': {'in_progress'}, 'escalated': {'in_progress'},
    'in_progress': {'on_review', 'closed', 'rejected'},
    'on_review': {'in_progress', 'closed', 'rejected'},
}


class Change(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    # The session enforces these constraints with 403, not a validation 422.
    role: str = Field(json_schema_extra={"const": "product_owner"})
    direction: str = Field(json_schema_extra={"enum": list(get_args(Direction))})
    owner: str
    expected_version: int = Field(ge=1, strict=True)
    # Describe the allowed targets. Check the actual transition only after
    # verifying ownership and version so stale commands still receive 409.
    to_status: str = Field(json_schema_extra={"enum": sorted(set.union(*TRANSITIONS.values()))})
    reason: str | None = Field(default=None, max_length=2000)


def record(db, row, target, at, author, reason=None):
    db.execute("""UPDATE feedback_case SET status=?, version=version+1,
            first_reaction_at=CASE WHEN ?='in_progress' THEN COALESCE(first_reaction_at,?) ELSE first_reaction_at END,
            escalated_at=CASE WHEN ?='escalated' THEN ? ELSE escalated_at END,
            closed_at=CASE WHEN ?='closed' THEN ? ELSE closed_at END WHERE case_id=?""",
            (target, target, at, target, at, target, at, row['case_id']))
    db.execute("""INSERT INTO case_history(case_id,version,at,from_status,to_status,author_id,reason)
            VALUES(?,?,?,?,?,?,?)""",
            (row['case_id'],row['version']+1,at,row['status'],target,author,reason))


def overdue(row, now):
    return (row['status']=='new' and row['due_at'] and not row['first_reaction_at']
            and not row['escalated_at'] and datetime.fromisoformat(row['due_at']) < now)


def monitor(store, notifications, clock=None):
    """Run on startup and each deadline tick, independently of RabbitMQ."""
    try:
        recover_assignments(store, notifications, clock=clock)
    finally:
        # A failed assignment must not suspend monitoring of other cases.
        escalate(store, clock, notifications)


def notify_head(row, notifications):
    if not safe_id(row["case_id"]):
        logging.error("Invalid escalation identifier")
        return
    port = notifications if notifications is not None else RecordingNotifyPort()
    ObservedNotifyPort(port, "escalation").send(Notification(
        UUID(row["case_id"]), "head_of_direction:" + row["direction"], Channel.EMAIL,
        "Просрочено обращение", "Истёк срок первой реакции",
    ))


def escalate(store, clock=None, notifications=None):
    expired_cases = []
    with store.transaction(write=True) as db:
        now = clock or datetime.now(timezone.utc)
        rows = db.execute("SELECT * FROM feedback_case WHERE status='new' AND due_at IS NOT NULL").fetchall()
        for row in rows:
            try:
                expired = overdue(row, now)
            except (TypeError, ValueError, OverflowError):
                # Skip damaged legacy timestamps, never the writes for valid cases.
                logging.error("Invalid deadline case_id=%s", safe_id(row["case_id"]))
                continue
            if expired:
                record(db,row,'escalated',now.isoformat(),'Система','Истёк срок первой реакции')
                expired_cases.append(row)
    for row in expired_cases:
        notify_head(row, notifications)


def change_status(store, case_id, cmd, *, notifications=None):
    with store.transaction(write=True) as db:
        row = db.execute("SELECT * FROM feedback_case WHERE case_id=?", (case_id,)).fetchone()
        if not row:
            raise HTTPException(404,'Обращение не найдено')
        if cmd.role!='product_owner' or row['owner_id']!=cmd.owner or row['direction']!=cmd.direction:
            raise HTTPException(403,'Статус меняет назначенный владелец')
        if cmd.expected_version!=row['version']:
            raise HTTPException(409,'Карточка обновлена')
        if cmd.to_status not in TRANSITIONS.get(row['status'],set()):
            raise HTTPException(422,'Недопустимый переход')
        if cmd.to_status=='rejected' and not cmd.reason:
            raise HTTPException(422,'Укажите причину отклонения')
        now = datetime.now(timezone.utc)
        # A late first response between scheduler ticks must also register the breach.
        late = overdue(row, now)
        if late:
            record(db,row,'escalated',now.isoformat(),'Система','Истёк срок первой реакции')
            row = db.execute("SELECT * FROM feedback_case WHERE case_id=?", (case_id,)).fetchone()
        record(db,row,cmd.to_status,now.isoformat(),cmd.owner,cmd.reason)
    if late:
        notify_head(row, notifications)
    return store.get_case(case_id)
