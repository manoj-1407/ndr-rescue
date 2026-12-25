from __future__ import annotations

import os
import threading
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

MIGRATIONS = Path(__file__).resolve().parent.parent / "migrations"

_pool = None
_pool_dsn: str | None = None
_pool_lock = threading.Lock()


def dsn() -> str:
    return os.environ.get("DATABASE_URL", "postgresql://ndr:ndr@localhost:5432/ndr_test")


def _pooling_enabled() -> bool:
    flag = os.environ.get("USE_DB_POOL", "").strip().lower()
    if flag in ("0", "false", "no"):
        return False
    return flag in ("1", "true", "yes") or os.environ.get("APP_ENV") == "production"


class _PooledConn:
    """Thin proxy so existing callers using `conn.close()` or `with db.connect() as c:`
    return the connection to the pool cleanly instead of tearing down TLS sockets."""

    def __init__(self, pool, conn: psycopg.Connection, autocommit: bool):
        self._pool = pool
        self._conn = conn
        self._returned = False
        if conn.autocommit != autocommit:
            conn.autocommit = autocommit

    def close(self) -> None:
        if not self._returned:
            self._returned = True
            try:
                if not self._conn.closed and not self._conn.autocommit:
                    self._conn.rollback()
            except Exception:  # noqa: BLE001
                pass
            try:
                self._pool.putconn(self._conn)
            except Exception:  # noqa: BLE001
                pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is not None:
            try:
                self._conn.rollback()
            except Exception:  # noqa: BLE001
                pass
        elif not self._conn.autocommit:
            try:
                self._conn.commit()
            except Exception:  # noqa: BLE001
                pass
        self.close()
        return False

    def __getattr__(self, name):
        return getattr(self._conn, name)


def _get_pool():
    global _pool, _pool_dsn
    cur_dsn = dsn()
    if _pool is not None and _pool_dsn == cur_dsn:
        return _pool
    with _pool_lock:
        if _pool is not None and _pool_dsn == cur_dsn:
            return _pool
        from psycopg_pool import ConnectionPool
        _pool = ConnectionPool(
            cur_dsn,
            min_size=1,
            max_size=int(os.environ.get("DB_POOL_MAX", "12")),
            kwargs={"row_factory": dict_row},
            open=True,
        )
        _pool_dsn = cur_dsn
        return _pool


def close_pool() -> None:
    global _pool, _pool_dsn
    with _pool_lock:
        if _pool is not None:
            try:
                _pool.close()
            except Exception:  # noqa: BLE001
                pass
            _pool = None
            _pool_dsn = None


def connect(autocommit: bool = False):
    if _pooling_enabled():
        try:
            pool = _get_pool()
            return _PooledConn(pool, pool.getconn(), autocommit=autocommit)
        except Exception:  # noqa: BLE001 - fall back to direct connect if pool unavailable
            pass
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
