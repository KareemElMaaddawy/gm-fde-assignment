"""Keys, model names and limits. Read from the environment and `.env`."""

from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import NaiveDatetime, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from receptionist.domain.model import Limits

AGENT_NAME = "receptionist"

Effort = Literal["none", "low"]


class Settings(BaseSettings):
    # `.env` holds keys this class does not declare. Without `ignore` pydantic rejects them and
    # prints their values in the error; `hide_input_in_errors` covers every other error.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    openrouter_api_key: SecretStr
    openai_api_key: SecretStr
    openrouter_base_url: str = "https://openrouter.ai/api/v1"

    livekit_url: str = "ws://localhost:7880"
    livekit_api_key: str = "devkey"
    livekit_api_secret: SecretStr = SecretStr("secret")

    llm_model: str = "openai/gpt-6-luna"
    llm_effort: Effort = "low"
    # Milliseconds, one request. Spec 6.1: 8 s per request, one retry, 20 s per run.
    llm_timeout_ms: int = 8_000
    run_timeout_s: float = 20.0

    stt_model: str = "gpt-live-transcribe"
    tts_provider: Literal["openrouter", "openai"] = "openrouter"
    tts_model: str = "elevenlabs/eleven-flash-v2.5"
    tts_voice: str = "sarah"
    tts_fallback_model: str = "gpt-4o-mini-tts"


def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # values come from the environment


class RuleSettings(BaseSettings):
    """Clock, database and limits. Separate from `Settings`, so loading the data needs no keys."""

    model_config = SettingsConfigDict(
        env_file=".env", env_prefix="RECEPTIONIST_", extra="ignore", hide_input_in_errors=True
    )

    # Naive Toronto time, as in the files. Frozen because the calendar covers Nov 2-13, 2026 only.
    now: NaiveDatetime = datetime(2026, 11, 2, 10, 0)
    database: Path = Path("data/receptionist.db")

    # Spec 5. Not to be tuned while building (spec 9).
    name_person: float = 0.80
    name_company_word: float = 0.66
    name_company_joined: float = 0.92
    name_partial_word: float = 0.80

    @property
    def limits(self) -> Limits:
        return Limits(
            person=self.name_person,
            company_word=self.name_company_word,
            company_joined=self.name_company_joined,
            partial_word=self.name_partial_word,
        )


def get_rule_settings() -> RuleSettings:
    return RuleSettings()


class LangfuseSettings(BaseSettings):
    """Traces and evals. Separate from `Settings`, so a call needs no Langfuse keys."""

    model_config = SettingsConfigDict(
        env_file=".env", env_prefix="LANGFUSE_", extra="ignore", hide_input_in_errors=True
    )

    public_key: str
    secret_key: SecretStr
    base_url: str


def get_langfuse_settings() -> LangfuseSettings:
    return LangfuseSettings()  # type: ignore[call-arg]  # values come from the environment
