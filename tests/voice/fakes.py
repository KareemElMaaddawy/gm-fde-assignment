"""Speech parts driven by the test, around a real AgentSession built by `build_session`."""

import asyncio
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

from livekit import rtc
from livekit.agents import DEFAULT_API_CONNECT_OPTIONS, AgentSession, stt, tts, vad
from livekit.agents.types import NOT_GIVEN
from livekit.agents.voice import io

from receptionist.agent.context import CallContext
from receptionist.agent.firm import Firm
from receptionist.settings import Settings
from receptionist.voice.session import AWAY_S, ReceptionistAgent, build_session
from receptionist.voice.worker import VoiceCall, build_call

RATE = 24_000
FRAME_MS = 20


def silence(ms: int = FRAME_MS, rate: int = RATE) -> rtc.AudioFrame:
    samples = rate * ms // 1000
    return rtc.AudioFrame(b"\0\0" * samples, rate, 1, samples)


class FakeVAD(vad.VAD):
    """Emits what the test sends. Ignores the audio."""

    def __init__(self) -> None:
        super().__init__(capabilities=vad.VADCapabilities(update_interval=0.032))
        self.streams: list[FakeVADStream] = []

    def stream(self) -> "FakeVADStream":
        stream = FakeVADStream(self)
        self.streams.append(stream)
        return stream

    def _send(self, kind: vad.VADEventType, **values: Any) -> None:
        fields: dict[str, Any] = {"speech_duration": 0.0, "silence_duration": 0.0, **values}
        event = vad.VADEvent(type=kind, samples_index=0, timestamp=time.time(), **fields)
        for stream in self.streams:
            stream.send(event)

    async def speak(self, seconds: float, *, stop: bool = True) -> None:
        """The caller makes sound for a while, at the rate the real VAD reports it."""
        self._send(vad.VADEventType.START_OF_SPEECH, speaking=True, speech_duration=0.05)
        started = time.perf_counter()
        while (spoken := time.perf_counter() - started) < seconds:
            self._send(
                vad.VADEventType.INFERENCE_DONE,
                speaking=True,
                speech_duration=spoken,
                raw_accumulated_speech=spoken,
            )
            await asyncio.sleep(0.032)
        if stop:
            await self.stop_speaking()

    async def stop_speaking(self) -> None:
        self._send(
            vad.VADEventType.INFERENCE_DONE, silence_duration=0.3, raw_accumulated_silence=0.3
        )
        self._send(vad.VADEventType.END_OF_SPEECH, silence_duration=0.3)


class FakeVADStream(vad.VADStream):
    async def _main_task(self) -> None:
        async for _ in self._input_ch:
            pass

    def send(self, event: vad.VADEvent) -> None:
        if not self._event_ch.closed:
            self._event_ch.send_nowait(event)


class FakeSTT(stt.STT):
    def __init__(self) -> None:
        super().__init__(capabilities=stt.STTCapabilities(streaming=True, interim_results=True))
        self.streams: list[FakeSTTStream] = []

    async def _recognize_impl(self, *args: Any, **kwargs: Any) -> stt.SpeechEvent:
        raise NotImplementedError

    def stream(self, *, language: Any = NOT_GIVEN, conn_options: Any = None) -> "FakeSTTStream":
        stream = FakeSTTStream(stt=self, conn_options=DEFAULT_API_CONNECT_OPTIONS)
        self.streams.append(stream)
        return stream

    def final(self, text: str) -> None:
        event = stt.SpeechEvent(
            type=stt.SpeechEventType.FINAL_TRANSCRIPT,
            alternatives=[stt.SpeechData(language="en", text=text, confidence=1.0)],  # type: ignore[arg-type]
        )
        for stream in self.streams:
            stream.send(event)


class FakeSTTStream(stt.RecognizeStream):
    async def _run(self) -> None:
        async for _ in self._input_ch:
            pass

    def send(self, event: stt.SpeechEvent) -> None:
        if not self._event_ch.closed:
            self._event_ch.send_nowait(event)


class FakeTTS(tts.TTS):
    """Silent audio whose length the test chooses. `ready` can hold back the first byte."""

    def __init__(self, seconds: float) -> None:
        super().__init__(
            capabilities=tts.TTSCapabilities(streaming=False), sample_rate=RATE, num_channels=1
        )
        self.seconds = seconds
        self.ready = asyncio.Event()
        self.ready.set()
        self.requested = asyncio.Event()

    def synthesize(self, text: str, *, conn_options: Any = None) -> "FakeSpeech":
        self.requested.set()
        return FakeSpeech(tts=self, input_text=text, conn_options=DEFAULT_API_CONNECT_OPTIONS)


