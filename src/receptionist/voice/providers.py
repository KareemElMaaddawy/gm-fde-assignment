"""Speech to text and text to speech. Never pass `keywords`: names would leave the building."""

from livekit.agents import inference
from livekit.plugins import openai

from receptionist.settings import Settings


def build_stt(settings: Settings) -> openai.STT:
    return openai.STT(
        model=settings.stt_model,
        api_key=settings.openai_api_key.get_secret_value(),
        # The plugin cuts segments itself for this model, on its own VAD. Named here so the
        # choice is visible.
        vad=inference.VAD(model="silero"),
    )


def build_tts(settings: Settings) -> openai.TTS:
    if settings.tts_provider == "openai":
        return openai.TTS(
            model=settings.tts_fallback_model,
            api_key=settings.openai_api_key.get_secret_value(),
            response_format="mp3",
        )
    return openai.TTS(
        model=settings.tts_model,
        voice=settings.tts_voice,
        base_url=settings.openrouter_base_url,
        api_key=settings.openrouter_api_key.get_secret_value(),
        response_format="mp3",
    )
