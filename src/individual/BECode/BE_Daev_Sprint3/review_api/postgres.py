"""PostgreSQL adapter for the panel on top of DACode's domain tables."""
from contextlib import contextmanager
from datetime import datetime, date
from pathlib import Path
from uuid import UUID, uuid5, NAMESPACE_URL

import psycopg
from da_storage import Database, DashboardCache, DARepository
from .store import Store, Conflict
from . import routing
from .contracts import CaseSummary
from .privacy import mask_contacts

LOCK = 74120517


class Row(dict):
    """Expose the same named and positional fields as sqlite3.Row."""
    def __getitem__(self, key):
        if isinstance(key, int):
            return tuple(self.values())[key]
        return super().__getitem__(key)


def rows(cursor):
    names = [col.name for col in cursor.description] if cursor.description else []
    def build(values):
        return Row(zip(names, (v.isoformat() if isinstance(v, (datetime, date)) else v for v in values)))
    return build


class Session:
    postgres = True

    def __init__(self, connection):
        self.conn = connection

    def cursor(self):
        return psycopg.ClientCursor(self.conn, row_factory=rows)

    def execute(self, query, args=()):
        # Shared statements contain only qmark parameters. Values are bound by psycopg.
        return self.cursor().execute(query.replace('?', '%s'), args)

    def executemany(self, query, params):
        with self.cursor() as cur:
            cur.executemany(query.replace('?', '%s'), params)


class PostgresStore(Store):
    temporary_errors = (psycopg.OperationalError, psycopg.InterfaceError, ConnectionError, TimeoutError)
    assignment_errors = (psycopg.IntegrityError, psycopg.DataError, Conflict)

    def __init__(self, dsn, redis_url=None):
        self.database = Database(dsn)
        self.cache = DashboardCache(redis_url) if redis_url else None
        self.da = DARepository(self.database)
        self.database.migrate()
        Database(dsn, Path(__file__).with_name('migrations')).migrate()
        with self.transaction(write=True) as db:
            if not db.execute("SELECT 1 FROM public.topic LIMIT 1").fetchone():
                for direction in routing.DEFAULTS.values():
                    owner = 'demo-' + direction
                    db.execute('INSERT INTO public.product_owner VALUES (?,?)', (owner, owner))
                    db.execute('INSERT INTO public.product_direction VALUES (?,?,?)', (direction,direction,owner))
                db.executemany("""INSERT INTO public.topic(topic_id,name,direction_id,auto_create_case)
                    VALUES(?,?,?,?)""", [(k,v,routing.DEFAULTS.get(k),int(k in routing.DEFAULTS))
                                         for k,v in routing.TOPICS.items()])

    @contextmanager
    def transaction(self, *, write=False):
        try:
            with self.database.transaction() as conn:
                if write:
                    # Preserve the BE's single-writer semantics for compare-and-swap
                    # and outbox operations, including concurrent HTTP requests.
                    conn.execute('SELECT pg_advisory_xact_lock(%s)', (LOCK,))
                else:
                    conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
                conn.execute('SET LOCAL search_path TO panel, public')
                conn.execute("SET LOCAL TIME ZONE 'UTC'")
                yield Session(conn)
        except (psycopg.errors.UniqueViolation, psycopg.errors.SerializationFailure) as exc:
            raise Conflict('Запись уже существует или была изменена') from exc

    @staticmethod
    def insert(db, review, source='api_batch'):
        if db.execute('SELECT 1 FROM reviews WHERE review_id=?',(review.review_id,)).fetchone():
            return False
        key = review.review_id
        try:
            uid = UUID(key)
        except ValueError:
            uid = uuid5(NAMESPACE_URL, 'isfeedbank/reviews/' + key)
        published = review.published_at
        day = published if type(published) is date else published.date()
        rating = review.rating if review.rating in range(1,6) else None
        db.execute("""INSERT INTO public.review(review_id,source,external_id,text,rating,published_at,received_at)
            VALUES(?,?,?,?,?,?,now())""",(uid,source,key,review.text,rating,published))
        db.execute("""INSERT INTO reviews(review_id,uid,published_date,payload) VALUES(?,?,?,?)""",
                   (key,uid,day.isoformat(),review.model_dump_json()))
        return True

    @staticmethod
    def save_review_topics(db, job_id):
        # Keep each piece of evidence once, with a separate link for every topic.
        db.execute("""INSERT INTO public.topic(topic_id,name)
            SELECT DISTINCT a.topic_id, a.topic_id FROM fragments f JOIN fragment_topic a USING(fragment_id)
            WHERE f.review_id=? AND a.topic_id IS NOT NULL ON CONFLICT DO NOTHING""", (job_id,))
        db.execute("""INSERT INTO public.review_topic(review_id,topic_id,sentiment)
            SELECT r.uid,a.topic_id,CASE WHEN bool_or(f.sentiment='negative') THEN 'negative'
              WHEN bool_or(f.sentiment='positive') THEN 'positive' ELSE 'neutral' END
            FROM fragments f JOIN fragment_topic a USING(fragment_id) JOIN reviews r USING(review_id)
            WHERE f.review_id=? AND a.topic_id IS NOT NULL GROUP BY r.uid,a.topic_id""",(job_id,))

    def list_cases(self, direction, review_id, limit, after, status=None, escalated=None):
        with self.transaction() as db:
            data=db.execute("""
                WITH page AS MATERIALIZED (
                    SELECT * FROM feedback_case c WHERE (? IS NULL OR c.direction=?)
                    AND (? IS NULL OR c.review_id=?) AND (? IS NULL OR c.status=?)
                    AND (? IS NULL OR (c.escalated_at IS NOT NULL)=?) AND c.case_id>?
                    ORDER BY c.case_id LIMIT ?
                )
                SELECT c.*,COALESCE((
                    SELECT f.payload::jsonb->>'text' FROM fragments f JOIN fragment_topic a USING(fragment_id)
                    WHERE f.review_id=c.review_id AND f.sentiment='negative' AND a.topic_id=c.topic_id
                    ORDER BY (f.payload::jsonb->>'start')::integer LIMIT 1
                ),r.payload::jsonb->>'text') AS preview,
                (SELECT json_agg(e) FROM (
                    SELECT at,to_status FROM public.case_status_history h
                    WHERE h.case_id=c.case_id::uuid AND (h.version=1 OR h.from_status<>h.to_status)
                    ORDER BY h.version DESC LIMIT 4) e) AS recent_events
                FROM page c JOIN reviews r USING(review_id) ORDER BY c.case_id
            """,(direction,direction,review_id,review_id,status,status,escalated,escalated,after,limit))
            return [CaseSummary(**{**r,'preview':mask_contacts(r['preview'])[:180],
                                   'recent_events':r['recent_events'] or []}) for r in data]

    @staticmethod
    def ensure_owner(db, owner_id):
        db.execute("INSERT INTO product_owner VALUES (?,?) ON CONFLICT DO NOTHING", (owner_id,owner_id))

    def snapshot(self, load):
        with self.transaction() as db:
            key = 'panel-v1:' + str(db.execute('SELECT revision FROM snapshot_version').fetchone()[0])
            cached = self.cache.get(key) if self.cache else None
            if cached is not None:
                return cached['rows']
            result = load(db)
        if self.cache:
            self.cache.set(key, {'rows':result})
        return result
