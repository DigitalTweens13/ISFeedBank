from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import psycopg
from psycopg.rows import dict_row


class Database:
    """PostgreSQL connection factory and repeatable SQL migration runner."""

    def __init__(self, dsn: str | None = None, migrations: Path | None = None) -> None:
        self.dsn = dsn or os.environ.get("DATABASE_URL", "")
        if not self.dsn.startswith(("postgresql://", "postgres://")):
            raise ValueError("DATABASE_URL must be a PostgreSQL URL")
        self.migrations = migrations or Path(__file__).resolve().parents[1] / "migrations"

    def connect(self) -> psycopg.Connection:
        return psycopg.connect(self.dsn, row_factory=dict_row)

    @contextmanager
    def transaction(self) -> Iterator[psycopg.Connection]:
        """Commit on success and roll back if an exception leaves the block."""
        with self.connect() as connection:
            yield connection

    def migrate(self) -> list[str]:
        applied: list[str] = []
        with self.transaction() as connection:
            connection.execute("SELECT pg_advisory_xact_lock(74120516)")
            connection.execute(
                "CREATE TABLE IF NOT EXISTS da_schema_migration "
                "(version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
            )
            done = {row["version"] for row in connection.execute("SELECT version FROM da_schema_migration")}
            for path in sorted(self.migrations.glob("[0-9]*.sql")):
                if path.name in done:
                    continue
                connection.execute(path.read_text(encoding="utf-8"), prepare=False)
                connection.execute("INSERT INTO da_schema_migration(version) VALUES (%s)", (path.name,))
                applied.append(path.name)
        return applied
