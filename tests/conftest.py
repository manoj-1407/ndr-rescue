import os

import psycopg
import pytest

from app import db


def _db_up() -> bool:
    try:
        with psycopg.connect(db.dsn(), connect_timeout=2):
            return True
    except Exception:
        return False


@pytest.fixture
def conn():
    """a fresh schema per test. cheap here, and it is the only way past the events truncate guard."""
    if not _db_up():
        # ci sets REQUIRE_DB=1 so a missing database fails the run instead of skipping silently
        msg = "no postgres at DATABASE_URL"
        if os.environ.get("REQUIRE_DB") == "1":
            pytest.fail(msg)
        pytest.skip(msg)
    c = db.connect(autocommit=False)
    c.execute("DROP SCHEMA public CASCADE")
    c.execute("CREATE SCHEMA public")
    c.commit()
    db.migrate(c)
    yield c
    c.rollback()
    c.close()
