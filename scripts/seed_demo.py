"""fills a scratch database with a few cases through the real service and the FAKE tms, so the console has
something to show. demo data only: names and numbers are invented. never run against a real tenant.

    DATABASE_URL=... python scripts/seed_demo.py --reset OPERATOR_EMAIL OPERATOR_PASSWORD
"""
import sys
from datetime import date, timedelta

sys.path.insert(0, ".")
from app import db, ops_auth, repo  # noqa: E402
from app.config import Settings  # noqa: E402
from app.crypto import Keyring, Secret  # noqa: E402
from app.executor import Executor  # noqa: E402
from app.interpret import RuleInterpreter  # noqa: E402
from app.service import Deps, Service  # noqa: E402
from app.tms_fake import FakeTms  # noqa: E402
from app.tms_port import NdrCase  # noqa: E402


def main(email: str, password: str, reset: bool) -> None:
    if reset:
        with db.connect(autocommit=False) as c:
            c.execute("DROP SCHEMA public CASCADE"); c.execute("CREATE SCHEMA public"); c.commit(); db.migrate(c)
    fake = FakeTms()
    for awb, reason in [("DEMO1", "CUSTOMER_NOT_REACHABLE"), ("DEMO2", "ADDRESS_ISSUE"), ("DEMO3", "CUSTOMER_REFUSED"),
                        ("DEMO4", "CUSTOMER_NOT_REACHABLE"), ("DEMO5", "COD_NOT_READY"), ("DEMO6", "CUSTOMER_NOT_REACHABLE")]:
        fake.add_case(NdrCase(awb=awb, attempt_no=1, reason_code=reason, payment_mode="COD", brand="DemoBrand",
                              customer_name="Demo Customer", phone="9000000000", line1="1 Demo Street", city="Pune", pincode="411001"))
    fake.serviceable = {"560001"}
    ex = Executor(lambda t: fake, timedelta(minutes=30), 3)
    svc = Service(Deps(Keyring({"k1": bytes(32)}, "k1"), b"d" * 32, lambda t: fake, RuleInterpreter(), ex,
                       Settings(max_attempts=3, same_day_slots=frozenset({"evening"})),
                       lambda: db.connect(autocommit=False), today=date.today))
    key = Secret("demo-tenant-key")
    ids = {}
    for awb in ("DEMO1", "DEMO2", "DEMO3", "DEMO4", "DEMO5", "DEMO6"):
        ids[awb], _ = svc.start(awb, key)
    svc.message(ids["DEMO1"], "kal shaam deliver kar do"); svc.message(ids["DEMO1"], "haan")
    svc.message(ids["DEMO2"], "my address is 12 MG Road near temple 560001")
    svc.message(ids["DEMO3"], "send it back, i don't want it")
    svc.message(ids["DEMO4"], "STOP")
    svc.message(ids["DEMO5"], "hmm"); svc.message(ids["DEMO5"], "umm")      # unclear twice: handed to a person
    # a write the courier accepted but never showed on read-back: ends up waiting for a person
    fake.visible_after_reads = 99
    svc.message(ids["DEMO6"], "kal shaam deliver kar do"); svc.message(ids["DEMO6"], "haan")
    with db.connect(autocommit=False) as c:
        t6, _ = repo.resolve_conversation(c, ids["DEMO6"])
        iid = c.execute("SELECT id FROM intents WHERE tenant_id = %s AND status IN ('sent','unknown')", (t6,)).fetchone()["id"]
        try:
            ex.run(c, t6, iid, last_attempt=True)
        except Exception:
            pass
        c.commit()
    with db.connect(autocommit=False) as c:
        tenant, _ = repo.resolve_conversation(c, ids["DEMO1"])
        ops_auth.create_operator(c, tenant, email, password)
        c.commit()
    print("seeded; sign in as", email)


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--reset"]
    main(args[0], args[1], "--reset" in sys.argv)
