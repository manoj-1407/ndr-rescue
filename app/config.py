"""business settings. there are no defaults for anything the brief does not state: an unset or
malformed value is recorded as an issue, and what happens next depends on the class.

  A  blocks the dependent action only            max attempts, same-day slots
  B  refuses to start in production              message retention, credential retention
  C  runs, degraded, health says so              reminder wait, escalation wait
  D  has a safe behaviour when unset             idempotency window (never retry blind), hand-back (ops only)

`load` never raises and never guesses. callers decide what to do with `Settings.issues`.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Mapping

SLOTS = frozenset({"morning", "afternoon", "evening"})

MISSING = "CFG_MISSING"
INVALID = "CFG_INVALID"


class ConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class Issue:
    code: str       # CFG_MISSING | CFG_INVALID
    name: str       # env var
    klass: str      # A B C D
    detail: str = ""

    def __str__(self) -> str:
        return f"{self.code} {self.name} (class {self.klass}){': ' + self.detail if self.detail else ''}"


@dataclass(frozen=True)
class Settings:
    max_attempts: int | None = None
    same_day_slots: frozenset[str] | None = None  # empty set is a real answer: no same-day re-attempts
    message_retention_days: int | None = None
    credential_retention_days: int | None = None
    reminder_after: timedelta | None = None
    escalate_after: timedelta | None = None
    idempotency_window: timedelta | None = None
    hand_back_enabled: bool = False
    issues: tuple[Issue, ...] = ()

    def _bad(self, klass: str) -> tuple[Issue, ...]:
        return tuple(i for i in self.issues if i.klass == klass)

    @property
    def blocked_actions(self) -> tuple[str, ...]:
        """class A names whose dependent action is refused until fixed."""
        return tuple(i.name for i in self._bad("A"))

    @property
    def startup_errors(self) -> tuple[Issue, ...]:
        return self._bad("B")

    @property
    def config_incomplete(self) -> tuple[str, ...]:
        """everything that is unset or malformed in classes A, B and C, for /healthz."""
        return tuple(i.name for i in self.issues if i.klass in ("A", "B", "C"))

    def case_limits(self) -> dict:
        """the part of the settings the policy engine reads, as CaseSnapshot keyword arguments."""
        return {"max_attempts": self.max_attempts, "same_day_slots": self.same_day_slots}


def _int(env, name, klass, issues, minimum):
    raw = env.get(name)
    if raw is None or raw.strip() == "":
        issues.append(Issue(MISSING, name, klass))
        return None
    try:
        v = int(raw.strip())
    except ValueError:
        issues.append(Issue(INVALID, name, klass, "not an integer"))
        return None
    if v < minimum:
        issues.append(Issue(INVALID, name, klass, f"must be >= {minimum}"))
        return None
    return v


def _slots(env, name, klass, issues):
    raw = env.get(name)
    if raw is None:   # unset is different from set-to-empty
        issues.append(Issue(MISSING, name, klass))
        return None
    parts = [p.strip().lower() for p in raw.split(",") if p.strip()]
    unknown = [p for p in parts if p not in SLOTS]
    if unknown:
        issues.append(Issue(INVALID, name, klass, "unknown slot " + ",".join(unknown)))
        return None
    return frozenset(parts)


def load(env: Mapping[str, str]) -> Settings:
    issues: list[Issue] = []
    max_attempts = _int(env, "MAX_ATTEMPTS", "A", issues, 1)
    same_day = _slots(env, "SAME_DAY_SLOTS", "A", issues)
    msg_ret = _int(env, "MESSAGE_RETENTION_DAYS", "B", issues, 1)
    cred_ret = _int(env, "CREDENTIAL_RETENTION_DAYS", "B", issues, 1)
    rem = _int(env, "REMINDER_AFTER_MINUTES", "C", issues, 1)
    esc = _int(env, "ESCALATE_AFTER_MINUTES", "C", issues, 1)
    if rem is not None and esc is not None and esc <= rem:
        issues.append(Issue(INVALID, "ESCALATE_AFTER_MINUTES", "C", "must be longer than the reminder wait"))
        esc = None

    # class D: unset is safe by construction, so it is not an issue. a malformed value still is.
    d_issues: list[Issue] = []
    win = None
    if env.get("IDEMPOTENCY_WINDOW_MINUTES", "").strip():
        win = _int(env, "IDEMPOTENCY_WINDOW_MINUTES", "D", d_issues, 1)
    hand = env.get("HAND_BACK_ENABLED", "").strip().lower()
    if hand not in ("", "0", "1", "true", "false"):
        d_issues.append(Issue(INVALID, "HAND_BACK_ENABLED", "D", "use 0 or 1"))
        hand = ""
    issues += d_issues

    return Settings(
        max_attempts=max_attempts,
        same_day_slots=same_day,
        message_retention_days=msg_ret,
        credential_retention_days=cred_ret,
        reminder_after=timedelta(minutes=rem) if rem else None,
        escalate_after=timedelta(minutes=esc) if esc else None,
        idempotency_window=timedelta(minutes=win) if win else None,
        hand_back_enabled=hand in ("1", "true"),
        issues=tuple(issues),
    )


@dataclass(frozen=True)
class Reconcile:
    """how hard to try to confirm a write. these are engineering settings, not client business rules:
    the values below were set by the project owner as provisional and every one can be overridden."""
    max_attempts: int = 5
    backoff_base: timedelta = timedelta(seconds=5)
    backoff_cap: timedelta = timedelta(seconds=60)      # jitter is fixed at 50-100% of each wait
    tms_requests_per_minute: int = 30                   # the kick-off call said 30 per minute per key
    issues: tuple[Issue, ...] = ()


def load_reconcile(env: Mapping[str, str]) -> Reconcile:
    d = Reconcile()
    issues: list[Issue] = []

    def num(name, default, minimum=1):
        raw = env.get(name)
        if raw is None or raw.strip() == "":
            return default
        try:
            v = int(raw.strip())
        except ValueError:
            issues.append(Issue(INVALID, name, "E", "not an integer"))
            return default
        if v < minimum:
            issues.append(Issue(INVALID, name, "E", f"must be >= {minimum}"))
            return default
        return v

    attempts = num("RECONCILE_MAX_ATTEMPTS", d.max_attempts)
    base = num("RECONCILE_BACKOFF_BASE_SECONDS", int(d.backoff_base.total_seconds()))
    cap = num("RECONCILE_BACKOFF_CAP_SECONDS", int(d.backoff_cap.total_seconds()))
    if cap < base:
        issues.append(Issue(INVALID, "RECONCILE_BACKOFF_CAP_SECONDS", "E", "must not be below the base"))
        base, cap = int(d.backoff_base.total_seconds()), int(d.backoff_cap.total_seconds())
    rpm = num("TMS_REQUESTS_PER_MINUTE", d.tms_requests_per_minute)
    return Reconcile(attempts, timedelta(seconds=base), timedelta(seconds=cap), rpm, tuple(issues))


def require_startup(settings: Settings, app_env: str | None) -> None:
    """production refuses to boot on a class B problem; other environments only get the warning
    through /healthz."""
    if app_env == "production" and settings.startup_errors:
        raise ConfigError("refusing to start: " + "; ".join(str(i) for i in settings.startup_errors))
