"""A2: the caller says nothing. Asked once, then handed over. Written before `silence.py`."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from livekit.agents import AgentSession

from receptionist.agent import writes
from receptionist.agent.lines import HANDOVER_LINE, REDIRECT_LINE, STILL_THERE
from receptionist.data.repositories import Repository
from receptionist.domain.model import Reason
from receptionist.voice import session as voice_session
from receptionist.voice.silence import SilenceWatch
from tests.agent.firm import Talk, check, find_will, new_caller, use
from tests.voice.fakes import Call, call

AWAY_S = 0.6
OFFER = "I have one o'clock today. Does that work?"


@pytest.fixture(autouse=True)
def short_endpointing(monkeypatch: pytest.MonkeyPatch) -> None:
    """The caller's pause must end a turn before it counts as silence."""
    real = voice_session.turn_handling

    def short() -> Any:
        return {**real(), "endpointing": {"min_delay": 0.1, "max_delay": 0.2}}

    monkeypatch.setattr(voice_session, "turn_handling", short)


@asynccontextmanager
async def silent(talk: Talk, *, reply_seconds: float = 0.2, **more: Any) -> AsyncIterator[Call]:
    async with call(
        talk.graph, firm=talk.firm, reply_seconds=reply_seconds, away_s=AWAY_S, **more
    ) as c:
        yield c


def spoken(talk: Talk) -> list[str]:
    return [data["text"] for kind, data in talk.events if kind == "spoken"]


async def quiet(seconds: float) -> None:
    await asyncio.sleep(seconds)


async def met(c: Call, condition: Any, seconds: float = 6) -> bool:
    """Waits without failing, so a mutant fails on an assertion and not on a timeout."""
    try:
        await c.until(condition, seconds)
    except TimeoutError:
        return False
    return True


async def asked_then_handed_over(talk: Talk) -> None:
    async with silent(talk) as c:
        assert await met(c, lambda: HANDOVER_LINE in spoken(talk), 5)
        assert spoken(talk) == [STILL_THERE, HANDOVER_LINE]
        assert talk.outcome == ("handover", "silence")
        await quiet(AWAY_S * 3)
        assert spoken(talk) == [STILL_THERE, HANDOVER_LINE]


async def test_asked_once_then_handed_over(talk: Talk) -> None:
    await asked_then_handed_over(talk)


async def test_the_neutral_line_is_the_outcome_line_and_heard(talk: Talk) -> None:
    """So the next turn closes, instead of handing over again."""
    async with silent(talk) as c:
        assert await met(c, lambda: c.context.heard and c.context.spoken == HANDOVER_LINE)


async def answered_in_between(talk: Talk) -> None:
    talk.model.script = ["Of course. Go on.", "Extra.", "Extra."]
    async with silent(talk) as c:
        assert await met(c, lambda: spoken(talk) == [STILL_THERE])
        await c.until_state("listening")
        await c.say("Yes, sorry")
        assert await met(c, lambda: "Of course. Go on." in spoken(talk))
        assert await met(c, lambda: len(spoken(talk)) == 3)
        assert spoken(talk) == [STILL_THERE, "Of course. Go on.", STILL_THERE]
        assert talk.outcome is None


async def test_a_caller_who_answers_is_asked_again(talk: Talk) -> None:
    await answered_in_between(talk)


async def test_a_noise_without_words_does_not_count_as_an_answer(talk: Talk) -> None:
    async with silent(talk) as c:
        assert await met(c, lambda: spoken(talk) == [STILL_THERE])
        assert await met(c, lambda: c.session.agent_state == "listening")
        await c.vad.speak(0.2)
        assert await met(c, lambda: len(spoken(talk)) == 2)
        assert spoken(talk)[1] == HANDOVER_LINE
        assert talk.outcome == ("handover", "silence")


async def over_already(talk: Talk) -> None:
    talk.repository.redirect("call-1", talk.firm.now)
    async with silent(talk):
        await quiet(AWAY_S * 4)
        assert spoken(talk) == []
        assert talk.outcome == ("redirect", "not_handled")
        assert talk.repository.count_events("call-1", "spoken") == 0


