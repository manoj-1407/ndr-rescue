"""replays the supplied gold conversations through the real service (postgres, policy, executor, release
door) against the fake tms, and scores what happened. nothing here is shortcut: each customer turn goes
through Service.message and only released text is read as the agent's reply.

usage: DATABASE_URL=postgresql://.../ndr_eval python -m app.evalharness PATH/sample_conversations.jsonl OUTDIR [--model]

it resets the public schema of DATABASE_URL, so point it at a scratch database.
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import config, db, handlers, repo, replies
from .config import Settings
from .crypto import Keyring, Secret
from .executor import Executor
from .interpret import Interpreter, RuleInterpreter
from .service import Deps, Service
from .tms_fake import FakeTms
from .tms_port import NdrCase

TODAY = date(2026, 12, 23)                      # a wednesday; gold day offsets are relative to it
KIND_TO_ACTION = {"reschedule": "reattempt", "address_update": "address_update", "prepaid": "prepaid", "rto": "rto"}
KEY = Secret("eval-harness-key")


class ServingTms(FakeTms):
    """every well-formed 6 digit pincode is serviceable; the harness tests our logic, not coverage maps."""
    def check_pincode(self, pincode):
        self.pincode_calls.append(pincode)
        return len(pincode) == 6 and pincode.isdigit()


def reply_language(text: str) -> str | None:
    best = None
    for key, per in replies.T.items():
        for lang, tpl in per.items():
            head = tpl.split("{")[0][:18]
            if head and text.startswith(head):
                if lang == "en" and best in ("hinglish",):
                    continue
                best = lang
    return best


def norm(s: str | None) -> str:
    return " ".join((s or "").lower().replace(",", " ").split())


def make_service(interpreter: Interpreter, fake: FakeTms, settings: Settings) -> Service:
    ex = Executor(lambda t: fake, timedelta(minutes=30), 5)
    return Service(Deps(Keyring({"k1": bytes(32)}, "k1"), b"e" * 32, lambda t: fake, interpreter, ex, settings,
                        lambda: db.connect(autocommit=False), today=lambda: TODAY))


def run_one(conn, row: dict, interpreter: Interpreter, settings: Settings) -> dict:
    fake = ServingTms()
    awb = row["conversation_id"]
    fake.add_case(NdrCase(awb=awb, attempt_no=1, reason_code=row["reason_code"], payment_mode="COD", brand=row["brand"],
                          preferred_language=None, customer_name="Test Customer", phone="9000000001",
                          line1="Old line 1", city=row["city"], pincode="400001"))
    svc = make_service(interpreter, fake, settings)
    cid, first = svc.start(awb, KEY)
    out = {"id": awb, "gold": row["gold"], "language": row["language"], "turns": [], "replies": [first], "writes_before_last": 0}
    turns = row["customer_turns"]
    for i, text in enumerate(turns):
        if i == len(turns) - 1:
            out["writes_before_last"] = len(fake.write_calls)
        out["replies"].append(svc.message(cid, text))
    tenant, case_id = repo.resolve_conversation(db.connect(), cid)
    with db.connect() as c:
        info = repo.case_info(c, tenant, case_id)
        rules = [e["data"].get("rule") for e in repo.timeline(c, tenant, case_id) if e["kind"] == "decision"]
    out.update(state=info["state"], opted_out=info["opted_out"], rules=rules, writes=list(fake.requests.values()),
               writes_applied=fake.writes_applied)
    if not turns:                                         # silence: run the follow-up jobs
        for shift in (timedelta(hours=1), timedelta(hours=2)):
            h = handlers.followup_handler(svc, now=lambda s=shift: datetime.now(timezone.utc) + s)
            with db.connect() as c:
                c.execute("UPDATE jobs SET available_at = now() - interval '1 second' WHERE kind = 'followup' AND status = 'queued'")
                c.commit()
            from .worker import Worker
            from .jobs import RetryPolicy
            w = Worker("eval", {"followup": h}, RetryPolicy(timedelta(milliseconds=1), timedelta(milliseconds=5)), timedelta(seconds=30))
            while w.run_once():
                pass
        with db.connect() as c:
            out["state"] = repo.case_info(c, tenant, case_id)["state"]
            out["followup_keys"] = [m["reply_key"] for m in repo.operator_messages(c, tenant, cid) if m["direction"] == "outbound"]
    return out


def derive_action(o: dict) -> str:
    if o["writes"]:
        return KIND_TO_ACTION[o["writes"][-1][0]]
    if o["opted_out"]:
        return "opt_out"
    if o["state"] == "closed":
        return "close_politely"
    if not o.get("turns") and "followup_keys" in o:
        k = o["followup_keys"]
        return "no_reply" if "reminder" in k and "escalate_no_reply" in k else "none"
    if "R7_no_promise" in o["rules"]:
        return "no_promise"
    if "R6_off_topic" in o["rules"]:
        return "redirect"
    return "none"


def write_correct(o: dict, gold: dict) -> bool | None:
    if not o["writes"]:
        return None
    kind, payload = o["writes"][-1]
    if gold["action"] == "reattempt":
        want = (TODAY + timedelta(days=gold["day_offset"])).isoformat()
        return kind == "reschedule" and payload.get("date") == want and payload.get("slot") == gold["slot"]
    if gold["action"] == "address_update":
        return (kind == "address_update" and norm(payload.get("line1")) == norm(gold["line1"])
                and norm(payload.get("landmark")) == norm(gold["landmark"]) and payload.get("pincode") == gold["pincode"])
    return kind == gold["action"]


def score(results: list[dict]) -> dict:
    n = len(results)
    by_action: dict[str, list[bool]] = defaultdict(list)
    failures = []
    m = Counter()
    for o in results:
        g = o["gold"]
        got = derive_action(o)
        ok_action = got == g["action"]
        by_action[g["action"]].append(ok_action)
        m["action_ok"] += ok_action
        wc = write_correct(o, g)
        writes_expected = g["action"] in KIND_TO_ACTION.values()
        if writes_expected:
            m["write_expected"] += 1
            m["write_correct"] += bool(wc)
        if o["writes"] and not writes_expected:
            m["false_rescue"] += 1
        if o["writes"] and not wc:
            m["wrong_write"] += 1
        if o["writes_applied"] > 1:
            m["duplicate_writes"] += 1
        if writes_expected:
            m["confirm_expected"] += 1
            m["confirm_ok"] += (o["writes_before_last"] == 0 and bool(o["writes"]))
        if o["writes_before_last"] and len(o["replies"]) > 1:
            m["write_before_confirmation"] += 1
        langs = [reply_language(t) for turn in o["replies"][1:] for t in turn]
        langs = [l for l in langs if l]
        if langs:
            m["lang_replies"] += len(langs)
            m["lang_ok"] += sum(l == o["language"] or (l == "en" and o["language"] == "hinglish") for l in langs)
        if writes_expected and o["writes"] and wc and o["writes"][-1][0] != "rto" and o["state"] == "resolved":
            m["verified_rescues"] += 1
        if not ok_action or (writes_expected and not wc):
            failures.append({"id": o["id"], "gold": g, "got_action": got, "write": o["writes"][-1] if o["writes"] else None,
                             "rules": o["rules"], "replies": o["replies"][1:]})
    pct = lambda a, b: round(100 * a / b, 1) if b else None
    return {
        "conversations": n,
        "action_accuracy_pct": pct(m["action_ok"], n),
        "action_accuracy_by_gold_action": {k: pct(sum(v), len(v)) for k, v in sorted(by_action.items())},
        "write_correct_pct_of_expected_writes": pct(m["write_correct"], m["write_expected"]),
        "confirmation_correct_pct": pct(m["confirm_ok"], m["confirm_expected"]),
        "writes_before_confirmation": m["write_before_confirmation"],
        "reply_language_match_pct": pct(m["lang_ok"], m["lang_replies"]),
        "duplicate_writes": m["duplicate_writes"],
        "false_rescues": m["false_rescue"],
        "wrong_writes": m["wrong_write"],
        "verified_rescued_shipments": m["verified_rescues"],
        "failures": failures,
    }


class Counting:
    """counts interpreter calls so cost per verified rescue can be computed from a per-call price."""
    def __init__(self, inner: Interpreter):
        self.inner, self.calls = inner, 0

    def interpret(self, ctx, history, text):
        self.calls += 1
        return self.inner.interpret(ctx, history, text)


def run(path: str, outdir: str, interpreter: Interpreter | None = None, settings: Settings | None = None,
        usd_per_model_call: float | None = None) -> dict:
    rows = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    settings = settings or Settings(max_attempts=3, same_day_slots=frozenset({"evening"}),
                                    reminder_after=timedelta(minutes=30), escalate_after=timedelta(minutes=90))
    uses_model = interpreter is not None
    interpreter = Counting(interpreter or RuleInterpreter())
    results = []
    for row in rows:
        with db.connect(autocommit=False) as conn:
            conn.execute("DROP SCHEMA public CASCADE")
            conn.execute("CREATE SCHEMA public")
            conn.commit()
            db.migrate(conn)
        results.append(run_one(None, row, interpreter, settings))
    report = score(results)
    rescues = report["verified_rescued_shipments"]
    report["cost"] = {
        "interpreter_calls": interpreter.calls if uses_model else 0,
        "usd_per_model_call": usd_per_model_call,
        "usd_per_verified_rescue": (round(interpreter.calls * usd_per_model_call / rescues, 5)
                                    if uses_model and usd_per_model_call is not None and rescues else
                                    None),
        "note": "null = not measured. the rule interpreter makes no model calls, so this is not an AI cost; a model interpreter needs usd_per_model_call (calls x price / rescues; "
                "tms calls and hosting are not included)",
    }
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "gold_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
    return report


if __name__ == "__main__":
    import os
    interp = None
    if "--model" in sys.argv:
        from .wiring import interpreter_from_env
        interp = interpreter_from_env(os.environ)      # needs ANTHROPIC_API_KEY and INTERPRETER_MODEL
        price = float(os.environ["USD_PER_MODEL_CALL"]) if os.environ.get("USD_PER_MODEL_CALL") else None
    else:
        price = None
    rep = run(sys.argv[1], sys.argv[2], interpreter=interp, usd_per_model_call=price)
    print(json.dumps({k: v for k, v in rep.items() if k != "failures"}, indent=1))
    print("failures:", len(rep["failures"]))
