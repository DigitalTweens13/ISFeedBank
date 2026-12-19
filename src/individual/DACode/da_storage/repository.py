from __future__ import annotations

import json
import os
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Any, Callable, Iterable, Mapping
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from .cache import DashboardCache
from .database import Database

SENTIMENTS = {"positive", "neutral", "negative"}
CASE_STATUSES = {"new", "in_progress", "on_review", "rejected", "closed", "escalated"}
SOURCE_VALUES = {"banki_ru", "sravni_ru", "app_store", "google_play", "file_import", "api_batch"}
SENTIMENT_PRIORITY = {"neutral": 0, "positive": 1, "negative": 2}


class DAError(Exception):
    """Base class for expected persistence errors."""


class NotFound(DAError):
    pass


class Conflict(DAError):
    pass


class InvalidData(DAError, ValueError):
    pass


@dataclass(frozen=True, slots=True)
class OwnerCandidate:
    """Structural match for BGCode.case_processing.models.OwnerCandidate."""

    owner_id: str
    open_cases: int


class DARepository:
    """Persistence port for the Sprint 2 data model and Sprint 3 module contracts.

    The ML fragment output is validated and reduced to the agreed current
    review/topic pair. Text spans and complaint labels remain ML evidence and
    are not added to the ten-entity Sprint 2 business model.
    """

    def __init__(self, database: Database, cache: DashboardCache | None = None) -> None:
        self.database = database
        self.cache = cache

    @staticmethod
    def _uuid(value: str | UUID) -> UUID:
        try:
            return value if isinstance(value, UUID) else UUID(str(value))
        except (ValueError, TypeError, AttributeError) as exc:
            raise InvalidData(f"expected UUID, got {value!r}") from exc

    @staticmethod
    def _datetime(value: datetime | str) -> datetime:
        if isinstance(value, str):
            try:
                value = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError as exc:
                raise InvalidData("datetime must be ISO 8601") from exc
        if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
            raise InvalidData("datetime must include a timezone")
        return value.astimezone(timezone.utc)

    def create_batch(
        self, batch_id: str | UUID | None = None, *, received_at: datetime | str | None = None,
        state: str = "received",
    ) -> UUID:
        batch_uuid = self._uuid(batch_id or uuid4())
        if state not in {"received", "queued", "labeling", "done", "failed"}:
            raise InvalidData("unsupported batch state")
        moment = self._datetime(received_at) if received_at is not None else datetime.now(timezone.utc)
        with self.database.transaction() as db:
            db.execute(
                "INSERT INTO review_batch(batch_id,state,received_at) VALUES (%s,%s,%s) "
                "ON CONFLICT(batch_id) DO NOTHING", (batch_uuid, state, moment),
            )
            row = db.execute("SELECT state,received_at FROM review_batch WHERE batch_id=%s", (batch_uuid,)).fetchone()
            if row is None or row["state"] != state or row["received_at"] != moment:
                raise Conflict("batch_id already has different data")
        return batch_uuid

    def set_batch_status(
        self, batch_id: str | UUID, state: str, *, progress: int | None = None,
        rejected_count: int | None = None, warnings: Iterable[str] | None = None,
        markup_queued: bool | None = None,
    ) -> None:
        if state not in {"received", "queued", "labeling", "done", "failed"}:
            raise InvalidData("unsupported batch state")
        if progress is not None and not 0 <= progress <= 100:
            raise InvalidData("progress must be between 0 and 100")
        with self.database.transaction() as db:
            row = db.execute("SELECT batch_id FROM review_batch WHERE batch_id=%s FOR UPDATE", (self._uuid(batch_id),)).fetchone()
            if row is None:
                raise NotFound(f"unknown batch {batch_id}")
            db.execute(
                "UPDATE review_batch SET state=%s, progress=COALESCE(%s,progress), "
                "rejected_count=COALESCE(%s,rejected_count), warnings=COALESCE(%s,warnings), "
                "markup_queued=COALESCE(%s,markup_queued) WHERE batch_id=%s",
                (state, progress, rejected_count, list(warnings) if warnings is not None else None,
                 markup_queued, self._uuid(batch_id)),
            )

    def save_review(
        self, *, review_id: str | UUID, source: str, text: str, rating: int,
        published_at: datetime | str, external_id: str | None = None,
        batch_id: str | UUID | None = None,
    ) -> UUID:
        """Persist already-anonymized text; an identical source item is idempotent."""
        review_uuid = self._uuid(review_id)
        if source not in SOURCE_VALUES:
            raise InvalidData(f"unsupported source {source!r}")
        if not isinstance(text, str) or not 1 <= len(text) <= 20_000:
            raise InvalidData("text must contain 1 to 20000 characters")
        if isinstance(rating, bool) or not isinstance(rating, int) or not 1 <= rating <= 5:
            raise InvalidData("rating must be an integer from 1 to 5")
        if external_id is not None and not external_id:
            raise InvalidData("external_id cannot be an empty string")
        published = self._datetime(published_at)
        batch_uuid = self._uuid(batch_id) if batch_id is not None else None
        with self.database.transaction() as db:
            # Match either internal UUID or the source's stable ID before inserting.
            existing = db.execute(
                "SELECT review_id,source,external_id,text,rating,published_at,first_batch_id FROM review "
                "WHERE review_id=%s OR (%s::text IS NOT NULL AND source=%s AND external_id=%s) "
                "ORDER BY (review_id=%s) DESC LIMIT 1 FOR UPDATE",
                (review_uuid, external_id, source, external_id, review_uuid),
            ).fetchone()
            if existing:
                same = (
                    existing["source"] == source and existing["external_id"] == external_id
                    and existing["text"] == text and existing["rating"] == rating
                    and existing["published_at"] == published
                )
                if not same:
                    raise Conflict("review_id or source/external_id already has different data")
                return existing["review_id"]
            db.execute(
                "INSERT INTO review(review_id,source,external_id,text,rating,published_at,received_at,first_batch_id) "
                "VALUES (%s,%s,%s,%s,%s,%s,now(),%s)",
                (review_uuid, source, external_id, text, rating, published, batch_uuid),
            )
            if batch_uuid is not None:
                db.execute("UPDATE review_batch SET accepted_count=accepted_count+1 WHERE batch_id=%s", (batch_uuid,))
        if self.cache:
            self.cache.invalidate()
        return review_uuid

    def save_ml_results(self, review_id: str | UUID, fragments: Iterable[Mapping[str, Any]]) -> list[dict[str, str]]:
        """Validate ML spans, aggregate per topic, persist the current labels and create routed cases."""
        review_uuid = self._uuid(review_id)
        values = [dict(item) for item in fragments]
        by_fragment: set[str] = set()
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        with self.database.transaction() as db:
            review = db.execute("SELECT text FROM review WHERE review_id=%s FOR UPDATE", (review_uuid,)).fetchone()
            if review is None:
                raise NotFound(f"unknown review {review_uuid}")
            ordered = sorted(values, key=lambda item: (int(item["start"]), str(item["fragment_id"])))
            last_end = 0
            for item in ordered:
                fragment_id = str(item["fragment_id"])
                start, end = item.get("start"), item.get("end")
                sentiment = item.get("sentiment")
                topic_id = item.get("topic_id")
                complaint_id = item.get("complaint_id")
                if fragment_id in by_fragment:
                    raise InvalidData(f"duplicate fragment_id {fragment_id!r}")
                by_fragment.add(fragment_id)
                if str(item.get("review_id")) != str(review_uuid):
                    raise InvalidData("fragment review_id does not match the saved review")
                if (isinstance(start, bool) or isinstance(end, bool) or not isinstance(start, int)
                        or not isinstance(end, int) or not 0 <= start < end <= len(review["text"])):
                    raise InvalidData("fragment offsets must be valid [start, end) positions")
                if start < last_end or review["text"][start:end] != item.get("text"):
                    raise InvalidData("fragment overlaps or does not match the source text")
                last_end = end
                if sentiment not in SENTIMENTS:
                    raise InvalidData(f"unsupported sentiment {sentiment!r}")
                if complaint_id is not None and sentiment != "negative":
                    raise InvalidData("complaint_id is allowed only for negative fragments")
                if topic_id is not None:
                    groups[str(topic_id)].append(item)

            summary = {
                topic_id: max((row["sentiment"] for row in rows), key=SENTIMENT_PRIORITY.__getitem__)
                for topic_id, rows in groups.items()
            }
            if summary:
                topic_rows = db.execute(
                    "SELECT topic_id FROM topic WHERE topic_id = ANY(%s)", (list(summary),)
                ).fetchall()
                known = {row["topic_id"] for row in topic_rows}
                missing = set(summary) - known
                if missing:
                    raise InvalidData(f"unknown topic IDs; load the ML catalog first: {sorted(missing)}")

            current_rows = db.execute(
                "SELECT topic_id,sentiment FROM review_topic WHERE review_id=%s ORDER BY topic_id",
                (review_uuid,),
            ).fetchall()
            current = {row["topic_id"]: row["sentiment"] for row in current_rows}
            if current and current != summary:
                raise Conflict("review already has a different ML result")
            for topic_id, sentiment in summary.items():
                db.execute(
                    "INSERT INTO review_topic(review_id,topic_id,sentiment) VALUES (%s,%s,%s) "
                    "ON CONFLICT(review_id,topic_id) DO NOTHING", (review_uuid, topic_id, sentiment),
                )
            events = self._create_routed_negative_cases(db, review_uuid, summary)
        if self.cache:
            self.cache.invalidate()
        return events

    @staticmethod
    def _create_routed_negative_cases(db: Any, review_id: UUID, summary: Mapping[str, str]) -> list[dict[str, str]]:
        events: list[dict[str, str]] = []
        for topic_id, sentiment in summary.items():
            if sentiment != "negative":
                continue
            route = db.execute(
                """SELECT t.direction_id,pd.name AS direction_name,pd.owner_id
                   FROM topic t LEFT JOIN product_direction pd USING(direction_id)
                   WHERE t.topic_id=%s""", (topic_id,),
            ).fetchone()
            # An unconfigured topic is allowed in the catalog. F30 prevents
            # activation of such a route; it cannot produce an unrouteable case.
            if route is None or route["direction_id"] is None or route["owner_id"] is None:
                continue
            case_id = uuid4()
            created_at = datetime.now(timezone.utc)
            inserted = db.execute(
                """INSERT INTO feedback_case(case_id,review_id,topic_id,direction_id,status,created_at)
                   VALUES (%s,%s,%s,%s,'new',%s)
                   ON CONFLICT(review_id,topic_id) DO NOTHING RETURNING case_id""",
                (case_id, review_id, topic_id, route["direction_id"], created_at),
            ).fetchone()
            if inserted is None:
                continue
            event = {
                "event_type": "case_created", "case_id": str(case_id), "review_id": str(review_id),
                "occurred_at": created_at.isoformat().replace("+00:00", "Z"),
                "direction": route["direction_name"],
            }
            db.execute(
                "INSERT INTO da_event_outbox(event_type,aggregate_id,payload) VALUES ('case_created',%s,%s)",
                (case_id, Jsonb(event)),
            )
            events.append(event)
        return events

    def configure_topic_route(
        self, topic_id: str, direction_id: str, *, reaction_hours: int | float | Decimal | None = None,
    ) -> None:
        """Configure a route only when its direction has a known owner (F30)."""
        if reaction_hours is not None and (not Decimal(str(reaction_hours)).is_finite() or Decimal(str(reaction_hours)) <= 0):
            raise InvalidData("reaction_hours must be a finite positive number")
        with self.database.transaction() as db:
            topic = db.execute("SELECT 1 FROM topic WHERE topic_id=%s FOR UPDATE", (str(topic_id),)).fetchone()
            direction = db.execute(
                "SELECT owner_id FROM product_direction WHERE direction_id=%s FOR UPDATE", (direction_id,)
            ).fetchone()
            if topic is None or direction is None:
                raise NotFound("topic or product direction does not exist")
            if direction["owner_id"] is None:
                raise InvalidData("F30: a routed product direction must have an owner")
            db.execute("UPDATE topic SET direction_id=%s WHERE topic_id=%s", (direction_id, str(topic_id)))
            if reaction_hours is None:
                db.execute("DELETE FROM topic_sla WHERE topic_id=%s", (str(topic_id),))
            else:
                db.execute(
                    "INSERT INTO topic_sla(topic_id,reaction_hours) VALUES (%s,%s) "
                    "ON CONFLICT(topic_id) DO UPDATE SET reaction_hours=EXCLUDED.reaction_hours",
                    (str(topic_id), Decimal(str(reaction_hours))),
                )

    def sla_hours(self, topic_id: str) -> Decimal:
        with self.database.transaction() as db:
            row = db.execute("SELECT reaction_hours FROM topic_sla WHERE topic_id=%s", (str(topic_id),)).fetchone()
        return row["reaction_hours"] if row else Decimal("24")

    def upsert_owner(self, owner_id: str, display_name: str) -> None:
        if not owner_id or not display_name.strip():
            raise InvalidData("owner_id and display_name are required")
        with self.database.transaction() as db:
            db.execute(
                "INSERT INTO product_owner(owner_id,display_name) VALUES (%s,%s) "
                "ON CONFLICT(owner_id) DO UPDATE SET display_name=EXCLUDED.display_name",
                (owner_id, display_name.strip()),
            )

    def upsert_direction(self, direction_id: str, name: str, owner_id: str | None = None) -> None:
        if not direction_id or not name.strip():
            raise InvalidData("direction_id and name are required")
        with self.database.transaction() as db:
            if owner_id is not None and db.execute("SELECT 1 FROM product_owner WHERE owner_id=%s", (owner_id,)).fetchone() is None:
                raise NotFound(f"unknown owner {owner_id}")
            db.execute(
                "INSERT INTO product_direction(direction_id,name,owner_id) VALUES (%s,%s,%s) "
                "ON CONFLICT(direction_id) DO UPDATE SET name=EXCLUDED.name,owner_id=EXCLUDED.owner_id",
                (direction_id, name.strip(), owner_id),
            )

    def upsert_topic(self, topic_id: str | int, name: str, description: str = "") -> None:
        if not str(topic_id) or not name.strip():
            raise InvalidData("topic_id and name are required")
        with self.database.transaction() as db:
            db.execute(
                "INSERT INTO topic(topic_id,name,description) VALUES (%s,%s,%s) "
                "ON CONFLICT(topic_id) DO UPDATE SET name=EXCLUDED.name,description=EXCLUDED.description",
                (str(topic_id), name.strip(), description),
            )

    def load_topic_catalog(self, catalog_path: str) -> int:
        data = json.loads(open(catalog_path, encoding="utf-8").read())
        topics = data.get("topics")
        if not isinstance(topics, list):
            raise InvalidData("ML catalog must contain a topics array")
        for row in topics:
            self.upsert_topic(row["id"], row["name"], row.get("description", ""))
        return len(topics)

    def register_push_device(
        self, employee_id: str, token: str, platform: str, provider: str | None = None,
    ) -> UUID:
        if not employee_id or not token or platform not in {"ios", "android"}:
            raise InvalidData("employee_id, token and ios/android platform are required")
        if provider is not None and provider not in {"apns", "rustore", "fcm", "hms"}:
            raise InvalidData("unsupported push provider")
        registration_id = uuid4()
        with self.database.transaction() as db:
            row = db.execute(
                """INSERT INTO push_device_registration(registration_id,employee_id,token,platform,provider)
                   VALUES (%s,%s,%s,%s,%s) ON CONFLICT(employee_id,token)
                   DO UPDATE SET platform=EXCLUDED.platform,provider=EXCLUDED.provider
                   RETURNING registration_id""",
                (registration_id, employee_id, token, platform, provider),
            ).fetchone()
        return row["registration_id"]

    def owner_candidates(self, direction: str | None) -> list[OwnerCandidate]:
        return PostgresCaseRepository(self.database).owner_candidates(direction)

    def assign(self, case_id: str, owner_id: str, due_at: datetime) -> bool:
        return PostgresCaseRepository(self.database).assign(case_id, owner_id, due_at)

    def change_case_status(
        self, case_id: str | UUID, *, to_status: str, expected_version: int,
        author_id: str, reason: str | None = None, at: datetime | None = None,
    ) -> int:
        if to_status not in CASE_STATUSES or not author_id:
            raise InvalidData("unsupported status or missing author_id")
        moment = self._datetime(at or datetime.now(timezone.utc))
        case_uuid = self._uuid(case_id)
        with self.database.transaction() as db:
            row = db.execute("SELECT * FROM feedback_case WHERE case_id=%s FOR UPDATE", (case_uuid,)).fetchone()
            if row is None:
                raise NotFound(f"unknown case {case_uuid}")
            if row["version"] != expected_version:
                raise Conflict("case version has changed")
            if row["status"] == to_status:
                raise InvalidData("status is already set")
            if to_status == "in_progress" and row["owner_id"] is None:
                raise InvalidData("an unassigned case cannot be taken into work")
            if to_status == "escalated":
                if row["due_at"] is None or moment < row["due_at"]:
                    raise InvalidData("case cannot be escalated before its deadline")
                if row["first_reaction_at"] is not None:
                    raise InvalidData("a case with a first reaction cannot be escalated")
            first_reaction = row["first_reaction_at"]
            if to_status == "in_progress" and first_reaction is None:
                first_reaction = moment
            closed_at = moment if to_status == "closed" else None
            escalated_at = row["escalated_at"] or moment if to_status == "escalated" else row["escalated_at"]
            db.execute(
                """UPDATE feedback_case SET status=%s,version=version+1,first_reaction_at=%s,
                   closed_at=%s,escalated_at=%s WHERE case_id=%s""",
                (to_status, first_reaction, closed_at, escalated_at, case_uuid),
            )
            db.execute(
                """INSERT INTO case_status_history(case_id,at,from_status,to_status,author_id,reason)
                   VALUES (%s,%s,%s,%s,%s,%s)""",
                (case_uuid, moment, row["status"], to_status, author_id, reason),
            )
            event_type = {"escalated": "case_escalated", "closed": "case_closed"}.get(to_status)
            if event_type:
                db.execute(
                    "INSERT INTO da_event_outbox(event_type,aggregate_id,payload) VALUES (%s,%s,%s)",
                    (event_type, case_uuid, Jsonb({
                        "event_type": event_type, "case_id": str(case_uuid),
                        "review_id": str(row["review_id"]),
                        "occurred_at": moment.isoformat().replace("+00:00", "Z"),
                    })),
                )
            version = row["version"] + 1
        if self.cache:
            self.cache.invalidate()
        return version

    def dispatch_case_events(self, publish: Callable[[dict[str, Any]], Any], limit: int = 100) -> int:
        if not 1 <= limit <= 1000:
            raise InvalidData("limit must be between 1 and 1000")
        with self.database.transaction() as db:
            rows = db.execute(
                "SELECT event_id,payload FROM da_event_outbox WHERE published_at IS NULL "
                "ORDER BY event_id LIMIT %s", (limit,),
            ).fetchall()
        count = 0
        for row in rows:
            payload = dict(row["payload"])
            publish(payload)
            with self.database.transaction() as db:
                db.execute(
                    "UPDATE da_event_outbox SET published_at=now() WHERE event_id=%s AND published_at IS NULL",
                    (row["event_id"],),
                )
            count += 1
        return count

    def dashboard(self, date_from: date, date_to: date) -> dict[str, Any]:
        if date_to < date_from:
            raise InvalidData("date_to must be on or after date_from")
        cache_key = f"dashboard:{date_from.isoformat()}:{date_to.isoformat()}"
        if self.cache:
            cached = self.cache.get(cache_key)
            if cached is not None:
                return {**cached, "cached": True}
        with self.database.transaction() as db:
            pairs = db.execute(
                """SELECT rt.topic_id,t.name AS topic_name,rt.sentiment,r.published_at::date AS day
                   FROM review_topic rt JOIN review r USING(review_id) JOIN topic t USING(topic_id)
                   WHERE r.published_at::date BETWEEN %s AND %s
                   ORDER BY rt.topic_id,day""", (date_from, date_to),
            ).fetchall()
        totals = {sentiment: 0 for sentiment in SENTIMENTS}
        by_topic: dict[str, dict[str, Any]] = {}
        for row in pairs:
            totals[row["sentiment"]] += 1
            topic = by_topic.setdefault(row["topic_id"], {
                "topic_id": row["topic_id"], "topic_name": row["topic_name"], "total": 0, "dynamics": {},
            })
            topic["total"] += 1
            day = row["day"].isoformat()
            topic["dynamics"][day] = topic["dynamics"].get(day, 0) + 1
        denominator = sum(totals.values())
        response: dict[str, Any] = {
            "period": {"from": date_from.isoformat(), "to": date_to.isoformat()},
            "cached": False,
            "sentiment": {
                key: (totals[key] / denominator if denominator else 0.0)
                for key in ("positive", "neutral", "negative")
            },
            "topics": [
                {**item, "dynamics": [{"date": day, "value": value} for day, value in sorted(item["dynamics"].items())]}
                for _, item in sorted(by_topic.items())
            ],
        }
        if self.cache:
            self.cache.set(cache_key, {key: value for key, value in response.items() if key != "cached"})
        return response

    def report_closed_cases(self, date_from: date, date_to: date) -> dict[str, Any]:
        if date_to < date_from:
            raise InvalidData("date_to must be on or after date_from")
        with self.database.transaction() as db:
            row = db.execute(
                """SELECT count(*)::integer AS closed_cases,
                   avg(extract(epoch FROM (first_reaction_at-created_at))/3600.0) AS avg_reaction_hours
                   FROM feedback_case WHERE status='closed' AND closed_at::date BETWEEN %s AND %s""",
                (date_from, date_to),
            ).fetchone()
            by_direction = db.execute(
                """SELECT pd.name AS direction,count(*)::integer AS closed
                   FROM feedback_case fc JOIN product_direction pd USING(direction_id)
                   WHERE fc.status='closed' AND fc.closed_at::date BETWEEN %s AND %s
                   GROUP BY pd.name ORDER BY pd.name""", (date_from, date_to),
            ).fetchall()
        return {
            "period": {"from": date_from.isoformat(), "to": date_to.isoformat()},
            "closed_cases": row["closed_cases"],
            "avg_reaction_hours": float(row["avg_reaction_hours"] or 0.0),
            "by_direction": [{"direction": item["direction"], "closed": item["closed"]} for item in by_direction],
        }


