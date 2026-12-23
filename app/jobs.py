"""durable jobs on postgres.

a job is claimed with a lease and a fresh token. finishing, failing or extending it needs the
current token, so a worker that was too slow (its lease expired and someone else took the job)
cannot overwrite the new owner's result: it gets LeaseLost and its transaction rolls back.

delivery is at least once. a crash between a handler's side effects and the commit loses the
side effects (same transaction); a crash after commit but before the worker notices is
impossible, because completion is part of that commit. handlers must still be idempotent for
the case where a job is re-run after its lease expired mid-flight with external effects.

payloads carry references only. `claim` is the one function that is not tenant scoped: it hands a
worker the oldest runnable job of any tenant, with the job's tenant_id, and everything after that
goes through functions that take and filter on that tenant.
"""
from __future__ import annotations

import random
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from psycopg.types.json import Jsonb

from .eventlog import append_event

KINDS = frozenset({"execute_intent", "purge_pii", "followup"})
_REF = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_CODE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")


class LeaseLost(Exception):
    """the job is no longer ours (lease expired and it was re-claimed, or it was already finished)."""


class BadJob(ValueError):
    pass


class JobNotFound(Exception):
    pass


@dataclass(frozen=True)
class RetryPolicy:
    """no module-level defaults: whoever starts a worker states them."""
    base: timedelta
    cap: timedelta

    def delay(self, attempts: int, rng: random.Random) -> timedelta:
        """exponential, capped, with jitter in [50%, 100%] so a burst of failures does not retry in step."""
        raw = min(self.cap, self.base * (2 ** max(attempts - 1, 0)))
        return raw * (0.5 + 0.5 * rng.random())


@dataclass(frozen=True)
class Job:
    id: uuid.UUID
    tenant_id: int
    kind: str
    case_id: uuid.UUID | None
    payload: dict
    attempts: int
    max_attempts: int
    lease_token: uuid.UUID


def _check_payload(payload: dict) -> dict:
    """ids only. a phone number, a name or a sentence cannot be put in a job."""
    for k, v in payload.items():
        if not _CODE.match(k) or not isinstance(v, str) or not _REF.match(v):
            raise BadJob(f"payload field {k!r} must be a uuid reference")
    return payload


def _check_code(code: str) -> str:
    return code if _CODE.match(code) and not re.search(r"\d{5}", code) else "handler_error"


def enqueue(conn, tenant_id: int, kind: str, payload: dict, *, dedupe_key: str, max_attempts: int,
            case_id=None, available_at: datetime | None = None) -> uuid.UUID:
    """idempotent: the same (tenant, dedupe_key) returns the existing job instead of adding a second."""
    if kind not in KINDS:
        raise BadJob(f"unknown job kind {kind!r}")
    if max_attempts < 1:
        raise BadJob("max_attempts must be at least 1")
    row = conn.execute(
        """INSERT INTO jobs (tenant_id, case_id, kind, payload, dedupe_key, max_attempts, available_at)
           VALUES (%s,%s,%s,%s,%s,%s, coalesce(%s, now()))
           ON CONFLICT (tenant_id, dedupe_key) DO UPDATE SET dedupe_key = EXCLUDED.dedupe_key
           RETURNING id""",
        (tenant_id, case_id, kind, Jsonb(_check_payload(payload)), dedupe_key, max_attempts, available_at),
    ).fetchone()
    return row["id"]


def claim(conn, worker_id: str, lease: timedelta, now: datetime | None = None) -> Job | None:
    """take the oldest runnable job: queued and due, or running with an expired lease. a job whose
    lease expired after its last allowed attempt is not run again, it becomes dead."""
    _bury_exhausted(conn, now)
    row = conn.execute(
        """UPDATE jobs SET status = 'running', attempts = attempts + 1, locked_by = %(w)s,
                  lease_token = gen_random_uuid(), lease_expires_at = coalesce(%(now)s, now()) + %(lease)s
           WHERE id = (SELECT id FROM jobs
                       WHERE (status = 'queued' AND available_at <= coalesce(%(now)s, now()))
                          OR (status = 'running' AND lease_expires_at < coalesce(%(now)s, now()))
                       ORDER BY available_at FOR UPDATE SKIP LOCKED LIMIT 1)
           RETURNING id, tenant_id, kind, case_id, payload, attempts, max_attempts, lease_token""",
        {"w": worker_id, "now": now, "lease": lease},
    ).fetchone()
    return None if row is None else Job(**row)


