from __future__ import annotations

import os
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

MIGRATIONS = Path(__file__).resolve().parent.parent / "migrations"


def dsn() -> str:
    return os.environ.get("DATABASE_URL", "postgresql://ndr:ndr@localhost:5432/ndr_test")


def connect(autocommit: bool = False) -> psycopg.Connection:
    return psycopg.connect(dsn(), row_factory=dict_row, autocommit=autocommit)


def migrate(conn: psycopg.Connection) -> list[str]:
    """apply migrations/*.sql in filename order, once each. each file runs in its own transaction."""
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())")
    conn.commit()
    done = {r["name"] for r in conn.execute("SELECT name FROM schema_migrations").fetchall()}
    applied = []
    for f in sorted(MIGRATIONS.glob("*.sql")):
        if f.name in done:
            continue
        conn.execute(f.read_text(encoding="utf-8"))
        conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (f.name,))
        conn.commit()
        applied.append(f.name)
    return applied