class PostgresCaseRepository:
    """Adapter implementing the existing BGCode CaseRepository port."""

    def __init__(self, database: Database) -> None:
        self.database = database

    def owner_candidates(self, direction: str | None) -> list[OwnerCandidate]:
        if direction is None:
            return []
        with self.database.transaction() as db:
            rows = db.execute(
                """SELECT po.owner_id,count(fc.case_id) FILTER
                   (WHERE fc.status NOT IN ('closed','rejected'))::integer AS open_cases
                   FROM product_direction pd JOIN product_owner po USING(owner_id)
                   LEFT JOIN feedback_case fc ON fc.owner_id=po.owner_id
                   WHERE pd.name=%s OR pd.direction_id=%s
                   GROUP BY po.owner_id ORDER BY po.owner_id""", (direction, direction),
            ).fetchall()
        return [OwnerCandidate(str(row["owner_id"]), row["open_cases"]) for row in rows]

    def assign(self, case_id: str, owner_id: str, due_at: datetime) -> bool:
        moment = DARepository._datetime(due_at)
        case_uuid = DARepository._uuid(case_id)
        with self.database.transaction() as db:
            row = db.execute(
                """UPDATE feedback_case fc SET owner_id=%s,due_at=%s,assigned_at=now(),version=version+1
                   WHERE fc.case_id=%s AND fc.owner_id IS NULL AND fc.due_at IS NULL AND fc.assigned_at IS NULL
                   AND EXISTS (SELECT 1 FROM product_direction pd WHERE pd.direction_id=fc.direction_id AND pd.owner_id=%s)
                   RETURNING fc.case_id""", (owner_id, moment, case_uuid, owner_id),
            ).fetchone()
        return row is not None

