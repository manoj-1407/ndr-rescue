"""the only writer of the audit log. payloads are validated against app/events.py first."""
from __future__ import annotations

from psycopg.types.json import Jsonb

from . import events


def append_event(conn, tenant_id: int, case_id, kind: str, actor: str, data: dict | None = None) -> None:
    conn.execute(
        "INSERT INTO events (case_id, tenant_id, kind, actor, data) VALUES (%s,%s,%s,%s,%s)",
        (case_id, tenant_id, kind, actor, Jsonb(events.validate(kind, data))),
    )
