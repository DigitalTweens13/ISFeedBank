"""Verify an isolated, restored PostgreSQL copy before and after the MVP migrations."""
import hashlib
import os
from pathlib import Path
from urllib.parse import urlparse

import psycopg
from psycopg import sql

from da_storage import Database
from review_api import postgres
from review_api.postgres import PostgresStore


def snapshot(url):
    # Compare every original row, including dictionaries, job statuses, the
    # immutable registration snapshot, outboxes and history. Never print data.
    checks = {}
    with psycopg.connect(url) as conn:
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        conn.execute("SET LOCAL TIME ZONE 'UTC'")
        tables = conn.execute("""SELECT schemaname, tablename FROM pg_tables
                                 WHERE schemaname IN ('public','panel')""").fetchall()
        for schema, table in tables:
            rows = conn.execute(sql.SQL("SELECT to_jsonb(t)::text FROM {} t ORDER BY 1").format(
                sql.Identifier(schema, table)))
            checks[schema, table] = [hashlib.sha256(row[0].encode()).digest() for row in rows]
    return checks


def run():
    source = os.environ["SOURCE_TEST_DATABASE_URL"]
    target = os.environ["PANEL_TEST_DATABASE_URL"]
    if source == target or any(not urlparse(url).path.startswith("/test_") or
                               urlparse(url).hostname not in ("127.0.0.1", "localhost") for url in (source, target)):
        raise ValueError("Use separate local test_* databases")
    original = snapshot(source)
    assert original == snapshot(target), "pg_restore differs from source"
    panel = Path(postgres.__file__).with_name("migrations")
    runners = [Database(target), Database(target, panel)]
    expected = {p.name for runner in runners for p in runner.migrations.glob("[0-9]*.sql")}
    PostgresStore(target)
    with psycopg.connect(target) as conn:
        installed = {r[0] for r in conn.execute("SELECT version FROM public.da_schema_migration")}
    assert installed == expected, installed ^ expected
    upgraded = snapshot(target)
    for name, hashes in original.items():
        if name == ("public", "da_schema_migration"):
            assert set(hashes) <= set(upgraded[name])
        else:
            assert upgraded[name] == hashes, name
    PostgresStore(target)
    assert all(runner.migrate() == [] for runner in runners)
    assert snapshot(target) == upgraded
    print("OK: restored and upgraded", len(original), "tables,", sum(map(len, original.values())),
          "original rows, restart unchanged,", sorted(installed))


if __name__ == "__main__":
    run()
