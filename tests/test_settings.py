"""A bad `.env` must never print its values."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from receptionist.settings import Settings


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
