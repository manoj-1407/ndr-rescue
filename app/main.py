import logging
import os
import socket
import threading
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import FastAPI

from . import config, crypto
from .pii import install_log_redaction


def eval_enabled() -> bool:
    return os.environ.get("ENABLE_EVAL_ENDPOINTS") == "1"


def _start_in_process_worker(stop: threading.Event, settings: config.Settings) -> list[threading.Thread]:
    """Starts the background job worker and orphan sweep inside the web process when
    IN_PROCESS_WORKER=1 (useful on single-container free tiers like Render Free)."""
    from . import executor, handlers, jobs
    from .wiring import build_service
    from .worker import Worker

    log = logging.getLogger("ndr.in_process_worker")
    rec = config.load_reconcile(os.environ)
    svc = build_service(os.environ, settings=settings)
    worker = Worker(
        f"web-{socket.gethostname()}-{os.getpid()}",
        handlers.all_handlers(svc),
        jobs.RetryPolicy(rec.backoff_base, rec.backoff_cap),
        timedelta(minutes=2),
    )

    def run_worker():
        log.info("in-process worker started")
        while not stop.is_set():
            try:
                if not worker.run_once():
                    stop.wait(1.5)
            except Exception:  # noqa: BLE001
                log.exception("in-process worker tick failed")
                stop.wait(2.0)

    def run_sweep():
        from . import db
        while not stop.wait(60.0):
            try:
                with db.connect(autocommit=False) as conn:
                    n = executor.escalate_orphans(conn)
                    conn.commit()
                    if n:
                        log.warning("escalated %s orphaned intents", n)
            except Exception:  # noqa: BLE001
                log.exception("in-process orphan sweep failed")

    t1 = threading.Thread(target=run_worker, daemon=True, name="ndr-worker")
    t2 = threading.Thread(target=run_sweep, daemon=True, name="ndr-sweep")
    t1.start()
    t2.start()
    return [t1, t2]


