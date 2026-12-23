"""builds the real Service from the environment. kept apart from main so tests can swap the pieces."""
from __future__ import annotations

import os
from typing import Callable, Mapping

from . import config, crypto, db
from .executor import Executor
from .interpret import RuleInterpreter
from .rate_limit import RateLimited
from .service import Deps, Service
from .tms_port import TmsNotConfigured, TmsPort


def no_adapter(tenant_id: int) -> TmsPort:
    # replaced by the real adapter once the tms spec is supplied; until then every call says so
    raise TmsNotConfigured()


def build_service(env: Mapping[str, str] = os.environ, settings: config.Settings | None = None,
                  port_for: Callable[[int], TmsPort] = no_adapter) -> Service:
    settings = settings or config.load(env)
    rec = config.load_reconcile(env)
    limited = RateLimited(port_for, rec.tms_requests_per_minute)
    executor = Executor(limited, settings.idempotency_window, rec.max_attempts)
    return Service(Deps(crypto.Keyring.from_env(env), crypto.lookup_key_from_env(env), limited,
                        RuleInterpreter(), executor, settings, lambda: db.connect(autocommit=False)))
