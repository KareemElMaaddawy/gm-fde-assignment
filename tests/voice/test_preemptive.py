"""A11: a transcript that arrives while the caller still talks starts no tool."""

import asyncio

import pytest
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from livekit.agents.voice.turn import TurnHandlingOptions

from receptionist.agent.stub import StubStore, build_stub_agent
from receptionist.voice import session as voice_session
from tests.agent.fakes import ScriptedModel, call_tool
from tests.voice.fakes import call


async def started_early_and_late() -> tuple[bool, bool]:
    started = asyncio.Event()

    @tool
    async def lookup(topic: str) -> str:
        """Look up the caller's file."""
        started.set()
        return "found"

    model = ScriptedModel(script=[call_tool("lookup", topic="file"), "Done.", "Done."])
    graph = build_stub_agent(model, StubStore(), InMemorySaver(), tools=[lookup])
    async with call(graph) as c:
        await c.vad.speak(0.3, stop=False)
        c.stt.final("Look up my file")
        await c.vad.speak(1.0, stop=False)
        early = started.is_set()

        await c.vad.stop_speaking()
        try:
            async with asyncio.timeout(8):
                await started.wait()
        except TimeoutError:
            pass
        return early, started.is_set()


async def test_tool_waits_for_the_caller_to_finish() -> None:
    early, late = await started_early_and_late()

    assert not early
    assert late, "the tool must run once the caller stops, or the test proves nothing"


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: preemptive on")
async def test_mutant_preemptive_generation(monkeypatch: pytest.MonkeyPatch) -> None:
    real = voice_session.turn_handling()
    mutant: TurnHandlingOptions = {**real, "preemptive_generation": {"enabled": True}}
    monkeypatch.setattr(voice_session, "turn_handling", lambda: mutant)
    early, _ = await started_early_and_late()
    assert not early
