"""A5: when the next run starts, `heard` is true only if the last reply played in full."""

import asyncio
from typing import Any

import pytest
from langchain.agents.middleware import AgentMiddleware
from langgraph.checkpoint.memory import InMemorySaver

from receptionist.agent.context import CallContext
from receptionist.agent.stub import StubStore, build_middleware, build_stub_agent
from tests.agent.fakes import ScriptedModel
from tests.voice.fakes import Call, Speaker, call

OFFER = "I can offer you tomorrow at ten."


class HeardProbe(AgentMiddleware[Any, Any, Any]):
    """Records `heard` at the moment a run starts, which is when `book` would read it."""

    def __init__(self) -> None:
        super().__init__()
        self.seen: list[tuple[str | None, bool]] = []
        # Replies that had begun to play when each run started.
        self.played: list[int] = []
        self.speaker: Speaker | None = None

    async def abefore_agent(self, state: Any, runtime: Any) -> None:
        self.played.append(len(self.speaker.first_frame_at) if self.speaker else 0)
        self.seen.append((runtime.context.spoken, runtime.context.heard))


def offering_agent(probe: HeardProbe) -> Any:
    model = ScriptedModel(script=[OFFER, "Booked.", "Extra.", "Extra."])
    middleware = [probe, *build_middleware()]
    return build_stub_agent(model, StubStore(), InMemorySaver(), middleware=middleware)


async def answer_and_read(c: Call, probe: HeardProbe) -> tuple[str | None, bool]:
    """The caller answers; returns what the second run saw when it started."""
    await c.say("Yes")
    await c.until(lambda: len(probe.seen) >= 2)
    return probe.seen[1]


async def test_full_playout_is_heard() -> None:
    probe = HeardProbe()
    async with call(offering_agent(probe), reply_seconds=0.5) as c:
        await c.say("I need help")
        await c.until_state("speaking")
        await c.until_state("listening")
        assert await answer_and_read(c, probe) == (OFFER, True)


async def test_interrupted_mid_reply_is_not_heard() -> None:
    probe = HeardProbe()
    async with call(offering_agent(probe), reply_seconds=5.0) as c:
        await c.say("I need help")
        await c.until_state("speaking")
        await asyncio.sleep(0.3)
        await c.vad.speak(0.8, stop=False)
        c.stt.final("Wait, no")
        await c.vad.stop_speaking()
        await c.until(lambda: len(probe.seen) >= 2)
        assert probe.seen[1] == (OFFER, False)


async def test_cut_off_before_first_audio_is_not_heard() -> None:
    probe = HeardProbe()
    async with call(offering_agent(probe), reply_seconds=0.5) as c:
        probe.speaker = c.speaker
        c.tts.ready.clear()
        await c.say("I need help")
        await c.until(c.tts.requested.is_set)
        await c.until(lambda: c.context.spoken == OFFER)
        # No audio yet, and no message: a mark for "interrupted" would have nothing to mark.
        await c.vad.speak(0.8, stop=False)
        c.stt.final("Yes")
        await c.vad.stop_speaking()
        c.tts.ready.set()
        await c.until(lambda: len(probe.seen) >= 2)
        assert probe.seen[1] == (OFFER, False)
        # Read as the run started: afterwards its own reply begins to play.
        assert probe.played[1] == 0


async def test_cough_then_resumed_is_heard() -> None:
    probe = HeardProbe()
    async with call(offering_agent(probe), reply_seconds=2.0) as c:
        await c.say("I need help")
        await c.until_state("speaking")
        await asyncio.sleep(0.2)
        await c.vad.speak(0.8)
        assert c.session.agent_state != "speaking"
        # No transcript follows, so the reply resumes after the false interruption timeout.
        await c.until_state("speaking")
        await c.until_state("listening")
        assert await answer_and_read(c, probe) == (OFFER, True)


# A second offer. Nothing protected this in iteration 0: its tests make only one.

SECOND_OFFER = "Then I can offer you Thursday at two."


async def second_offer_cut_off_before_first_audio() -> tuple[str | None, bool]:
    """The first offer plays in full. The second is cut off before its first audio. Returns what
    the third run saw when it started."""
    probe = HeardProbe()
    model = ScriptedModel(script=[OFFER, SECOND_OFFER, "Extra.", "Extra."])
    middleware = [probe, *build_middleware()]
    graph = build_stub_agent(model, StubStore(), InMemorySaver(), middleware=middleware)
    async with call(graph, reply_seconds=0.5) as c:
        probe.speaker = c.speaker
        await c.say("I need help")
        await c.until_state("speaking")
        await c.until_state("listening")
        c.tts.ready.clear()
        c.tts.requested.clear()
        await c.say("Something else please")
        await c.until(c.tts.requested.is_set)
        await c.until(lambda: c.context.spoken == SECOND_OFFER)
        assert probe.seen[1] == (OFFER, True)
        await c.vad.speak(0.8, stop=False)
        c.stt.final("Yes")
        await c.vad.stop_speaking()
        c.tts.ready.set()
        await c.until(lambda: len(probe.seen) >= 3)
        # Only the first offer had begun to play.
        assert probe.played[2] == 1
        return probe.seen[2]


async def test_a_second_offer_cut_off_before_first_audio_is_not_heard() -> None:
    assert await second_offer_cut_off_before_first_audio() == (SECOND_OFFER, False)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: speak keeps `heard`")
async def test_mutant_speak_does_not_reset_heard(monkeypatch: pytest.MonkeyPatch) -> None:
    def speak(self: CallContext, text: str) -> None:
        self.spoken = text

    monkeypatch.setattr(CallContext, "speak", speak)
    assert await second_offer_cut_off_before_first_audio() == (SECOND_OFFER, False)