class FakeSpeech(tts.ChunkedStream):
    async def _run(self, output_emitter: tts.AudioEmitter) -> None:
        fake = self._tts
        assert isinstance(fake, FakeTTS)
        await fake.ready.wait()
        output_emitter.initialize(
            request_id="fake", sample_rate=RATE, num_channels=1, mime_type="audio/pcm"
        )
        output_emitter.push(bytes(silence(int(fake.seconds * 1000)).data))
        output_emitter.flush()


class Microphone(io.AudioInput):
    """Frames in real time: what the test queued, otherwise silence."""

    def __init__(self) -> None:
        super().__init__(label="microphone")
        self.queue: asyncio.Queue[rtc.AudioFrame] = asyncio.Queue()
        self._next = time.perf_counter()

    async def __anext__(self) -> rtc.AudioFrame:
        self._next += FRAME_MS / 1000
        await asyncio.sleep(max(0.0, self._next - time.perf_counter()))
        return silence() if self.queue.empty() else self.queue.get_nowait()


class Speaker(io.AudioOutput):
    """Plays in real time, and can pause, like the room output."""

    def __init__(self) -> None:
        super().__init__(
            label="speaker",
            capabilities=io.AudioOutputCapabilities(pause=True),
            sample_rate=RATE,
        )
        self.first_frame_at: list[float] = []
        self._pending = 0.0
        self._played = 0.0
        self._flushed = False
        self._open = False
        self._paused = False
        self._task: asyncio.Task[None] | None = None

    async def capture_frame(self, frame: rtc.AudioFrame) -> None:
        await super().capture_frame(frame)
        if not self._open:
            self._open, self._flushed = True, False
            self._pending = self._played = 0.0
            self.first_frame_at.append(time.time())
            self.on_playback_started(created_at=time.time())
            self._task = asyncio.create_task(self._play())
        self._pending += frame.duration

    async def _play(self) -> None:
        step = 0.01
        while not (self._flushed and self._played >= self._pending):
            await asyncio.sleep(step)
            if not self._paused:
                self._played = min(self._played + step, self._pending)
        self._finish(interrupted=False)

    def _finish(self, *, interrupted: bool) -> None:
        self._open = False
        self.on_playback_finished(playback_position=self._played, interrupted=interrupted)

    def flush(self) -> None:
        super().flush()
        self._flushed = True

    def clear_buffer(self) -> None:
        if self._open and self._task:
            self._task.cancel()
            self._finish(interrupted=True)

    def pause(self) -> None:
        self._paused = True

    def resume(self) -> None:
        self._paused = False


class Call:
    def __init__(self, session: AgentSession[None], context: CallContext, **parts: Any) -> None:
        self.session = session
        self.context = context
        self.vad: FakeVAD = parts["vad"]
        self.stt: FakeSTT = parts["stt"]
        self.tts: FakeTTS = parts["tts"]
        self.speaker: Speaker = parts["speaker"]
        self.watch: Any = parts["watch"]

    async def say(self, text: str) -> None:
        await self.vad.speak(0.2, stop=False)
        self.stt.final(text)
        await asyncio.sleep(0.05)
        await self.vad.stop_speaking()

    async def until(self, condition: Callable[[], bool], seconds: float = 10) -> None:
        async with asyncio.timeout(seconds):
            while not condition():  # noqa: ASYNC110 - conditions read LiveKit state, no event exists
                await asyncio.sleep(0.01)

    async def until_state(self, state: str) -> None:
        await self.until(lambda: self.session.agent_state == state)


@asynccontextmanager
async def call(
    graph: Any,
    *,
    reply_seconds: float = 0.5,
    firm: Firm | None = None,
    away_s: float = AWAY_S,
    greeting: bool = False,
) -> AsyncIterator[Call]:
    """With a firm, the call is built as the worker builds it. Without, the session alone."""
    context = CallContext(call_id="call-1")
    parts: dict[str, Any] = {
        "vad": FakeVAD(),
        "stt": FakeSTT(),
        "tts": FakeTTS(reply_seconds),
        "speaker": Speaker(),
    }
    speech = {"stt": parts["stt"], "tts": parts["tts"], "vad": parts["vad"]}
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        openrouter_api_key="test",  # type: ignore[arg-type]
        openai_api_key="test",  # type: ignore[arg-type]
    )
    voice: VoiceCall | None = None
    if firm:
        voice = build_call(graph, firm, context, settings, **speech, away_s=away_s)
        session, agent = voice.session, voice.agent
    else:
        session = build_session(graph, context, **speech, away_s=away_s)
        agent = ReceptionistAgent(settings)
    session.input.audio = Microphone()
    session.output.audio = parts["speaker"]
    await session.start(agent, record=False)
    if voice and greeting:
        voice.greet()
    try:
        yield Call(session, context, **parts, watch=voice and voice.watch)
    finally:
        await session.aclose()
        if voice:
            await voice.recorder.done()
