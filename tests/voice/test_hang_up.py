"""S8: after the goodbye has played, the agent hangs up. Never before, and never in danger."""

import asyncio
from collections.abc import Callable
from typing import Any

import pytest

from receptionist.voice import session as voice_session
from tests.agent.firm import Talk, use
from tests.voice.fakes import Call, call

END = use("go_to", stage="end")
GOODBYE = "Goodbye then."


@pytest.fixture(autouse=True)
def short_endpointing(monkeypatch: pytest.MonkeyPatch) -> None:
    real = voice_session.turn_handling

    def short() -> Any:
        return {**real(), "endpointing": {"min_delay": 0.1, "max_delay": 0.2}}

    monkeypatch.setattr(voice_session, "turn_handling", short)


def closed(c: Call) -> Callable[[], bool]:
    seen: list[Any] = []
    c.session.on("close", seen.append)
    return lambda: bool(seen)


async def stays(over: Callable[[], bool]) -> None:
    """Closing takes two seconds, so a check right away would miss a call that is ending."""
    await asyncio.sleep(3)
    assert not over()


async def test_the_agent_leaves_once_the_goodbye_has_played(talk: Talk) -> None:
    async with call(talk.graph, firm=talk.firm, reply_seconds=0.4) as c:
        over = closed(c)
        talk.model.script = [END, use("end_call"), GOODBYE]
        await c.say("Bye")
        await c.until_state("speaking")
        assert not over()
        await c.until(over)
        assert c.context.heard and c.context.spoken == GOODBYE


async def test_it_stays_without_end_call(talk: Talk) -> None:
    async with call(talk.graph, firm=talk.firm, reply_seconds=0.2) as c:
        over = closed(c)
        talk.model.script = [END, GOODBYE]
        await c.say("Bye")
        await c.until(lambda: c.context.heard)
        await stays(over)


async def test_it_stays_in_danger(talk: Talk) -> None:
    danger = use("handover", reason="danger")
    async with call(talk.graph, firm=talk.firm, reply_seconds=0.2) as c:
        over = closed(c)
        talk.model.script = [danger, END, use("end_call"), GOODBYE]
        await c.say("He is outside")
        await c.until(lambda: c.context.heard)
        assert c.context.hang_up
        await stays(over)


async def test_a_goodbye_that_is_talked_over_does_not_hang_up(talk: Talk) -> None:
    async with call(talk.graph, firm=talk.firm, reply_seconds=3.0) as c:
        over = closed(c)
        talk.model.script = [END, use("end_call"), GOODBYE, "Yes?"]
        await c.say("Bye")
        await c.until_state("speaking")
        await c.vad.speak(0.8, stop=False)
        c.stt.final("Wait")
        await c.vad.stop_speaking()
        await c.until(lambda: c.context.spoken == "Yes?")
        assert not over()
