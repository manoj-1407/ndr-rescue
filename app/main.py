import logging
import os

from fastapi import FastAPI
from fastapi.responses import RedirectResponse

from . import config, crypto
from .pii import install_log_redaction


def eval_enabled() -> bool:
    return os.environ.get("ENABLE_EVAL_ENDPOINTS") == "1"


def create_app() -> FastAPI:
    logging.basicConfig(level=logging.INFO)
    install_log_redaction()
    settings = config.load(os.environ)
    config.require_startup(settings, os.environ.get("APP_ENV"))
    crypto.require_startup(os.environ, os.environ.get("APP_ENV"))
    app = FastAPI(title="ndr-rescue")
    app.state.settings = settings

    @app.get("/healthz")
    def healthz():
        # names only, never values
        return {"ok": True, "config_incomplete": list(settings.config_incomplete)}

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