async def test_a_call_with_an_outcome_hears_nothing(talk: Talk) -> None:
    await over_already(talk)


async def test_nothing_is_asked_while_a_tool_runs(
    talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = asyncio.Event()
    real = writes.in_thread

    async def slow(function: Any, *args: Any) -> Any:
        if function.__name__ == "client_records":
            started.set()
            await asyncio.sleep(AWAY_S * 3)
        return await real(function, *args)

    monkeypatch.setattr(writes, "in_thread", slow)
    talk.model.script = [new_caller(), "Who else is involved?"]
    async with silent(talk) as c:
        await c.say("I'm Quillon Xavierby")
        async with asyncio.timeout(5):
            await started.wait()
        await quiet(AWAY_S * 2)
        assert spoken(talk) == []
        assert await met(c, lambda: spoken(talk) == ["Who else is involved?"])


async def test_an_outcome_written_just_before_keeps_its_own_line(
    talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = Repository.hand_over

    def late(self: Repository, call_id: str, reason: Reason, *rest: Any) -> Any:
        self.redirect(call_id, talk.firm.now)
        return real(self, call_id, reason, *rest)

    monkeypatch.setattr(Repository, "hand_over", late)
    async with silent(talk) as c:
        assert await met(c, lambda: len(spoken(talk)) == 2)
        assert spoken(talk) == [STILL_THERE, REDIRECT_LINE]
        assert talk.outcome == ("redirect", "not_handled")


async def test_the_handover_survives_a_cancelled_watch(
    talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The write is shielded: ending the session in the middle of it does not lose it."""
    real, started = writes.in_thread, asyncio.Event()

    async def slow(function: Any, *args: Any) -> Any:
        if function.__name__ == "hand_over":
            started.set()
            await asyncio.sleep(0.3)
        return await real(function, *args)

    monkeypatch.setattr(writes, "in_thread", slow)
    async with silent(talk) as c:
        async with asyncio.timeout(6):
            await started.wait()
        for task in list(c.watch.tasks):
            task.cancel()
    await quiet(0.6)
    assert talk.outcome == ("handover", "silence")


async def test_the_question_does_not_mark_an_offer_as_heard(talk: Talk) -> None:
    talk.model.script = [new_caller(), check(), find_will(), OFFER]
    async with silent(talk, reply_seconds=1.5) as c:
        await c.say("I'm Quillon Xavierby, I'd like a will")
        assert await met(c, lambda: c.context.spoken == OFFER)
        await c.until_state("speaking")
        # Talked over by a noise that becomes words, so the offer is cut off.
        talk.model.script = ["Pardon?"]
        c.session.interrupt()
        await c.until_state("listening")
        assert not c.context.heard
        assert await met(c, lambda: STILL_THERE in spoken(talk))
        await c.until_state("speaking")
        await c.until_state("listening")
        assert c.context.spoken == OFFER
        assert not c.context.heard
        talk.model.script = [use("book", option_id="opt-1"), OFFER]
        await c.say("Yes")
        assert await met(c, lambda: spoken(talk).count(OFFER) == 2)
        assert talk.outcome is None


# Mutants.


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: no reset_away_timer")
async def test_mutant_the_timer_is_not_restarted(
    talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(AgentSession, "reset_away_timer", lambda self: None)
    await asked_then_handed_over(talk)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: count never reset")
async def test_mutant_the_count_is_never_reset(talk: Talk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(SilenceWatch, "on_item", lambda self, event: None)
    await answered_in_between(talk)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: outcome ignored")
async def test_mutant_the_outcome_is_ignored(talk: Talk, monkeypatch: pytest.MonkeyPatch) -> None:
    async def never(self: SilenceWatch) -> bool:
        return False

    monkeypatch.setattr(SilenceWatch, "over", never)
    await over_already(talk)
