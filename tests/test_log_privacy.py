"""what the application actually writes to its logs, with seeded personal data pushed through every
path that touches it. no redaction filter is installed here: the paths must be clean on their own,
the filter in app/pii.py is only the second line of defence."""
import logging

import pytest
from fastapi.testclient import TestClient

from app import events, jobs, repo
from app.crypto import Keyring, Secret
from app.worker import Worker
from tests.test_messages import LINE1, NAME, PHONE, WORDS, full_case, make_case

import os
import random
from datetime import timedelta

NEEDLES = (PHONE, NAME, LINE1, "411021", "shivaji", "kulkarni", "ramesh", "TMS-KEY-SEEDED")
KEY = "TMS-KEY-SEEDED-0001"


@pytest.fixture(autouse=True)
def everything_logged(caplog):
    caplog.set_level(logging.DEBUG)       # root, every logger, lowest level
    yield


def clean(caplog):
    text = caplog.text.lower()
    for n in NEEDLES:
        assert n.lower() not in text, f"{n!r} reached the logs"


def test_eval_endpoints_never_log_what_the_customer_or_evaluator_sends(conn, monkeypatch, caplog):
    from datetime import date
    from app import db
    from app.config import Settings
    from app.executor import Executor
    from app.interpret import RuleInterpreter
    from app.service import Deps, Service
    from app.tms_fake import FakeTms
    from tests.test_service import ndr
    monkeypatch.setenv("ENABLE_EVAL_ENDPOINTS", "1")
    fake = FakeTms()
    fake.add_case(ndr(awb="AWB123456", customer_name=NAME, phone=PHONE, line1=LINE1, pincode="411021"))
    fake.serviceable = {"411021"}
    from app.main import create_app
    app = create_app()
    app.state.service = Service(Deps(Keyring({"k1": bytes(32)}, "k1"), b"x" * 32, lambda t: fake, RuleInterpreter(),
                                     Executor(lambda t: fake, timedelta(minutes=30), 3),
                                     Settings(max_attempts=3, same_day_slots=frozenset({"evening"})),
                                     lambda: db.connect(autocommit=False), today=lambda: date(2026, 12, 23)))
    c = TestClient(app)
    cid = c.post("/api/eval/conversations", json={"awb": "AWB123456", "tms_api_key": KEY}).json()["conversation_id"]
    c.post(f"/api/eval/conversations/{cid}/messages", json={"text": WORDS})
    c.post(f"/api/eval/conversations/{cid}/messages", json={"text": f"{NAME} here, call {PHONE}"})
    c.post(f"/api/eval/conversations/{cid}/messages", json={"text": f"my address is {LINE1} near temple 411021"})
    c.post(f"/api/eval/conversations/{cid}/messages", json={"text": "yes"})
    c.post(f"/api/eval/conversations/{cid}/messages", json={"text": "STOP"})
    c.post("/api/eval/conversations/unknown/messages", json={"text": WORDS})
    assert caplog.records, "the test must be observing something"
    clean(caplog)


def test_message_storage_events_and_purge_log_nothing_personal(conn, caplog):
    t, cid, conv, iid = full_case(conn)
    repo.purge_personal_data(conn, t, cid)
    conn.commit()
    clean(caplog)


def test_rejected_event_payloads_do_not_reach_logs_or_the_exception(conn, caplog):
    t, cid, conv = make_case(conn)
    with pytest.raises(events.InvalidEvent) as e:
        repo.append_event(conn, t, cid, "outbound", "system", {"reply_key": WORDS, "text": f"{NAME} {PHONE}"})
    conn.rollback()
    logging.getLogger("t").exception("append failed")  # what a careless handler would do
    for n in NEEDLES:
        assert n.lower() not in (str(e.value) + repr(e.value)).lower()
    clean(caplog)


def test_failing_jobs_log_only_ids_and_error_classes(conn, caplog):
    t, cid, conv, iid = full_case(conn)
    conn.execute("UPDATE jobs SET status = 'succeeded', finished_at = now()")
    jobs.enqueue(conn, t, "purge_pii", {}, dedupe_key="x", max_attempts=1, case_id=cid)
    conn.commit()

    def h(c, job):
        raise RuntimeError(f"{NAME} {PHONE} {LINE1} 411021")

    Worker("w", {"purge_pii": h}, jobs.RetryPolicy(timedelta(seconds=1), timedelta(seconds=2)),
           timedelta(seconds=30), rng=random.Random(0)).run_once()
    assert "RuntimeError" in caplog.text
    clean(caplog)


def test_credentials_never_appear_in_logs_even_when_things_fail(conn, caplog):
    ring = Keyring({"k1": os.urandom(32)}, "k1")
    t = repo.ensure_tenant(conn, "h")
    repo.store_credential(conn, t, Secret(KEY), ring)
    conn.commit()
    secret = repo.load_credential(conn, t, ring)
    logging.getLogger("t").info("using %s / %r / %s", secret, secret, f"{secret}")
    try:
        Keyring({"k1": os.urandom(32)}, "k1").decrypt("k1", bytes(conn.execute(
            "SELECT credential_ciphertext c FROM tenants").fetchone()["c"]), t)
    except Exception:
        logging.getLogger("t").exception("decrypt failed")
    assert KEY.lower() not in caplog.text.lower()
    clean(caplog)


def test_the_redaction_filter_is_a_second_line_not_the_first(caplog):
    """sanity check for this file's premise: with no filter installed, a careless log line would leak."""
    logging.getLogger("careless").info("customer said %s", WORDS)
    with pytest.raises(AssertionError):
        clean(caplog)
