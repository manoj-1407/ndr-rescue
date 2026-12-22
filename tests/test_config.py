import pytest

from app import config
from app.config import ConfigError, load, require_startup

FULL = {
    "MAX_ATTEMPTS": "3", "SAME_DAY_SLOTS": "evening",
    "MESSAGE_RETENTION_DAYS": "30", "CREDENTIAL_RETENTION_DAYS": "7",
    "REMINDER_AFTER_MINUTES": "90", "ESCALATE_AFTER_MINUTES": "300",
}


def names(s):
    return {(i.code, i.name, i.klass) for i in s.issues}


def test_complete_settings_have_no_issues():
    s = load(FULL)
    assert s.issues == () and s.config_incomplete == ()
    assert s.max_attempts == 3 and s.same_day_slots == {"evening"}


def test_nothing_is_guessed_from_an_empty_environment():
    s = load({})
    assert s.max_attempts is None and s.same_day_slots is None
    assert s.message_retention_days is None and s.credential_retention_days is None
    assert s.reminder_after is None and s.escalate_after is None
    assert s.idempotency_window is None and s.hand_back_enabled is False
    assert {i.klass for i in s.issues} == {"A", "B", "C"}  # class D unset is not a problem


def test_class_a_missing_blocks_only_its_action():
    s = load({k: v for k, v in FULL.items() if k != "MAX_ATTEMPTS"})
    assert s.blocked_actions == ("MAX_ATTEMPTS",)
    assert s.startup_errors == ()
    require_startup(s, "production")  # does not raise
    assert s.case_limits()["max_attempts"] is None


def test_class_b_missing_refuses_production_only():
    s = load({k: v for k, v in FULL.items() if k != "MESSAGE_RETENTION_DAYS"})
    with pytest.raises(ConfigError, match="CFG_MISSING MESSAGE_RETENTION_DAYS"):
        require_startup(s, "production")
    require_startup(s, None)
    require_startup(s, "development")
    assert "MESSAGE_RETENTION_DAYS" in s.config_incomplete


def test_both_retention_settings_are_required_for_production():
    s = load({})
    with pytest.raises(ConfigError) as e:
        require_startup(s, "production")
    assert "MESSAGE_RETENTION_DAYS" in str(e.value) and "CREDENTIAL_RETENTION_DAYS" in str(e.value)


def test_class_c_missing_degrades_and_reports():
    s = load({k: v for k, v in FULL.items() if not k.endswith("_MINUTES")})
    require_startup(s, "production")
    assert set(s.config_incomplete) == {"REMINDER_AFTER_MINUTES", "ESCALATE_AFTER_MINUTES"}
    assert s.reminder_after is None


@pytest.mark.parametrize("name,value,klass", [
    ("MAX_ATTEMPTS", "0", "A"), ("MAX_ATTEMPTS", "three", "A"), ("MAX_ATTEMPTS", "-1", "A"),
    ("SAME_DAY_SLOTS", "midnight", "A"),
    ("MESSAGE_RETENTION_DAYS", "0", "B"), ("CREDENTIAL_RETENTION_DAYS", "x", "B"),
    ("REMINDER_AFTER_MINUTES", "0", "C"),
])
def test_malformed_values_are_issues_never_coerced(name, value, klass):
    s = load({**FULL, name: value})
    assert (config.INVALID, name, klass) in names(s)
    assert getattr(s, {"MAX_ATTEMPTS": "max_attempts", "SAME_DAY_SLOTS": "same_day_slots",
                       "MESSAGE_RETENTION_DAYS": "message_retention_days",
                       "CREDENTIAL_RETENTION_DAYS": "credential_retention_days",
                       "REMINDER_AFTER_MINUTES": "reminder_after"}[name]) is None


def test_escalation_must_come_after_the_reminder():
    s = load({**FULL, "REMINDER_AFTER_MINUTES": "120", "ESCALATE_AFTER_MINUTES": "60"})
    assert s.escalate_after is None and "ESCALATE_AFTER_MINUTES" in s.config_incomplete


def test_empty_same_day_slots_is_an_answer_not_missing():
    s = load({**FULL, "SAME_DAY_SLOTS": ""})
    assert s.same_day_slots == frozenset() and s.issues == ()


def test_class_d_unset_is_safe_and_not_reported():
    s = load(FULL)
    assert s.idempotency_window is None and s.hand_back_enabled is False
    assert s.config_incomplete == ()


def test_class_d_malformed_is_still_an_issue_and_stays_safe():
    s = load({**FULL, "IDEMPOTENCY_WINDOW_MINUTES": "soon", "HAND_BACK_ENABLED": "maybe"})
    assert s.idempotency_window is None and s.hand_back_enabled is False
    assert {i.name for i in s.issues} == {"IDEMPOTENCY_WINDOW_MINUTES", "HAND_BACK_ENABLED"}
    assert s.config_incomplete == ()


def test_class_d_values_load_when_given():
    s = load({**FULL, "IDEMPOTENCY_WINDOW_MINUTES": "1440", "HAND_BACK_ENABLED": "1"})
    assert s.idempotency_window.total_seconds() == 86400 and s.hand_back_enabled


def test_no_hidden_defaults_in_source():
    import inspect
    src = inspect.getsource(config)
    assert "env.get(name, " not in src and "os.environ" not in src


def test_production_app_refuses_to_boot_and_healthz_reports_in_dev(monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import create_app
    for k in list(FULL) + ["IDEMPOTENCY_WINDOW_MINUTES", "HAND_BACK_ENABLED"]:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(ConfigError):
        create_app()
    monkeypatch.setenv("APP_ENV", "development")
    body = TestClient(create_app()).get("/healthz").json()
    assert body["ok"] is True and "MAX_ATTEMPTS" in body["config_incomplete"]
    for k, v in FULL.items():
        monkeypatch.setenv(k, v)
    assert TestClient(create_app()).get("/healthz").json()["config_incomplete"] == []
