import logging
import os
import socket
import threading
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import FastAPI
from fastapi.responses import RedirectResponse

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
            "interpreter": "llm+rules" if (os.environ.get("ANTHROPIC_API_KEY") and os.environ.get("INTERPRETER_MODEL")) else "rules",
            "worker_mode": "in-process" if os.environ.get("IN_PROCESS_WORKER") == "1" else "external",
            "languages": ["en", "hinglish", "hi", "ta"],
            "config_incomplete": list(settings.config_incomplete),
        }

    # absent, not forbidden, when the flag is off: the routes should not exist on a deployment
    # that is not meant for the evaluator.
    if eval_enabled():
        from .eval_api import router
        app.include_router(router)
    from .ops_api import router as ops_router
    app.include_router(ops_router)
    dist = os.path.join(os.path.dirname(__file__), "..", "console", "dist")
    has_console = os.path.isdir(dist)
    if has_console:
        from fastapi.staticfiles import StaticFiles
        app.mount("/console", StaticFiles(directory=dist, html=True), name="console")

    @app.get("/", include_in_schema=False)
    def root():
        if has_console:
            return RedirectResponse(url="/console/")
        return {"service": "ndr-rescue", "health": "/healthz"}

    return app


app = create_app()
