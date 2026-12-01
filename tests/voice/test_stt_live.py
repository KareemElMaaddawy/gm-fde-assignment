"""A8: streaming transcription sends partial text before the final text."""

import asyncio
import subprocess
import wave
from pathlib import Path

import pytest
from livekit import rtc
from livekit.agents import stt as lk_stt
from livekit.agents import utils

from receptionist.settings import get_settings
from receptionist.voice.providers import build_stt

pytestmark = pytest.mark.live

RATE = 24_000


def spoken_frames(text: str, tmp: Path) -> list[rtc.AudioFrame]:
    """Speech from the macOS `say` command, as 20 ms frames with a second of silence after."""
    path = tmp / "speech.wav"
    subprocess.run(
        ["say", "-o", str(path), "--data-format", f"LEI16@{RATE}", text], check=True, timeout=30
    )
    with wave.open(str(path)) as wav:
        pcm = wav.readframes(wav.getnframes()) + b"\0" * RATE * 2
    step = RATE // 50 * 2
    chunks = (pcm[i : i + step].ljust(step, b"\0") for i in range(0, len(pcm), step))
    return [rtc.AudioFrame(c, RATE, 1, step // 2) for c in chunks]


async def test_partial_arrives_before_final(tmp_path: Path) -> None:
    frames = spoken_frames("Hello, I would like to speak with somebody about my lease.", tmp_path)
    order: list[lk_stt.SpeechEventType] = []
    async with utils.http_context.open():
        stt = build_stt(get_settings())
        async with stt.stream() as stream:

            async def feed() -> None:
                for frame in frames:
                    stream.push_frame(frame)
                    await asyncio.sleep(0.02)
                stream.end_input()

            feeder = asyncio.create_task(feed())
            async with asyncio.timeout(30):
                async for event in stream:
                    text = event.alternatives[0].text if event.alternatives else ""
                    print(event.type, repr(text))
                    order.append(event.type)
                    if event.type == lk_stt.SpeechEventType.FINAL_TRANSCRIPT:
                        break
            feeder.cancel()
        await stt.aclose()

    interim = lk_stt.SpeechEventType.INTERIM_TRANSCRIPT
    assert interim in order, order
    assert order.index(interim) < order.index(lk_stt.SpeechEventType.FINAL_TRANSCRIPT)
