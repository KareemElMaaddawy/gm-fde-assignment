"""A run that is too slow never reaches `Speak`. Whoever is in danger must still hear 911."""

import asyncio
from collections.abc import AsyncGenerator
from typing import Any

import pytest
from sqlalchemy import Engine

from receptionist.agent.context import CallContext
from receptionist.agent.lines import DANGER_LINE, TECHNICAL_LINE
from receptionist.data.repositories import Repository
from receptionist.voice.record import Recorder
from receptionist.voice.session import with_backstop
from tests.agent.fakes import ScriptedModel
from tests.agent.firm import Talk, use

HANG = "hang"
EMERGENCY = use("go_to", stage="emergency_resources")


def hand(reason: str) -> Any:
    return use("handover", reason=reason)


@pytest.fixture
def talk(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Talk:
    answer = ScriptedModel._agenerate

    async def hangs(self: ScriptedModel, *args: Any, **kwargs: Any) -> Any:
        if self.script[0] == HANG:
            await asyncio.sleep(60)
        return await answer(self, *args, **kwargs)

    monkeypatch.setattr(ScriptedModel, "_agenerate", hangs)
    return Talk(engine, limit_s=0.5)


async def test_a_timeout_after_a_danger_handover_says_911(talk: Talk) -> None:
    assert await talk.say("He is outside", EMERGENCY, hand("danger"), HANG) == DANGER_LINE
    assert talk.outcome == ("handover", "danger")


async def test_a_later_timeout_on_that_call_says_911_again(talk: Talk) -> None:
    await talk.say("He is outside", EMERGENCY, hand("danger"), "Hang up and call 911 now.")
    assert await talk.say("Hello?", HANG) == DANGER_LINE


async def test_a_timeout_after_another_handover_does_not(talk: Talk) -> None:
    assert await talk.say("A person", hand("asked_for_person"), HANG) == TECHNICAL_LINE


async def test_a_handover_that_was_not_saved_promises_no_receptionist(
    talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(*args: Any) -> None:
        raise RuntimeError("database down")

    monkeypatch.setattr(Repository, "hand_over", down)
    assert await talk.say("He is outside", EMERGENCY, hand("danger"), HANG) == TECHNICAL_LINE
    assert not talk.context.danger


@pytest.mark.parametrize(("danger", "line"), [(True, DANGER_LINE), (False, TECHNICAL_LINE)])
async def test_the_voice_backstop_says_the_same(talk: Talk, danger: bool, line: str) -> None:
    async def silent() -> AsyncGenerator[str]:
        await asyncio.sleep(60)
        yield "never"

    recorder = Recorder(talk.firm, CallContext("call", danger=danger))
    assert [chunk async for chunk in with_backstop(silent(), 0.05, recorder)] == [line]
    await recorder.done()
    assert talk.events == [("spoken", {"text": line})]
