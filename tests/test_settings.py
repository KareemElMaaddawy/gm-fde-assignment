"""A bad `.env` must never print its values."""

from datetime import datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from receptionist.domain.model import Limits
from receptionist.settings import RuleSettings, Settings


def test_unknown_keys_are_ignored(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("OPENROUTER_API_KEY=a\nOPENAI_API_KEY=b\nSOMETHING_ELSE=hush\n")

    assert Settings(_env_file=env).openai_api_key.get_secret_value() == "b"  # type: ignore[call-arg]


def test_errors_hide_values(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    env = tmp_path / ".env"
    env.write_text("OPENROUTER_API_KEY=hush-hush\nLLM_TIMEOUT_MS=hush-hush\n")

    with pytest.raises(ValidationError) as error:
        Settings(_env_file=env)  # type: ignore[call-arg]
    assert "hush-hush" not in str(error.value)


def test_keys_do_not_show_in_repr() -> None:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        openrouter_api_key="hush-hush",  # type: ignore[arg-type]
        openai_api_key="hush-hush",  # type: ignore[arg-type]
    )
    assert "hush-hush" not in repr(settings)


def test_rules_need_no_keys(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("OPENROUTER_API_KEY", "OPENAI_API_KEY", "RECEPTIONIST_NOW"):
        monkeypatch.delenv(key, raising=False)
    rules = RuleSettings(_env_file=tmp_path / "none")  # type: ignore[call-arg]
    assert rules.now == datetime(2026, 11, 2, 10, 0)
    assert rules.limits == Limits()


def test_the_clock_is_set_by_receptionist_now(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RECEPTIONIST_NOW", "2026-11-03T14:30")
    assert RuleSettings().now == datetime(2026, 11, 3, 14, 30)


def test_the_clock_has_no_time_zone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RECEPTIONIST_NOW", "2026-11-03T14:30-05:00")
    with pytest.raises(ValidationError):
        RuleSettings()
