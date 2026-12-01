"""Keys, model names and limits. Read from the environment and `.env`."""

from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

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