def _bury_exhausted(conn, now) -> None:
    rows = conn.execute(
        """UPDATE jobs SET status = 'dead', finished_at = coalesce(%s, now()), last_error_code = 'lease_expired',
                  lease_token = NULL, lease_expires_at = NULL
           WHERE id IN (SELECT id FROM jobs WHERE status = 'running' AND lease_expires_at < coalesce(%s, now())
                          AND attempts >= max_attempts FOR UPDATE SKIP LOCKED)
           RETURNING id, tenant_id, case_id, kind, attempts""",
        (now, now),
    ).fetchall()
    for r in rows:
        _announce_dead(conn, r["tenant_id"], r["case_id"], r["id"], r["kind"], "lease_expired", r["attempts"])


def _announce_dead(conn, tenant_id, case_id, job_id, kind, error_code, attempts) -> None:
    if case_id is not None:
        append_event(conn, tenant_id, case_id, "job_dead", "system",
                     {"job_id": str(job_id), "job_kind": kind, "error_code": error_code, "attempts": attempts})


def _owned(conn, tenant_id: int, job_id, token) -> dict:
    row = conn.execute(
        "SELECT * FROM jobs WHERE id = %s AND tenant_id = %s FOR UPDATE", (job_id, tenant_id)).fetchone()
    if row is None:
        raise JobNotFound(str(job_id))
    if row["status"] != "running" or row["lease_token"] != token:
        raise LeaseLost(str(job_id))
    return row


def heartbeat(conn, tenant_id: int, job_id, token, lease: timedelta, now: datetime | None = None) -> None:
    _owned(conn, tenant_id, job_id, token)
    conn.execute("UPDATE jobs SET lease_expires_at = coalesce(%s, now()) + %s WHERE id = %s AND tenant_id = %s",
                 (now, lease, job_id, tenant_id))


def complete(conn, tenant_id: int, job_id, token, now: datetime | None = None) -> None:
    _owned(conn, tenant_id, job_id, token)
    conn.execute(
        "UPDATE jobs SET status = 'succeeded', finished_at = coalesce(%s, now()), lease_token = NULL,"
        " lease_expires_at = NULL, last_error_code = NULL WHERE id = %s AND tenant_id = %s",
        (now, job_id, tenant_id))


def fail(conn, tenant_id: int, job_id, token, error_code: str, *, retryable: bool, policy: RetryPolicy,
         rng: random.Random, now: datetime | None = None) -> str:
    """record a failed attempt. retryable failures go back to the queue after a backoff until the
    attempts run out; permanent ones, and exhausted ones, become `dead` and are announced on the case."""
    job = _owned(conn, tenant_id, job_id, token)
    code = _check_code(error_code)
    if retryable and job["attempts"] < job["max_attempts"]:
        wait = policy.delay(job["attempts"], rng)
        conn.execute(
            "UPDATE jobs SET status = 'queued', available_at = coalesce(%s, now()) + %s, last_error_code = %s,"
            " lease_token = NULL, lease_expires_at = NULL, locked_by = NULL WHERE id = %s AND tenant_id = %s",
            (now, wait, code, job_id, tenant_id))
        return "queued"
    conn.execute(
        "UPDATE jobs SET status = 'dead', finished_at = coalesce(%s, now()), last_error_code = %s,"
        " lease_token = NULL, lease_expires_at = NULL WHERE id = %s AND tenant_id = %s",
        (now, code, job_id, tenant_id))
    _announce_dead(conn, tenant_id, job["case_id"], job_id, job["kind"], code, job["attempts"])
    return "dead"


def dead_jobs(conn, tenant_id: int) -> list[dict]:
    """what an operator needs to see: permanent failures, newest first."""
    return conn.execute(
        "SELECT id, case_id, kind, attempts, last_error_code, finished_at FROM jobs"
        " WHERE tenant_id = %s AND status = 'dead' ORDER BY finished_at DESC", (tenant_id,)).fetchall()


def get(conn, tenant_id: int, job_id) -> dict:
    row = conn.execute("SELECT * FROM jobs WHERE id = %s AND tenant_id = %s", (job_id, tenant_id)).fetchone()
    if row is None:
        raise JobNotFound(str(job_id))
    return row
