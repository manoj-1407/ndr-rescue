"""runs jobs. one job per transaction: the handler's effects and the job's completion commit
together, so a handler that raises leaves nothing behind except a recorded failed attempt.

this module never sends anything to a customer. customer-visible messages go through the release
door (increment 6), not through here."""
from __future__ import annotations

import logging
import random
import signal
import threading
from datetime import timedelta
from typing import Callable

from . import db, jobs

log = logging.getLogger("ndr.worker")


class Retryable(Exception):
    """handler asks for another attempt. only the class name is recorded, never the message."""


class Permanent(Exception):
    """handler says retrying cannot help."""


Handler = Callable[[object, jobs.Job], None]   # (conn, job); conn is the transaction that commits with completion


class Worker:
    def __init__(self, worker_id: str, handlers: dict[str, Handler], policy: jobs.RetryPolicy, lease: timedelta,
                 connect=db.connect, rng: random.Random | None = None):
        self.worker_id, self.handlers, self.policy, self.lease = worker_id, handlers, policy, lease
        self._connect, self._rng = connect, rng or random.Random()
        self._stop = threading.Event()

    def stop(self) -> None:
        """finish the job in hand, then leave. nothing is abandoned: a job is only ever claimed
        inside run_once, which completes or fails it before returning."""
        self._stop.set()

    def run_once(self) -> bool:
        """claim and process one job. returns False when there was nothing to do."""
        conn = self._connect()
        try:
            job = jobs.claim(conn, self.worker_id, self.lease)
            conn.commit()                       # the claim is durable before any work starts
            if job is None:
                return False
            self._process(conn, job)
            return True
        finally:
            conn.close()

    def _process(self, conn, job: jobs.Job) -> None:
        handler = self.handlers.get(job.kind)
        error, retryable = None, True
        try:
            if handler is None:
                raise Permanent()
            handler(conn, job)
            jobs.complete(conn, job.tenant_id, job.id, job.lease_token)
            conn.commit()
            log.info("job done id=%s kind=%s tenant=%s attempt=%s", job.id, job.kind, job.tenant_id, job.attempts)
            return
        except jobs.LeaseLost:
            conn.rollback()
            log.warning("job lease lost id=%s kind=%s", job.id, job.kind)
            return
        except Exception as e:  # noqa: BLE001
            conn.rollback()                     # the handler's effects go with it
            error = "no_handler" if handler is None else type(e).__name__
            retryable = not isinstance(e, Permanent)
        # failure bookkeeping in its own transaction. only the exception class is kept: a message
        # could carry whatever the handler was looking at.
        try:
            outcome = jobs.fail(conn, job.tenant_id, job.id, job.lease_token, error, retryable=retryable,
                                policy=self.policy, rng=self._rng)
            conn.commit()
            log.log(logging.ERROR if outcome == "dead" else logging.WARNING,
                    "job failed id=%s kind=%s tenant=%s attempt=%s error=%s outcome=%s",
                    job.id, job.kind, job.tenant_id, job.attempts, error, outcome)
        except jobs.LeaseLost:
            conn.rollback()

    def run_forever(self, idle: float = 1.0) -> None:
        while not self._stop.is_set():
            if not self.run_once():
                self._stop.wait(idle)

    def install_signal_handlers(self) -> None:
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: self.stop())


def purge_pii_handler(conn, job: jobs.Job) -> None:
    """retention job. idempotent: purging an already purged case does nothing."""
    from . import repo
    repo.purge_personal_data(conn, job.tenant_id, job.case_id)
