"""A1: the real agent through a real session. Only an offer that was heard in full is booked."""

import asyncio
from datetime import datetime
from typing import Any

import pytest

from receptionist.agent.context import CallContext
from receptionist.data import schema
from tests.agent.firm import Talk, check, find_will, new_caller, use
from tests.voice.fakes import Call, call

OFFER = "I have one o'clock today. Does that work?"
AGAIN = "Sorry, one o'clock today. Does that work?"
ONE = datetime(2026, 11, 2, 13)


def bookings(talk: Talk) -> list[datetime]:
    return [row["start"] for row in talk.rows(schema.bookings)]


async def offered(talk: Talk, c: Call) -> None:
    """The offer is found, spoken, and begins to play."""
    talk.model.script = [new_caller(), check("Rita Abernathy"), find_will(), OFFER]
    await c.say("I'm Quillon Xavierby, I'd like a will")
    await c.until(lambda: c.context.spoken == OFFER)
    await c.until_state("speaking")


async def answer(talk: Talk, c: Call, *script: Any, text: str = "Yes") -> None:
    talk.model.script = list(script)
    turns = len(talk.model.requests)
    await c.say(text)
    await c.until(lambda: len(talk.model.requests) > turns)


async def booked_after_hearing(talk: Talk) -> None:
    async with call(talk.graph, firm=talk.firm, reply_seconds=0.5) as c:
        await offered(talk, c)
        await c.until_state("listening")
        await answer(talk, c, use("book", option_id="opt-1"))
        await c.until(lambda: talk.outcome is not None)
    assert bookings(talk) == [ONE]
    assert talk.outcome == ("book", "suitable_lawyer")


async def talked_over_then_heard(talk: Talk) -> None:
    async with call(talk.graph, firm=talk.firm, reply_seconds=3.0) as c:
        await offered(talk, c)
        await asyncio.sleep(0.3)
        # Talked over with the word that would book it.
        talk.model.script = [use("book", option_id="opt-1"), AGAIN]
        await c.vad.speak(0.8, stop=False)
        c.stt.final("Yes")
        await c.vad.stop_speaking()
        await c.until(lambda: c.context.spoken == AGAIN or talk.outcome is not None)
        assert bookings(talk) == []
        assert talk.outcome is None
        # Now heard in full.
        await c.until_state("speaking")
        await c.until_state("listening")
        await answer(talk, c, use("book", option_id="opt-1"))
        await c.until(lambda: talk.outcome is not None)
    assert bookings(talk) == [ONE]
    assert talk.outcome == ("book", "suitable_lawyer")


async def test_an_offer_that_was_heard_is_booked(talk: Talk) -> None:
    await booked_after_hearing(talk)


async def test_an_offer_talked_over_is_offered_again_then_booked_once(talk: Talk) -> None:
    await talked_over_then_heard(talk)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: every reply is heard")
async def test_mutant_every_reply_counts_as_heard(
    talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    def speak(self: CallContext, text: str) -> None:
        self.spoken, self.heard = text, True

    monkeypatch.setattr(CallContext, "speak", speak)
    await talked_over_then_heard(talk)
