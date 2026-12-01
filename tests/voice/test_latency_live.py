"""A10: end of caller speech to first audio, with the real providers, per effort.

Passes when enough turns were measured. The numbers are the result: a miss follows spec 3.3.
Excludes WebRTC and browser playout.
"""

import array
import asyncio
import functools
import statistics
import subprocess
import time
import wave
from pathlib import Path
from typing import Any

import pytest
from langchain_core.tools import BaseTool, StructuredTool
from langgraph.checkpoint.memory import InMemorySaver
from livekit import rtc
from livekit.agents import inference, llm, utils

from receptionist.agent.context import CallContext
from receptionist.agent.model import build_model
from receptionist.agent.stub import StubStore, build_stub_agent, build_tools
from receptionist.settings import Effort, get_settings
from receptionist.voice.providers import build_stt, build_tts
from receptionist.voice.session import ReceptionistAgent, build_session
from tests.voice.fakes import RATE, Microphone, Speaker

pytestmark = pytest.mark.live

TARGET_S = 2.5
TALK = (
    "Can you hear me?",
    "What are your opening hours?",
    "Do you handle family law?",
    "Is your office in Toronto?",
    "Can I speak to somebody today?",
    "Do I need an appointment?",
    "How long does a first meeting take?",
    "Can I call back tomorrow morning?",
    "Do you also work by video?",
    "Should I bring any documents?",
    "Thank you, that is helpful.",
)
TOOL_TALK = ("Please look up my file.", "Can you look up my file once more?")
STAGES = (
    "transcription_delay",
    "end_of_turn_delay",
    "llm_node_ttft",
    "tts_node_ttfb",
    "e2e_latency",
)


def speech(text: str, path: Path) -> list[rtc.AudioFrame]:
    """`say` output as 20 ms frames, without the quiet tail that would hide real latency."""
    command = ["say", "-o", str(path), "--data-format", f"LEI16@{RATE}", text]
    subprocess.run(command, check=True, timeout=30)
    with wave.open(str(path)) as wav:
        pcm = array.array("h", wav.readframes(wav.getnframes()))
    end = max(i for i, sample in enumerate(pcm) if abs(sample) > 300) + 1
    step = RATE // 50
    chunks = (pcm[i : i + step].tobytes().ljust(step * 2, b"\0") for i in range(0, end, step))
    return [rtc.AudioFrame(chunk, RATE, 1, step) for chunk in chunks]


def report(label: str, turns: list[dict[str, float]]) -> None:
    for stage in ("speech_to_audio", *STAGES):
        values = [t[stage] for t in turns if stage in t]
        if values:
            print(
                f"{label} {stage}: median={statistics.median(values):.2f}s "
                f"min={min(values):.2f} max={max(values):.2f} n={len(values)}"
            )


def count_calls(tool: BaseTool, ran: list[str]) -> None:
    assert isinstance(tool, StructuredTool)
    original = tool.coroutine
    assert original is not None

    @functools.wraps(original)
    async def counted(*args: Any, **kwargs: Any) -> Any:
        ran.append(tool.name)
        return await original(*args, **kwargs)

    tool.coroutine = counted


async def quiet(session: object, speaker: Speaker, seconds: float = 40) -> None:
    async with asyncio.timeout(seconds):
        while session.agent_state != "listening" or speaker._open:  # type: ignore[attr-defined]  # noqa: ASYNC110
            await asyncio.sleep(0.02)


@pytest.mark.parametrize("effort", ["low", "none"])
async def test_latency(effort: Effort, tmp_path: Path) -> None:
    settings = get_settings()
    frames = {t: speech(t, tmp_path / f"{i}.wav") for i, t in enumerate((*TALK, *TOOL_TALK))}
    context = CallContext(call_id="latency")
    model = build_model(settings, effort)
    store = StubStore()
    tools = build_tools(store)
    ran: list[str] = []
    for tool in tools:
        count_calls(tool, ran)
    graph = build_stub_agent(model, store, InMemorySaver(), tools=tools)
    turns: dict[bool, list[dict[str, float]]] = {False: [], True: []}

    async with utils.http_context.open():
        stt, tts = build_stt(settings), build_tts(settings)
        session = build_session(graph, context, stt=stt, tts=tts, vad=inference.VAD(model="silero"))
        microphone, speaker = Microphone(), Speaker()
        session.input.audio, session.output.audio = microphone, speaker
        metrics: dict[str, float] = {}

        def on_item(event: object) -> None:
            item = event.item  # type: ignore[attr-defined]
            if isinstance(item, llm.ChatMessage):
                print(f"  {item.role}: {item.text_content}")
                metrics.update({k: v for k, v in item.metrics.items() if k in STAGES})

        session.on("conversation_item_added", on_item)
        await session.start(ReceptionistAgent(settings), record=False)
        try:
            for text in (*TALK, *TOOL_TALK):
                await asyncio.sleep(0.5)
                metrics.clear()
                ran.clear()
                replies = len(speaker.first_frame_at)
                for frame in frames[text]:
                    microphone.queue.put_nowait(frame)
                while not microphone.queue.empty():  # noqa: ASYNC110
                    await asyncio.sleep(0.005)
                ended = time.time()
                try:
                    async with asyncio.timeout(30):
                        while len(speaker.first_frame_at) == replies:  # noqa: ASYNC110
                            await asyncio.sleep(0.005)
                except TimeoutError:
                    print(f"  no reply to {text!r}")
                    continue
                waited = speaker.first_frame_at[replies] - ended
                await quiet(session, speaker)
                # By what ran, not by what was asked: the model may call a tool on any line.
                turns[bool(ran)].append({"speech_to_audio": waited, **metrics})
        finally:
            await session.aclose()
            await tts.aclose()
            await stt.aclose()

    print(f"\neffort={effort} model={settings.llm_model} target={TARGET_S}s")
    report("talk", turns[False])
    report("tool", turns[True])
    assert len(turns[False]) >= 10
    assert turns[True], "no turn used a tool, so tool turns were not measured"
