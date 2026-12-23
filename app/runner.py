"""the worker process: `python -m app.runner`. runs jobs and, every minute, sweeps dead execute_intent
jobs to a person. several runners can run at once; leases and fencing keep them apart."""
from __future__ import annotations

import logging
import os
import socket
import threading
import time
from datetime import timedelta

from . import config, db, executor, handlers, jobs
from .pii import install_log_redaction
from .wiring import build_service
from .worker import Worker

log = logging.getLogger("ndr.runner")
LEASE = timedelta(minutes=2)


def sweep_forever(stop: threading.Event, every: float = 60.0) -> None:
    while not stop.wait(every):
        try:
            with db.connect(autocommit=False) as conn:
                n = executor.escalate_orphans(conn)
                conn.commit()
                if n:
                    log.warning("escalated %s orphaned intents", n)
        except Exception:  # noqa: BLE001
            log.exception("orphan sweep failed")


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    install_log_redaction()
    rec = config.load_reconcile(os.environ)
    svc = build_service()
    worker = Worker(f"{socket.gethostname()}-{os.getpid()}", handlers.all_handlers(svc),
                    jobs.RetryPolicy(rec.backoff_base, rec.backoff_cap), LEASE)
    worker.install_signal_handlers()
    stop = threading.Event()
    threading.Thread(target=sweep_forever, args=(stop,), daemon=True).start()
    try:
        worker.run_forever()
    finally:
        stop.set()


if __name__ == "__main__":
    main()
