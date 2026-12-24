"""operator accounts: argon2id passwords, random session tokens stored hashed, login throttling.
no password or token is ever logged or returned except the session token in its own cookie."""
from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_ph = PasswordHasher()
SESSION_TTL = timedelta(hours=12)
MAX_FAILS = 5
FAIL_WINDOW = timedelta(minutes=15)
MIN_PASSWORD = 10


class WeakPassword(Exception):
    pass


class Locked(Exception):
    pass


def _h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def create_operator(conn, tenant_id: int, email: str, password: str) -> int:
    if len(password) < MIN_PASSWORD:
        raise WeakPassword()
    return conn.execute("INSERT INTO operators (tenant_id, email, password_hash) VALUES (%s,%s,%s) RETURNING id",
                        (tenant_id, email.strip(), _ph.hash(password))).fetchone()["id"]


def login(conn, email: str, password: str) -> tuple[str, int, int] | None:
    """returns (session token, operator id, tenant id), None for a wrong email or password. the same
    work is done either way so response time does not say which emails exist."""
    eh = _h(email.strip().lower())
    fails = conn.execute("SELECT count(*) AS n FROM login_attempts WHERE email_hash = %s AND NOT ok AND at > now() - %s",
                         (eh, FAIL_WINDOW)).fetchone()["n"]
    if fails >= MAX_FAILS:
        raise Locked()
    row = conn.execute("SELECT id, tenant_id, password_hash FROM operators WHERE lower(email) = lower(%s) AND disabled_at IS NULL",
                       (email.strip(),)).fetchone()
    ok = False
    try:
        _ph.verify(row["password_hash"] if row else _DUMMY, password)
        ok = row is not None
    except (VerificationError, InvalidHashError):
        ok = False
    conn.execute("INSERT INTO login_attempts (email_hash, ok) VALUES (%s,%s)", (eh, ok))
    if not ok:
        return None
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO operator_sessions (token_hash, operator_id, tenant_id, expires_at) VALUES (%s,%s,%s, now() + %s)",
                 (_h(token), row["id"], row["tenant_id"], SESSION_TTL))
    return token, row["id"], row["tenant_id"]


def session(conn, token: str | None) -> tuple[int, int] | None:
    """(operator id, tenant id) for a live session."""
    if not token:
        return None
    r = conn.execute("SELECT s.operator_id, s.tenant_id FROM operator_sessions s JOIN operators o ON o.id = s.operator_id"
                     " WHERE s.token_hash = %s AND s.expires_at > now() AND o.disabled_at IS NULL", (_h(token),)).fetchone()
    return (r["operator_id"], r["tenant_id"]) if r else None


def logout(conn, token: str | None) -> None:
    if token:
        conn.execute("DELETE FROM operator_sessions WHERE token_hash = %s", (_h(token),))


_DUMMY = _ph.hash("not-a-real-password")