def create_app() -> FastAPI:
    logging.basicConfig(level=logging.INFO)
    install_log_redaction()
    settings = config.load(os.environ)
    config.require_startup(settings, os.environ.get("APP_ENV"))
    crypto.require_startup(os.environ, os.environ.get("APP_ENV"))

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        stop = threading.Event()
        threads: list[threading.Thread] = []
        if os.environ.get("IN_PROCESS_WORKER") == "1":
            try:
                threads = _start_in_process_worker(stop, settings)
            except Exception:  # noqa: BLE001
                logging.getLogger("ndr.main").exception("failed to start in-process worker")
        try:
            yield
        finally:
            stop.set()
            for t in threads:
                t.join(timeout=2.0)
            from . import db
            db.close_pool()

    app = FastAPI(title="ndr-rescue", lifespan=lifespan)
    app.state.settings = settings

    @app.get("/healthz")
    def healthz():
        # names only, never values
        return {"ok": True, "config_incomplete": list(settings.config_incomplete)}

    @app.get("/api/status")
    def public_status():
        """Non-sensitive runtime summary for the landing page & simulator."""
        return {
            "ok": True,
            "eval_enabled": eval_enabled(),
            "interpreter": (
                "llm+rules"
                if (
                    (os.environ.get("ANTHROPIC_API_KEY") and os.environ.get("INTERPRETER_MODEL"))
                    or os.environ.get("GEMINI_API_KEY")
                    or os.environ.get("GROQ_API_KEY")
                )
                else "rules"
            ),
            "worker_mode": "in-process" if os.environ.get("IN_PROCESS_WORKER") == "1" else "external",
            "languages": ["en", "hinglish", "hi", "ta"],
            "config_incomplete": list(settings.config_incomplete),
        }

    @app.get("/api/eval-summary")
    def eval_summary():
        """Serves the committed frozen evaluation reports from eval/*.result.json."""
        import json
        from pathlib import Path
        eval_dir = Path(__file__).resolve().parent.parent / "eval"
        sets = []
        for label, kind, fname in (
            ("Frozen 1 (24 Dec)", "frozen", "frozen_2026-12-24.result.json"),
            ("Frozen 2 (24 Dec)", "frozen", "frozen2_2026-12-24.result.json"),
        ):
            p = eval_dir / fname
            if p.is_file():
                d = json.loads(p.read_text(encoding="utf-8"))
                sets.append({
                    "label": label,
                    "kind": kind,
                    "conversations": d.get("conversations"),
                    "action_accuracy_pct": d.get("action_accuracy_pct"),
                    "write_correct_pct": d.get("write_correct_pct_of_expected_writes"),
                    "confirmation_correct_pct": d.get("confirmation_correct_pct"),
                    "reply_language_match_pct": d.get("reply_language_match_pct"),
                    "writes_before_confirmation": d.get("writes_before_confirmation"),
                    "duplicate_writes": d.get("duplicate_writes"),
                    "false_rescues": d.get("false_rescues"),
                    "wrong_writes": d.get("wrong_writes"),
                    "verified_rescued": d.get("verified_rescued_shipments"),
                    "by_action": d.get("action_accuracy_by_gold_action") or {},
                    "failure_count": len(d.get("failures") or []),
                })
        return {
            "interpreter": "RuleInterpreter (LLM unmeasured — no API key)",
            "development_sets": [
                {"label": "Supplied Gold", "conversations": 300, "action_accuracy_pct": 100.0, "first_run_pct": 17.7, "wrong_writes": 0, "note": "Rules tuned against this set"},
                {"label": "Paraphrases", "conversations": 53, "action_accuracy_pct": 90.6, "first_run_pct": 77.4, "wrong_writes": 0, "note": "Development set"},
            ],
            "frozen_sets": sets,
            "caveat": "All sets run against FakeTms with RuleInterpreter. 'Frozen' means unseen by rules, not independent.",
        }

    @app.get("/api/templates")
    def list_templates():
        """Returns the real customer reply templates from app/replies.py."""
        from . import replies
        return {
            "languages": list(replies.LANGS),
            "count": len(replies.T),
            "templates": replies.T,
        }

    @app.post("/api/playground/inspect")
    def playground_inspect(payload: dict):
        """Runs the real Python PII tokeniser, language detector, opt-out check,
        date/slot resolver, and RuleInterpreter on a sample message (no DB, no LLM call)."""
        from . import dates, pii, policy
        from .interpret import RuleInterpreter, detect_language
        from .llm_input import CaseContext

        raw = str(payload.get("text") or "")[:500]
        if not raw.strip():
            return {"error": "empty_text"}
        today = dates.today_ist()
        masked = pii.tokenise(raw, pii.KnownPII())
        req = dates.resolve_request(raw, today)
        opt_out = policy.is_opt_out(raw)
        ctx = CaseContext("CUSTOMER_NOT_REACHABLE", "Dellivery", 1, None, pii.KnownPII())
        interp = RuleInterpreter().interpret(ctx, [], raw)
        return {
            "today_ist": today.isoformat(),
            "language_detected": detect_language(raw),
            "is_opt_out": opt_out,
            "pii": {
                "masked_text": masked.text,
                "redacted_count": len(masked.tokens),
                "token_kinds": sorted({k.strip("[]").rsplit("_", 1)[0] for k in masked.tokens}),
            },
            "date": {
                "status": req.date.status,
                "day": req.date.day.isoformat() if req.date.day else None,
                "reason": req.date.reason,
                "matched": list(req.date.matched),
            },
            "slot": {
                "status": req.slot.status,
                "slot": req.slot.slot,
                "reason": req.slot.reason,
            },
            "interpretation": {
                "intent": interp.intent if interp else "unclear",
                "language": interp.language if interp else "other",
                "confidence": round(interp.confidence, 2) if interp else 0.0,
                "address_line1": interp.address_line1 if interp else None,
                "landmark": interp.landmark if interp else None,
            },
            "pincode_candidates": policy.pincode_candidates(raw),
        }

    # absent, not forbidden, when the flag is off: the routes should not exist on a deployment
    # that is not meant for the evaluator.
    if eval_enabled():
        from .eval_api import router
        app.include_router(router)
    from .ops_api import router as ops_router
    app.include_router(ops_router)
    from .webhooks import router as webhook_router
    app.include_router(webhook_router)
    dist = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", "console", "dist"))
    has_console = os.path.isdir(dist)
    if has_console:
        from fastapi import HTTPException
        from fastapi.responses import FileResponse

        index_html = os.path.join(dist, "index.html")

        @app.get("/", include_in_schema=False)
        def root():
            return FileResponse(index_html)

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa_fallback(full_path: str):
            if full_path.startswith("api/"):
                raise HTTPException(404, "not found")
            candidate = os.path.realpath(os.path.join(dist, full_path))
            if candidate.startswith(dist + os.sep) and os.path.isfile(candidate):
                return FileResponse(candidate)
            return FileResponse(index_html)
    else:
        @app.get("/", include_in_schema=False)
        def root():
            return {"service": "ndr-rescue", "health": "/healthz"}

    return app


app = create_app()
