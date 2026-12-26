"""builds the real Service from the environment. kept apart from main so tests can swap the pieces."""
from __future__ import annotations

import os
import threading
from typing import Callable, Mapping

from . import config, crypto, db, repo
from .executor import Executor
from .interpret import FallbackInterpreter, ModelInterpreter, RuleInterpreter
from .llm_anthropic import AnthropicClient
from .llm_free import GeminiClient, GroqClient
from .rate_limit import RateLimited
from .service import Deps, Service
from .tms_http import DEFAULT_BASE_URL, HttpTms
from .tms_port import TmsNotConfigured, TmsPort


def no_adapter(tenant_id: int) -> TmsPort:
    # kept for tests that explicitly test the unconfigured 503 path
    raise TmsNotConfigured()


def interpreter_from_env(env: Mapping[str, str]):
    """Uses Anthropic, Gemini, or Groq when configured in env; falls back to RuleInterpreter."""
    client = (
        AnthropicClient.from_env(env)
        or GeminiClient.from_env(env)
        or GroqClient.from_env(env)
    )
    return FallbackInterpreter(ModelInterpreter(client), RuleInterpreter()) if client else RuleInterpreter()


def http_port_factory(keyring: crypto.Keyring, base_url: str = DEFAULT_BASE_URL) -> Callable[[int], TmsPort]:
    """Caches one HttpTms (and httpx connection pool) per tenant_id to avoid leaking sockets."""
    cache: dict[int, tuple[crypto.Secret, HttpTms]] = {}
    lock = threading.Lock()

    def port_for(tenant_id: int) -> TmsPort:
        with lock:
            existing = cache.get(tenant_id)
        with db.connect(autocommit=False) as conn:
            key = repo.load_credential(conn, tenant_id, keyring)
            conn.commit()
        if existing is not None and existing[0] == key:
            return existing[1]
        client = HttpTms(key, base_url=base_url)
        with lock:
            old = cache.get(tenant_id)
            cache[tenant_id] = (key, client)
        if old is not None and old[1] is not client:
            try:
                old[1].close()
            except Exception:  # noqa: BLE001
                pass
        return client

    return port_for


def build_service(env: Mapping[str, str] = os.environ, settings: config.Settings | None = None,
                  port_for: Callable[[int], TmsPort] | None = None) -> Service:
    settings = settings or config.load(env)
    rec = config.load_reconcile(env)
    keyring = crypto.Keyring.from_env(env)
    if port_for is None:
        port_for = http_port_factory(keyring, env.get("TMS_BASE_URL") or DEFAULT_BASE_URL)
    limited = RateLimited(port_for, rec.tms_requests_per_minute)
    executor = Executor(limited, settings.idempotency_window, rec.max_attempts)
    return Service(Deps(keyring, crypto.lookup_key_from_env(env), limited,
                        interpreter_from_env(env), executor, settings, lambda: db.connect(autocommit=False)))
