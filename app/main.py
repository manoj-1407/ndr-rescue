import logging
import os

from fastapi import FastAPI

from .pii import install_log_redaction


def eval_enabled() -> bool:
    return os.environ.get("ENABLE_EVAL_ENDPOINTS") == "1"


def create_app() -> FastAPI:
    logging.basicConfig(level=logging.INFO)
    install_log_redaction()
    app = FastAPI(title="ndr-rescue")

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    # absent, not forbidden, when the flag is off: the routes should not exist on a deployment
    # that is not meant for the evaluator.
    if eval_enabled():
        from .eval_api import router
        app.include_router(router)
    return app


app = create_app()
