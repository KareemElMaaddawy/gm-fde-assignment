"""A9: ElevenLabs speech through OpenRouter and the LiveKit plugin."""

import array
import math
import time

import pytest

from receptionist.settings import get_settings
from receptionist.voice.providers import build_tts

pytestmark = pytest.mark.live


async def test_sarah_returns_audible_audio(capsys: pytest.CaptureFixture[str]) -> None:
    tts = build_tts(get_settings())
    seen: list[str] = []

    async def on_response(response: object) -> None:
        seen.append(response.headers.get("content-type", "?"))  # type: ignore[attr-defined]

    tts._client._client.event_hooks["response"].append(on_response)
    started, first = time.perf_counter(), 0.0
    samples = array.array("h")
    try:
        async with tts.synthesize("Hello, thanks for calling. How can I help you?") as stream:
            async for event in stream:
                first = first or time.perf_counter() - started
                samples.frombytes(bytes(event.frame.data))
    finally:
        await tts.aclose()

    rms = math.sqrt(sum(s * s for s in samples) / max(len(samples), 1))
    seconds = len(samples) / tts.sample_rate
    print(f"content_type={seen} first_audio={first:.2f}s audio={seconds:.2f}s rms={rms:.0f}")
    assert seconds > 1
    assert rms > 300
