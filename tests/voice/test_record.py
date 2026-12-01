"""A3: everything the caller was told is recorded exactly once, and whether they heard it."""

import asyncio
from typing import Any

import pytest

from receptionist.agent import writes
from receptionist.agent.context import CallContext
from receptionist.agent.lines import GREETING, HANDOVER_LINE, STILL_THERE, TECHNICAL_LINE
from receptionist.data.repositories import Repository
from receptionist.voice import session as voice_session
from receptionist.voice.record import Recorder
from tests.agent.firm import Talk
from tests.voice.fakes import call

REPLY = "How can I help?"
AWAY_S = 0.6


@pytest.fixture(autouse=True)
def short_endpointing(monkeypatch: pytest.MonkeyPatch) -> None:
    real = voice_session.turn_handling

    def short() -> Any:
        return {**real(), "endpointing": {"min_delay": 0.1, "max_delay": 0.2}}

    monkeypatch.setattr(voice_session, "turn_handling", short)


def spoken(talk: Talk) -> list[str]:
    return [data["text"] for kind, data in talk.events if kind == "spoken"]


def played(talk: Talk) -> list[dict[str, Any]]:
    return [data for kind, data in talk.events if kind == "played"]


async def test_the_greeting_is_spoken_once(talk: Talk) -> None:
    async with call(talk.graph, firm=talk.firm, greeting=True, reply_seconds=0.2) as c:
        await c.until(lambda: len(played(talk)) == 1)
    assert [kind for kind, _ in talk.events] == ["stage", "spoken", "played"]
    assert talk.events[0] == ("stage", {"from": None, "to": "greeting"})
    assert spoken(talk) == [GREETING]
    assert played(talk)[0]["in_full"] is True


async def test_silence_lines_are_spoken_once_each(talk: Talk) -> None:
    async with call(talk.graph, firm=talk.firm, away_s=AWAY_S, reply_seconds=0.2) as c:
        await c.until(lambda: len(played(talk)) == 2, 8)
    assert spoken(talk) == [STILL_THERE, HANDOVER_LINE]


async def technical_line(talk: Talk, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """A run that raises outside the agent's own middleware, so only the backstop can speak."""

    def broken(self: Any, *args: Any) -> Any:
        raise RuntimeError("no outcome")

    async with call(talk.graph, firm=talk.firm, reply_seconds=0.2) as c:
        monkeypatch.setattr(Repository, "outcome", broken)
        await c.say("Hello")
        await c.until(lambda: len(c.speaker.first_frame_at) == 1)
        await c.until_state("listening")
    return spoken(talk)


async def test_the_technical_line_is_spoken_once(
    talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert await technical_line(talk, monkeypatch) == [TECHNICAL_LINE]


async def test_the_guards_own_technical_line_is_not_logged_twice(talk: Talk) -> None:
    """The model fails, and the middleware speaks the line through the guard."""
    talk.model.script = [RuntimeError("a"), RuntimeError("b")]
    async with call(talk.graph, firm=talk.firm, reply_seconds=0.2) as c:
        await c.say("Hello")
        await c.until(lambda: len(played(talk)) == 1)
    assert spoken(talk) == [TECHNICAL_LINE]


async def test_a_guarded_reply_is_not_logged_twice(talk: Talk) -> None:
    talk.model.script = [REPLY]
    async with call(talk.graph, firm=talk.firm, reply_seconds=0.2) as c:
        await c.say("Hello")
        await c.until(lambda: len(played(talk)) == 1)
    assert spoken(talk) == [REPLY]
    assert played(talk)[0]["in_full"] is True
    assert played(talk)[0]["latency"] > 0


async def test_a_reply_that_was_cut_off_was_not_played_in_full(talk: Talk) -> None:
    talk.model.script = [REPLY, "Go on."]
    async with call(talk.graph, firm=talk.firm, reply_seconds=3.0) as c:
        await c.say("Hello")
        await c.until_state("speaking")
        await asyncio.sleep(0.2)
        await c.vad.speak(0.8, stop=False)
        c.stt.final("Wait")
        await c.vad.stop_speaking()
        await c.until(lambda: len(played(talk)) == 1)
    assert played(talk)[0]["in_full"] is False
    assert spoken(talk)[0] == REPLY


async def test_writes_land_in_order_even_if_the_first_is_slow(
    talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = writes.in_thread

    async def in_thread(function: Any, *args: Any) -> Any:
        if "spoken" in args:
            await asyncio.sleep(0.2)
        return await real(function, *args)

    monkeypatch.setattr(writes, "in_thread", in_thread)
    recorder = Recorder(talk.firm, CallContext("call-1"))
    recorder.spoken("First.")
    recorder.played(True, 1.23456)
    await recorder.done()
    assert talk.events == [
        ("spoken", {"text": "First."}),
        ("played", {"in_full": True, "latency": 1.235}),
    ]


async def test_a_write_outlives_its_caller(talk: Talk, monkeypatch: pytest.MonkeyPatch) -> None:
    real, started = writes.in_thread, asyncio.Event()

    async def in_thread(function: Any, *args: Any) -> Any:
        started.set()
        await asyncio.sleep(0.2)
        return await real(function, *args)

    monkeypatch.setattr(writes, "in_thread", in_thread)
    recorder = Recorder(talk.firm, CallContext("call-1"))

    async def caller() -> None:
        recorder.spoken("First.")
        await asyncio.sleep(10)

    task = asyncio.create_task(caller())
    await started.wait()
    task.cancel()
    await recorder.done()
    assert talk.events == [("spoken", {"text": "First."})]


async def test_a_failed_write_does_not_stop_the_next(
    talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    real, failed = writes.in_thread, []

    async def in_thread(function: Any, *args: Any) -> Any:
        if not failed:
            failed.append(1)
            raise RuntimeError("disk")
        return await real(function, *args)

    monkeypatch.setattr(writes, "in_thread", in_thread)
    recorder = Recorder(talk.firm, CallContext("call-1"))
    recorder.spoken("Lost.")
    recorder.spoken("Kept.")
    await recorder.done()
    assert talk.events == [("spoken", {"text": "Kept."})]


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: the backstop does not log")
async def test_mutant_the_backstop_does_not_log(
    talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = voice_session.with_backstop
    monkeypatch.setattr(
        voice_session, "with_backstop", lambda chunks, limit_s, recorder: real(chunks, limit_s)
    )
    assert await technical_line(talk, monkeypatch) == [TECHNICAL_LINE]
