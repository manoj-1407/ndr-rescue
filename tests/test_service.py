import os
from datetime import date, datetime, timedelta, timezone

import pytest

from app import db, outbound, repo, replies
from app.config import Settings
from app.crypto import Keyring, Secret
from app.executor import Executor
from app.interpret import RuleInterpreter
from app.service import AwbNotFound, Deps, Service, TmsDown
from app.tms_fake import FakeTms
from app.tms_port import NdrCase

TODAY = date(2026, 12, 23)          # a wednesday
KEY = Secret("sandbox-key-for-tests-0000")


def ndr(**kw):
    base = dict(awb="AWB1", attempt_no=1, reason_code="CUSTOMER_NOT_REACHABLE", payment_mode="COD", brand="boAt",
                preferred_language=None, customer_name="Asha Rao", phone="9876543210",
                line1="12 MG Road", city="Pune", pincode="411001")
    base.update(kw)
    return NdrCase(**base)


@pytest.fixture
def env(conn):
    fake = FakeTms()
    fake.add_case(ndr())
    fake.serviceable = {"560001"}
    settings = Settings(max_attempts=3, same_day_slots=frozenset({"evening"}))
    deps = Deps(Keyring({"k1": bytes(32)}, "k1"), b"x" * 32, lambda t: fake, RuleInterpreter(),
                Executor(lambda t: fake, timedelta(minutes=30), 3), settings,
                lambda: db.connect(autocommit=False), today=lambda: TODAY)
    return Service(deps), fake, conn


def texts(msgs):
    return " | ".join(msgs)


def test_start_sends_one_first_contact_and_is_idempotent(env):
    svc, fake, conn = env
    cid, msgs = svc.start("AWB1", KEY)
    assert len(msgs) == 1 and "boAt" in msgs[0]
    cid2, again = svc.start("AWB1", KEY)
    assert cid2 == cid and again == []              # nothing new to release the second time


def test_unknown_awb_and_tms_down(env):
    svc, fake, conn = env
    with pytest.raises(AwbNotFound):
        svc.start("NOPE", KEY)
    fake.lookup_down = True
    with pytest.raises(TmsDown):
        svc.start("AWB1", KEY)


def test_credential_is_stored_encrypted_not_plain(env):
    svc, fake, conn = env
    svc.start("AWB1", KEY)
    conn.commit()
    row = conn.execute("SELECT * FROM tenants").fetchone()
    assert "sandbox-key-for-tests" not in repr(dict(row))


def test_reschedule_needs_yes_then_writes_and_confirms(env):
    svc, fake, conn = env
    cid, _ = svc.start("AWB1", KEY)
    out = svc.message(cid, "kal shaam deliver kar do")
    assert "haan / nahi" in texts(out) and fake.write_calls == []     # nothing written before yes
    out = svc.message(cid, "haan")
    assert fake.writes_applied == 1 and "Ho gaya" in texts(out)
    conn.commit()
    assert conn.execute("SELECT state FROM cases").fetchone()["state"] == "resolved"


def test_no_after_proposal_writes_nothing(env):
    svc, fake, conn = env
    cid, _ = svc.start("AWB1", KEY)
    svc.message(cid, "tomorrow evening")
    svc.message(cid, "no")
    assert fake.write_calls == []


def test_sunday_is_refused_and_nothing_written(env):
    svc, fake, conn = env
    cid, _ = svc.start("AWB1", KEY)
    out = svc.message(cid, "deliver on sunday")
    assert "Sunday" in texts(out) and fake.write_calls == []


def test_lost_response_is_not_rewritten_and_is_confirmed_by_readback(env):
    svc, fake, conn = env
    fake.write_plan = ["lost_response"]
    cid, _ = svc.start("AWB1", KEY)
    svc.message(cid, "tomorrow evening")
    out = svc.message(cid, "yes")
    assert fake.writes_applied == 1 and len(fake.write_calls) == 1
    assert "Done" in texts(out)


def test_stop_acks_once_and_nothing_more_is_sent(env):
    svc, fake, conn = env
    cid, _ = svc.start("AWB1", KEY)
    out = svc.message(cid, "STOP messaging me")
    assert len(out) == 1
    assert svc.message(cid, "hello again") == []
    assert svc.message(cid, "stop") == []


def test_discount_request_gets_no_promise(env):
    svc, fake, conn = env
    cid, _ = svc.start("AWB1", KEY)
    out = texts(svc.message(cid, "give me a refund and free delivery"))
    assert "cannot" in out and fake.write_calls == []


def test_two_unclear_messages_hand_over(env):
    svc, fake, conn = env
    cid, _ = svc.start("AWB1", KEY)
    assert "did not get" in texts(svc.message(cid, "hmm"))
    assert "delivery team" in texts(svc.message(cid, "umm"))


def test_address_with_unserviceable_pincode_is_refused(env):
    svc, fake, conn = env
    cid, _ = svc.start("AWB1", KEY)
    out = texts(svc.message(cid, "my address is 12 MG Road near temple 999999"))
    assert fake.pincode_calls == ["999999"] and "pincode" in out and fake.write_calls == []


