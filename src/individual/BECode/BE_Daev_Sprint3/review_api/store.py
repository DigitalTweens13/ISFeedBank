import os
import sqlite3
import json
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from . import routing
from .batch_progress import update_for_review
from .privacy import mask_contacts
from .contracts import RouteEdit, CaseDetail, CaseSummary, RoutingDecision, UnroutedNegative

from .contracts import Analytics, Assignment, CaseDraft, Change, Fragment, Job, Period, Review, ReviewResult, TopicPair


class MissingJob(Exception):
    pass


class Conflict(Exception):
    pass


class InvalidAssignment(ValueError):
    """The registered snapshot cannot be used for assignment."""


def _sqlite_utc(value):
    """Sort legacy offsets as instants, retaining the full microsecond precision."""
    try:
        instant = datetime.fromisoformat(value)
        if instant.utcoffset() is not None:
            return instant.astimezone(timezone.utc).isoformat(timespec="microseconds")
    except (ValueError, TypeError, OverflowError):
        pass
    # Surface corrupt timestamps to the bounded per-case error handler.
    return ""


class Store:
    assignment_errors = (sqlite3.IntegrityError, Conflict)
    temporary_errors = (sqlite3.OperationalError, ConnectionError, TimeoutError)

    def __init__(self, path: str | Path):
        self.path = path
        with closing(self.connect()) as db:
            db.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS case_event_failure (
                    fingerprint text PRIMARY KEY,
                    case_id text,
                    queue_name text NOT NULL,
                    reason text NOT NULL,
                    attempts integer NOT NULL CHECK (attempts > 0),
                    failed_at text NOT NULL,
                    retry_at text,
                    result text NOT NULL CHECK (result IN ('waiting','quarantine','resolved'))
                );
                CREATE INDEX IF NOT EXISTS case_event_retry ON case_event_failure(retry_at) WHERE retry_at IS NOT NULL;
                CREATE TABLE IF NOT EXISTS reviews (
                    review_id TEXT PRIMARY KEY,
                    published_date TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued',
                    error TEXT,
                    annotated INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS review_batch (
                    batch_id TEXT PRIMARY KEY, state TEXT NOT NULL, received_at TEXT NOT NULL,
                    accepted_count INTEGER NOT NULL, rejected_count INTEGER NOT NULL DEFAULT 0,
                    progress INTEGER NOT NULL, markup_queued INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS review_batch_item (
                    batch_id TEXT NOT NULL REFERENCES review_batch(batch_id),
                    position INTEGER NOT NULL CHECK(position BETWEEN 1 AND 1000),
                    review_id TEXT NOT NULL REFERENCES reviews(review_id),
                    PRIMARY KEY(batch_id, position), UNIQUE(batch_id, review_id)
                );
                CREATE INDEX IF NOT EXISTS panel_batch_by_review ON review_batch_item(review_id);
                CREATE TABLE IF NOT EXISTS labeling_outbox (review_id TEXT PRIMARY KEY REFERENCES reviews(review_id), payload TEXT NOT NULL, sent INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS case_outbox (
                    case_id TEXT PRIMARY KEY,
                    review_id TEXT NOT NULL REFERENCES labeling_outbox(review_id),
                    topic_id TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    sent INTEGER NOT NULL DEFAULT 0,
                    UNIQUE (review_id, topic_id)
                );
                CREATE INDEX IF NOT EXISTS reviews_by_date ON reviews(published_date);
                CREATE TABLE IF NOT EXISTS fragments (
                    fragment_id TEXT PRIMARY KEY,
                    review_id TEXT NOT NULL REFERENCES reviews(review_id),
                    sentiment TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS fragments_by_review ON fragments(review_id);
                CREATE TABLE IF NOT EXISTS fragment_topic (
                    fragment_id TEXT NOT NULL REFERENCES fragments(fragment_id),
                    topic_id TEXT,
                    complaint_id TEXT,
                    PRIMARY KEY (fragment_id, topic_id)
                );
                CREATE UNIQUE INDEX IF NOT EXISTS one_unassigned_topic
                    ON fragment_topic(fragment_id) WHERE topic_id IS NULL;
                CREATE TABLE IF NOT EXISTS review_topic (
                    review_id TEXT NOT NULL REFERENCES reviews(review_id),
                    topic_id TEXT NOT NULL,
                    sentiment TEXT NOT NULL CHECK (sentiment IN ('negative', 'positive', 'neutral')),
                    PRIMARY KEY (review_id, topic_id)
                );
                CREATE TABLE IF NOT EXISTS product_owner (
                    owner_id TEXT PRIMARY KEY CHECK(length(trim(owner_id)) > 0)
                );
                CREATE TABLE IF NOT EXISTS product_direction (
                    direction TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES product_owner(owner_id)
                );
                CREATE TABLE IF NOT EXISTS topic (
                    topic_id TEXT PRIMARY KEY, name TEXT NOT NULL,
                    direction TEXT REFERENCES product_direction(direction),
                    auto_create_case INTEGER NOT NULL CHECK(auto_create_case IN (0,1)),
                    reaction_hours INTEGER NOT NULL CHECK(reaction_hours>0),
                    CHECK(auto_create_case=0 OR direction IS NOT NULL)
                );
                CREATE TABLE IF NOT EXISTS feedback_case (
                    case_id TEXT PRIMARY KEY, review_id TEXT NOT NULL, topic_id TEXT NOT NULL,
                    direction TEXT NOT NULL REFERENCES product_direction(direction),
                    status TEXT NOT NULL DEFAULT 'new', created_at TEXT NOT NULL,
                    target_owner_id TEXT NOT NULL REFERENCES product_owner(owner_id),
                    reaction_hours INTEGER NOT NULL CHECK(reaction_hours>0),
                    owner_id TEXT REFERENCES product_owner(owner_id), due_at TEXT,
                    first_reaction_at TEXT, escalated_at TEXT, closed_at TEXT,
                    version INTEGER NOT NULL DEFAULT 1,
                    CHECK ((owner_id IS NULL) = (due_at IS NULL)),
                    FOREIGN KEY(review_id, topic_id) REFERENCES review_topic(review_id, topic_id),
                    UNIQUE(review_id, topic_id)
                );
                CREATE TABLE IF NOT EXISTS case_history (
                    case_id TEXT NOT NULL REFERENCES feedback_case(case_id),
                    version INTEGER NOT NULL, at TEXT NOT NULL, from_status TEXT,
                    to_status TEXT NOT NULL, author_id TEXT NOT NULL, reason TEXT,
                    PRIMARY KEY (case_id,version)
                );
                CREATE TRIGGER IF NOT EXISTS record_new_case AFTER INSERT ON feedback_case
                BEGIN
                    INSERT INTO case_history VALUES(NEW.case_id, NEW.version, NEW.created_at, NULL,
                        NEW.status, 'Система', 'Обращение зарегистрировано');
                END;
            """)
            # Older SQLite files also need the bounds enforced on subsequent writes.
            for action in ("INSERT", "UPDATE"):
                db.execute(f"""
                    CREATE TRIGGER IF NOT EXISTS validate_batch_{action} BEFORE {action} ON review_batch
                    WHEN NEW.state NOT IN ('received','queued','labeling','done','failed')
                         OR NEW.progress NOT BETWEEN 0 AND 100
                    BEGIN
                        SELECT RAISE(ABORT, 'Invalid batch status or progress');
                    END
                """)
            if db.execute("PRAGMA user_version").fetchone()[0] == 0:
                # Legacy databases stored one assignment directly on each fragment.
                # Keep the old columns intact, but never read them after this migration.
                if "topic_id" in {row["name"] for row in db.execute("PRAGMA table_info(fragments)")}:
                    db.execute("""
                        INSERT INTO fragment_topic(fragment_id, topic_id, complaint_id)
                        SELECT f.fragment_id, f.topic_id, f.complaint_id
                        FROM fragments f JOIN reviews r USING (review_id)
                        WHERE r.status = 'completed'
                    """)
                    for (job_id,) in db.execute("SELECT review_id FROM reviews WHERE status = 'completed'"):
                        self.save_review_topics(db, job_id)
                db.execute("PRAGMA user_version = 1")
            if db.execute("PRAGMA user_version").fetchone()[0] == 1:
                routing.initialize(db)
                db.execute("PRAGMA user_version = 2")
            if db.execute("PRAGMA user_version").fetchone()[0] == 2:
                db.execute("""CREATE INDEX IF NOT EXISTS unassigned ON feedback_case(created_at, case_id)
                              WHERE status='new' AND owner_id IS NULL AND due_at IS NULL""")
                db.execute("""CREATE TABLE assignment_failure (
                    case_id TEXT PRIMARY KEY REFERENCES feedback_case(case_id),
                    attempts INTEGER NOT NULL CHECK (attempts > 0),
                    reason TEXT NOT NULL, failed_at TEXT NOT NULL, retry_at TEXT
                )""")
                db.execute("PRAGMA user_version = 3")
            db.commit()

    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    @contextmanager
    def transaction(self, *, write=False):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    @staticmethod
    def insert(db, review: Review, source='api_batch') -> bool:
        published = review.published_at
        day = published if type(published) is date else published.date()
        cursor = db.execute(
            """INSERT INTO reviews (review_id, published_date, payload) VALUES (?, ?, ?)
               ON CONFLICT(review_id) DO NOTHING""",
            (review.review_id, day.isoformat(), review.model_dump_json()),
        )
        return cursor.rowcount == 1

    @staticmethod
    def row(db, job_id):
        row = db.execute("SELECT * FROM reviews WHERE review_id = ?", (job_id,)).fetchone()
        if row is None:
            raise MissingJob(job_id)
        return row

    @staticmethod
    def job(row):
        return Job(job_id=row["review_id"], review_id=row["review_id"],
                   status=row["status"], error=row["error"])

    def submit(self, review: Review) -> Job:
        with self.transaction(write=True) as db:
            self.insert(db, review)
            return self.job(self.row(db, review.review_id))

    def get_job(self, job_id: str) -> Job:
        with self.transaction() as db:
            return self.job(self.row(db, job_id))

    def list_jobs(self, status, limit, after):
        with self.transaction() as db:
            rows = db.execute(
                """SELECT * FROM reviews WHERE review_id > ? AND (? IS NULL OR status = ?)
                   ORDER BY review_id LIMIT ?""",
                (after, status, status, limit),
            )
            return [self.job(row) for row in rows]

    def get_review(self, job_id: str) -> Review:
        with self.transaction() as db:
            return Review.model_validate_json(self.row(db, job_id)["payload"])

    @staticmethod
    def fragment_rows(db, job_id):
        return db.execute(
            "SELECT * FROM fragments WHERE review_id = ? ORDER BY fragment_id", (job_id,)
        ).fetchall()

    @staticmethod
    def fragments(rows):
        return [Fragment.model_validate_json(row["payload"]) for row in rows]

    @staticmethod
    def assignments(db, job_id):
        return [Assignment(**row) for row in db.execute("""
            SELECT a.fragment_id, a.topic_id, a.complaint_id
            FROM fragments f JOIN fragment_topic a USING (fragment_id)
            WHERE f.review_id = ? ORDER BY a.fragment_id, a.topic_id
        """, (job_id,))]

    @staticmethod
    def save_review_topics(db, job_id):
        db.execute("""
            INSERT INTO review_topic(review_id, topic_id, sentiment)
            SELECT f.review_id, a.topic_id,
                   CASE WHEN MAX(f.sentiment = 'negative') THEN 'negative'
                        WHEN MAX(f.sentiment = 'positive') THEN 'positive'
                        ELSE 'neutral' END
            FROM fragments f JOIN fragment_topic a USING (fragment_id)
            WHERE f.review_id = ? AND a.topic_id IS NOT NULL
            GROUP BY f.review_id, a.topic_id
        """, (job_id,))

    def get_result(self, job_id: str) -> ReviewResult:
        with self.transaction() as db:
            if self.row(db, job_id)["status"] != "completed":
                raise Conflict("Analysis is pending")
            pairs = [TopicPair(**row) for row in db.execute("""
                SELECT topic_id, sentiment FROM review_topic WHERE review_id = ? ORDER BY topic_id
            """, (job_id,))]
            decisions = [RoutingDecision(**row) for row in db.execute("""
                SELECT t.topic_id, c.case_id, c.direction, t.routing_reason AS reason,
                       t.routing_reason IN ('no_route','outside_scope') AS unrouted_negative
                FROM review_topic t LEFT JOIN feedback_case c USING(review_id,topic_id)
                WHERE t.review_id=? AND t.sentiment='negative' ORDER BY t.topic_id
            """, (job_id,))]
            evidence = {}
            for row in db.execute("""
                SELECT a.fragment_id, a.topic_id, a.complaint_id
                FROM fragments f JOIN fragment_topic a USING (fragment_id)
                WHERE f.review_id = ? AND f.sentiment = 'negative' AND a.topic_id IS NOT NULL
                ORDER BY a.fragment_id
            """, (job_id,)):
                evidence.setdefault(row["topic_id"], []).append(row)
        drafts = [
            CaseDraft(topic_id=pair.topic_id,
                      fragment_ids=[row["fragment_id"] for row in evidence[pair.topic_id]],
                      complaint_ids=sorted({row["complaint_id"] for row in evidence[pair.topic_id]
                                            if row["complaint_id"] is not None}))
            for pair in decisions if pair.case_id is not None
        ]
        return ReviewResult(review_id=job_id, pairs=pairs, case_drafts=drafts, routing=decisions)

    def get_fragments(self, job_id):
        with self.transaction() as db:
            if not self.row(db, job_id)["annotated"]:
                raise Conflict("Annotation is pending")
            return self.fragments(self.fragment_rows(db, job_id))

    def annotate(self, job_id, fragments: list[Fragment]) -> Job:
        with self.transaction(write=True) as db:
            row = self.row(db, job_id)
            if row["annotated"]:
                if sorted(fragments, key=lambda item: item.fragment_id) == self.fragments(
                    self.fragment_rows(db, job_id)
                ):
                    return self.job(row)
                raise Conflict("Annotation already recorded")
            if row["status"] != "queued":
                raise Conflict("Job is not queued")
            review = Review.model_validate_json(row["payload"])
            if len({item.fragment_id for item in fragments}) != len(fragments):
                raise ValueError("Duplicate fragment_id")
            for item in fragments:
                if (item.review_id != job_id or not 0 <= item.start < item.end <= len(review.text)
                        or review.text[item.start:item.end] != item.text):
                    raise ValueError("Fragment does not match the review")
            try:
                db.executemany(
                    "INSERT INTO fragments (fragment_id, review_id, sentiment, payload) VALUES (?, ?, ?, ?)",
                    [(item.fragment_id, job_id, item.sentiment, item.model_dump_json()) for item in fragments],
                )
            except sqlite3.IntegrityError as exc:
                raise Conflict("fragment_id belongs to another review") from exc
            db.execute("UPDATE reviews SET annotated = 1, status = 'awaiting_topics' WHERE review_id = ?",
                       (job_id,))
            update_for_review(db, job_id)
            return self.job(self.row(db, job_id))

    def get_assignments(self, job_id):
        with self.transaction() as db:
            if self.row(db, job_id)["status"] != "completed":
                raise Conflict("Topic assignment is pending")
            return self.assignments(db, job_id)

    def assign(self, job_id, assignments: list[Assignment]) -> Job:
        with self.transaction(write=True) as db:
            row = self.row(db, job_id)
            if row["status"] == "completed":
                ordered = sorted(assignments, key=lambda item: (item.fragment_id, item.topic_id or ""))
                if ordered == self.assignments(db, job_id):
                    return self.job(row)
                raise Conflict("Assignment already recorded")
            if row["status"] != "awaiting_topics":
                raise Conflict("Job is not awaiting topics")
            sentiments = {item["fragment_id"]: item["sentiment"] for item in self.fragment_rows(db, job_id)}
            if {item.fragment_id for item in assignments} != sentiments.keys():
                raise ValueError("Provide assignments for all and only the job's fragments")
            topics = {}
            for item in assignments:
                seen = topics.setdefault(item.fragment_id, set())
                if item.topic_id in seen:
                    raise ValueError("Duplicate fragment_id and topic_id")
                if seen and (item.topic_id is None or None in seen):
                    raise ValueError("A null topic_id must be the fragment's only assignment")
                seen.add(item.topic_id)
                if item.complaint_id is not None and sentiments[item.fragment_id] != "negative":
                    raise ValueError("Only negative fragments can have a complaint_id")
            db.executemany(
                "INSERT INTO fragment_topic(fragment_id, topic_id, complaint_id) VALUES (?, ?, ?)",
                [(item.fragment_id, item.topic_id, item.complaint_id) for item in assignments],
            )
            self.save_review_topics(db, job_id)
            routing.register(db, job_id)
            db.execute("UPDATE reviews SET status = 'completed' WHERE review_id = ?", (job_id,))
            self.stage_case_events(db, job_id)
            update_for_review(db, job_id)
            return self.job(self.row(db, job_id))

    @staticmethod
    def stage_case_events(db, job_id):
        # REST jobs are registered too, but the AMQP bridge is opt-in.
        db.execute("""
            INSERT INTO case_outbox (case_id, review_id, topic_id, occurred_at)
            SELECT c.case_id, c.review_id, c.topic_id, c.created_at
            FROM feedback_case c JOIN labeling_outbox USING(review_id) WHERE c.review_id=?
            ON CONFLICT(review_id, topic_id) DO NOTHING
        """, (job_id,))

    def pending_case_events(self, job_id: str) -> list[dict[str, str]]:
        with self.transaction() as db:
            if self.row(db, job_id)["status"] != "completed":
                raise Conflict("Analysis is pending")
            return [dict(row) for row in db.execute("""
                SELECT 'case_created' AS event_type, o.case_id, o.review_id, o.occurred_at, c.direction
                FROM case_outbox o JOIN feedback_case c USING(case_id,review_id,topic_id)
                WHERE o.review_id = ? AND o.sent = 0 AND o.suppressed = 0 ORDER BY o.topic_id
            """, (job_id,))]

    def mark_case_published(self, job_id: str, case_id: str) -> bool:
        with self.transaction(write=True) as db:
            cursor = db.execute(
                "UPDATE case_outbox SET sent = 1 WHERE review_id = ? AND case_id = ? AND suppressed=0",
                (job_id, case_id),
            )
            return cursor.rowcount == 1

    def fail(self, job_id, error):
        with self.transaction(write=True) as db:
            row = self.row(db, job_id)
            if row["status"] == "failed" and row["error"] == error:
                return self.job(row)
            if row["status"] not in ("queued", "awaiting_topics"):
                raise Conflict("Job has already finished")
            db.execute("UPDATE reviews SET status = 'failed', error = ? WHERE review_id = ?", (error, job_id))
            update_for_review(db, job_id)
            return self.job(self.row(db, job_id))

    def analytics(self, start: date, end: date, topic_id: str | None) -> Analytics:
        if end < start:
            raise ValueError("date_to must be on or after date_from")
        try:
            previous_start = start - timedelta(days=(end - start).days + 1)
        except OverflowError as exc:
            raise ValueError("Previous period falls outside the supported dates") from exc

        def period(db, first, last):
            counts = db.execute("""
                SELECT COUNT(DISTINCT r.review_id) AS reviews,
                       COUNT(DISTINCT CASE WHEN t.sentiment = 'positive' THEN r.review_id END) AS positive,
                       COUNT(DISTINCT CASE WHEN t.sentiment = 'negative' THEN r.review_id END) AS negative,
                       COUNT(DISTINCT CASE WHEN t.sentiment = 'neutral' THEN r.review_id END) AS neutral,
                       COUNT(DISTINCT a.complaint_id) AS complaints,
                       COUNT(DISTINCT CASE WHEN a.complaint_id IS NOT NULL THEN r.review_id END) AS affected
                FROM reviews r
                LEFT JOIN fragments f ON f.review_id = r.review_id
                LEFT JOIN fragment_topic a ON a.fragment_id = f.fragment_id
                LEFT JOIN review_topic t ON t.review_id = r.review_id AND t.topic_id = a.topic_id
                WHERE r.status = 'completed' AND r.published_date BETWEEN ? AND ?
                  AND (? IS NULL OR t.topic_id = ?)
                """, (first.isoformat(), last.isoformat(), topic_id, topic_id)).fetchone()
            # Count decisions per review/topic, not per evidence row.
            decisions = db.execute("""
                SELECT COUNT(*) FILTER (WHERE routing_reason='registered') AS registered,
                       COUNT(*) FILTER (WHERE routing_reason IN ('no_route','outside_scope')) AS unrouted
                FROM review_topic JOIN reviews USING(review_id)
                WHERE published_date BETWEEN ? AND ? AND (? IS NULL OR topic_id=?)
            """, (first.isoformat(), last.isoformat(), topic_id, topic_id)).fetchone()
            return Period(date_from=first, date_to=last, reviews=counts["reviews"],
                          registered_cases=decisions["registered"], unrouted_negatives=decisions["unrouted"],
                          positive=counts["positive"], negative=counts["negative"],
                          neutral=counts["neutral"], complaints=counts["complaints"],
                          complaint_share=counts["affected"] / counts["reviews"] if counts["reviews"] else None)

        with self.transaction() as db:
            selected = period(db, start, end)
            previous = period(db, previous_start, start - timedelta(days=1))
        share_change = None
        if selected.complaint_share is not None and previous.complaint_share is not None:
            share_change = selected.complaint_share - previous.complaint_share
        return Analytics(selected=selected, previous=previous, change=Change(
            complaints=selected.complaints - previous.complaints, complaint_share=share_change,
        ))


    def list_routes(self):
        with self.transaction() as db:
            return routing.routes(db)

    @staticmethod
    def ensure_owner(db, owner_id):
        db.execute("INSERT INTO product_owner VALUES (?) ON CONFLICT DO NOTHING", (owner_id,))

    def set_owner(self, direction, owner_id):
        with self.transaction(write=True) as db:
            self.ensure_owner(db,owner_id)
            db.execute("UPDATE product_direction SET owner_id=? WHERE direction=?", (owner_id, direction))

    def set_route(self, topic, settings):
        allowed = routing.DEFAULTS.get(topic)
        if settings.direction is not None and settings.direction != allowed:
            raise ValueError("Direction does not match the topic")
        if settings.auto_create_case and not settings.direction:
            raise ValueError("A route requires a direction and an owner")
        try:
            datetime.now(timezone.utc) + timedelta(hours=settings.reaction_hours)
        except OverflowError as exc:
            raise ValueError("Deadline outside the supported date range") from exc
        with self.transaction(write=True) as db:
            if isinstance(settings, RouteEdit):
                actual = next((t for t in routing.routes(db) if t.topic_id == topic), None)
                if actual is None:
                    raise ValueError("Unknown topic")
                if actual != settings.expected:
                    raise Conflict("Route changed since it was read")
                self.ensure_owner(db,settings.owner_id)
                db.execute("UPDATE product_direction SET owner_id=? WHERE direction=?",
                           (settings.owner_id, settings.direction))
            if settings.direction and not db.execute("""
                SELECT 1 FROM product_direction JOIN product_owner USING(owner_id) WHERE direction=?
            """, (settings.direction,)).fetchone():
                raise ValueError("Missing owner")
            updated = db.execute("""
                UPDATE topic SET direction=?, auto_create_case=?, reaction_hours=? WHERE topic_id=?
            """, (settings.direction, int(settings.auto_create_case), settings.reaction_hours, topic))
            if not updated.rowcount:
                raise ValueError("Unknown topic")
            return next(t for t in routing.routes(db) if t.topic_id == topic)

    def list_cases(self, direction, review_id, limit, after, status=None, escalated=None):
        with self.transaction() as db:
            rows = db.execute("""
                SELECT c.*, COALESCE((
                    SELECT json_extract(f.payload, '$.text')
                    FROM fragments f JOIN fragment_topic a USING(fragment_id)
                    WHERE f.review_id=c.review_id AND f.sentiment='negative' AND a.topic_id=c.topic_id
                    ORDER BY json_extract(f.payload, '$.start') LIMIT 1
                ), json_extract(r.payload, '$.text')) AS preview,
                (SELECT json_group_array(json_object('at', at, 'to_status', to_status))
                 FROM (SELECT at, to_status FROM case_history h WHERE h.case_id=c.case_id
                       AND h.from_status IS NOT h.to_status ORDER BY h.version DESC LIMIT 4)) AS recent_events
                FROM feedback_case c JOIN reviews r USING(review_id)
                WHERE (? IS NULL OR c.direction=?) AND (? IS NULL OR c.review_id=?)
                AND (? IS NULL OR c.status=?) AND (? IS NULL OR (c.escalated_at IS NOT NULL)=?)
                AND c.case_id>? ORDER BY c.case_id LIMIT ?
            """, (direction, direction, review_id, review_id, status, status, escalated, escalated, after, limit))
            return [CaseSummary(**{**row, "preview": mask_contacts(row["preview"])[:180],
                                   "recent_events": json.loads(row["recent_events"])}) for row in rows]

    def get_case(self, case_id, *, direction=None):
        with self.transaction() as db:
            row = db.execute("SELECT * FROM feedback_case WHERE case_id=? AND (? IS NULL OR direction=?)",
                             (case_id, direction, direction)).fetchone()
            if not row:
                return None
            review = Review.model_validate_json(self.row(db, row["review_id"])["payload"])
            links = db.execute("""
                SELECT a.fragment_id, a.complaint_id FROM fragments f JOIN fragment_topic a USING(fragment_id)
                WHERE f.review_id=? AND a.topic_id=? AND f.sentiment='negative' ORDER BY a.fragment_id
            """, (row["review_id"], row["topic_id"])).fetchall()
            history = db.execute("""SELECT at,from_status,to_status,author_id,reason FROM case_history
                                    WHERE case_id=? ORDER BY version""", (case_id,)).fetchall()
            return CaseDetail(**row, history=[dict(e) for e in history], review_text=review.text, fragment_ids=[x[0] for x in links],
                              complaint_ids=sorted({x[1] for x in links if x[1] is not None}))

    def pending_assignments(self, now, grace, limit):
        # REST and CSV lack a case_outbox row. Give the normal AMQP path a head start,
        # but neither a publisher confirm nor a missing event proves assignment.
        with self.transaction() as db:
            created = "c.created_at"
            if not getattr(db, "postgres", False):
                db.create_function("assignment_utc", 1, _sqlite_utc, deterministic=True)
                created = "assignment_utc(c.created_at)"
            # PostgreSQL compares timestamptz directly. SQLite stores ISO strings.
            now = now.astimezone(timezone.utc)
            return db.execute(f"""
                SELECT c.*,COALESCE(f.attempts,0) AS previous_attempts FROM feedback_case c
                LEFT JOIN case_outbox o ON o.case_id=c.case_id
                LEFT JOIN assignment_failure f ON f.case_id=c.case_id
                WHERE c.status='new' AND c.owner_id IS NULL AND c.due_at IS NULL
                  AND c.first_reaction_at IS NULL AND c.escalated_at IS NULL AND c.closed_at IS NULL
                  AND (o.case_id IS NULL OR (o.suppressed=0 AND {created}<=?))
                  AND (f.case_id IS NULL OR f.retry_at<=?)
                ORDER BY {created},c.case_id LIMIT ?
            """, ((now - grace).isoformat(timespec="microseconds"), now.isoformat(), limit)).fetchall()

    def assignment_failed(self, case_id, reason, now, max_attempts):
        now = now.astimezone(timezone.utc)
        with self.transaction(write=True) as db:
            # Another consumer may have succeeded since the failed transaction.
            row = db.execute("""
                SELECT f.attempts FROM feedback_case c LEFT JOIN assignment_failure f USING(case_id)
                WHERE c.case_id=? AND c.status='new' AND c.owner_id IS NULL
                  AND (f.case_id IS NULL OR f.retry_at<=?)
            """, (case_id, now.isoformat())).fetchone()
            if row is None:
                return
            attempts = (row["attempts"] or 0) + 1
            retry = now + timedelta(seconds=30) if attempts < max_attempts else None
            db.execute("""
                INSERT INTO assignment_failure(case_id,attempts,reason,failed_at,retry_at) VALUES(?,?,?,?,?)
                ON CONFLICT(case_id) DO UPDATE SET attempts=excluded.attempts, reason=excluded.reason,
                    failed_at=excluded.failed_at, retry_at=excluded.retry_at
            """, (case_id, attempts, reason, now.isoformat(), retry and retry.isoformat()))
            return attempts

    def assign_case(self, case_id, owner_id, due_at, *, retry_clock=None):
        with self.transaction(write=True) as db:
            row = db.execute("SELECT * FROM feedback_case WHERE case_id=?", (case_id,)).fetchone()
            if not row:
                raise ValueError("Unknown case")
            if (row["owner_id"] is not None or row["status"] != "new" or row["due_at"] is not None
                    or row["first_reaction_at"] or row["closed_at"] or row["escalated_at"]):
                return False
            if db.execute("SELECT 1 FROM case_outbox WHERE case_id=? AND suppressed=1", (case_id,)).fetchone():
                return False
            # All AMQP deliveries defer to the scheduled retry once a failure
            # is durable. Recheck under the same lock as the history write.
            failure = db.execute("SELECT retry_at FROM assignment_failure WHERE case_id=?", (case_id,)).fetchone()
            if failure and (retry_clock is None or not failure["retry_at"]
                            or datetime.fromisoformat(failure["retry_at"]) > retry_clock):
                return False
            if not db.execute("SELECT 1 FROM product_owner WHERE owner_id=?", (row["target_owner_id"],)).fetchone():
                raise InvalidAssignment("Missing registered owner")
            if not db.execute("SELECT 1 FROM product_direction WHERE direction=?", (row["direction"],)).fetchone():
                raise InvalidAssignment("Missing registered direction")
            expected = datetime.fromisoformat(row["created_at"]) + timedelta(hours=row["reaction_hours"])
            if owner_id != row["target_owner_id"] or due_at != expected:
                raise InvalidAssignment("Assignment differs from registered owner or SLA")
            db.execute("""
                UPDATE feedback_case SET owner_id=?, due_at=?, version=version+1 WHERE case_id=?
            """, (owner_id, due_at.isoformat(), case_id))
            db.execute("""INSERT INTO case_history VALUES(?, ?, ?, 'new', 'new', 'Система', ?)""",
                       (case_id,row["version"]+1,datetime.now(timezone.utc).isoformat(),"Назначен владелец " + owner_id))
            db.execute("DELETE FROM assignment_failure WHERE case_id=?", (case_id,))
            return True

    def unrouted(self, start, end, topic, limit, offset):
        if start > end:
            raise ValueError("date_to must be on or after date_from")
        with self.transaction() as db:
            return [UnroutedNegative(**row) for row in db.execute("""
                SELECT review_id, topic_id, routing_reason AS reason FROM review_topic JOIN reviews USING(review_id)
                WHERE routing_reason IN ('no_route','outside_scope') AND published_date BETWEEN ? AND ?
                AND (? IS NULL OR topic_id=?) ORDER BY review_id, topic_id LIMIT ? OFFSET ?
            """, (start.isoformat(), end.isoformat(), topic, topic, limit, offset))]


def default_store() -> Store:
    if os.environ.get("ISFEED_STORAGE") == "postgres":
        from .postgres import PostgresStore
        return PostgresStore(os.environ["DATABASE_URL"], os.environ.get("REDIS_URL"))
    return Store(os.environ.get("ISFEED_DB", "reviews.sqlite3"))