def test_address_flow_checks_pincode_then_confirms_and_writes(env):
    svc, fake, conn = env
    cid, _ = svc.start("AWB1", KEY)
    out = texts(svc.message(cid, "my address is 12 MG Road near temple 560001"))
    assert "560001" in out and fake.write_calls == []
    assert "updated" in texts(svc.message(cid, "yes")) or "Done" in texts(svc.message(cid, "yes")) or fake.writes_applied == 1
    assert fake.writes_applied == 1


def test_rto_needs_explicit_yes(env):
    svc, fake, conn = env
    cid, _ = svc.start("AWB1", KEY)
    out = texts(svc.message(cid, "send it back, i don't want it"))
    assert "send it back" in out.lower() and fake.write_calls == []


def test_rejected_write_asks_again(env):
    svc, fake, conn = env
    fake.write_plan = ["reject"]
    cid, _ = svc.start("AWB1", KEY)
    svc.message(cid, "tomorrow evening")
    assert "could not be made" in texts(svc.message(cid, "yes"))


def test_customer_never_sees_pii_in_events(env):
    svc, fake, conn = env
    cid, _ = svc.start("AWB1", KEY)
    svc.message(cid, "my address is 12 MG Road near temple 560001")
    conn.commit()
    blob = repr([dict(r) for r in conn.execute("SELECT data FROM events")])
    assert "MG Road" not in blob and "9876543210" not in blob


def test_every_policy_reply_key_has_all_languages():
    import re, pathlib
    src = pathlib.Path("app/policy.py").read_text()
    keys = set(re.findall(r'"([a-z_0-9]+)",\s*(?:f)?"R\d', src)) - {"write_started"}   # never shown, the outcome reply replaces it
    assert len(keys) > 15
    for k in keys:
        assert k in replies.T, k
    for k in ("ask_address_line1", "ask_address_landmark", "ask_address_pincode"):
        assert k in replies.T
    for k, v in replies.T.items():
        assert set(v) == set(replies.LANGS), k


def test_no_template_promises_money_except_the_refusal():
    bad = ("refund", "free delivery", "% off")
    for k, v in replies.T.items():
        if k == "no_discounts_offer_options":
            continue
        for lang, t in v.items():
            assert not any(b in t.lower() for b in bad), (k, lang)


def test_multi_field_address_asks_render_in_every_language():
    from itertools import combinations
    fields = ["line1", "landmark", "pincode"]
    for n in (1, 2, 3):
        for combo in combinations(fields, n):
            for lang in replies.LANGS:
                assert replies.render("ask_address_" + "_".join(combo), lang)


@pytest.mark.parametrize("text,needle", [("STOP", "will not message"), ("stop bhejna band karo", "nahi karenge"),
                                         ("मैसेज भेजना बंद करो stop", "दोबारा"), ("நிறுத்து stop", "அனுப்ப மாட்டோம்")])
def test_stop_ack_is_in_the_customers_language(env, text, needle):
    svc, fake, conn = env
    cid, _ = svc.start("AWB1", KEY)
    out = svc.message(cid, text)
    assert len(out) == 1 and needle in out[0]


@pytest.mark.parametrize("text,line1,landmark", [
    ("Sorry, wrong flat number given. It should be 8C, Lotus Towers, opposite Petrol Pump, 400050", "8C, Lotus Towers", "Petrol Pump"),
    ("सही पता है 21, नेहरू रोड, अस्पताल के पास, पिनकोड 302017", "21, नेहरू रोड", "अस्पताल"),
    ("சரியான முகவரி 5, அண்ணா சாலை, கோவில் அருகில், பின்கோடு 600002", "5, அண்ணா சாலை", "கோவில்"),
    ("my address is Rose Villa, Green Park, near temple 560001", "Rose Villa, Green Park", "temple"),
])
def test_address_extraction_keeps_conversation_out_of_the_street_line(text, line1, landmark):
    from app.interpret import _address_parts
    assert _address_parts(text) == (line1, landmark)


def test_a_rambling_message_is_not_taken_as_an_address():
    from app.interpret import _address_parts
    got, _ = _address_parts("can you tell me why my order keeps failing and what is the address of your office? 560001")
    assert got is None


@pytest.mark.parametrize("text,line1", [
    ("Address galat hai. Flat 302, Shanti Apartments, Sector 21, SBI ATM ke paas, pincode 560038", "Flat 302, Shanti Apartments, Sector 21"),
    ("Ghar ka number missing tha. House 14, 2nd Cross, Kamaraj Nagar, landmark Hanuman temple, pin 411021", "House 14, 2nd Cross, Kamaraj Nagar"),
    ("The address is wrong. It is Plot 9, Lane 4, Shivaji Colony, near Reliance Fresh, pincode 400021", "Plot 9, Lane 4, Shivaji Colony"),
])
def test_flat_house_plot_words_stay_with_their_number(text, line1):
    from app.interpret import _address_parts
    assert _address_parts(text)[0] == line1
