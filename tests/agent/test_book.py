"""A6: only a slot that was offered and heard in full can be booked. Written before the tools."""

from datetime import datetime
from typing import Any

import pytest
from sqlalchemy import Engine

from receptionist.agent import guard, tools
from receptionist.agent.context import CallContext
from receptionist.data import schema
from tests.agent.firm import Talk, check, find_family, find_will, new_caller, use, zoe

OFFER = "I can offer you one o'clock today with Bruno Castellane. Would that work?"
SECOND_OFFER = "I can offer you two o'clock today instead. Would that work?"


async def offered(talk: Talk, reply: str = OFFER, *, heard: bool = True) -> str:
    """A new caller, cleared, and three slots found: 13:00, 13:30 and 14:00."""
    script = [new_caller(), check(), find_will(), reply]
    return await talk.say("I'm Quillon Xavierby, I'd like a will", *script, heard=heard)


def bookings(talk: Talk) -> list[datetime]:
    return [row["start"] for row in talk.rows(schema.bookings)]


async def book(talk: Talk, time: str, text: str = "Yes please") -> list[datetime]:
    await talk.say(text, use("book", option_id=talk.option(time)), "Shall we try again?")
    return bookings(talk)


ONE, HALF_PAST, TWO = (datetime(2026, 11, 2, h, m) for h, m in [(13, 0), (13, 30), (14, 0)])


async def test_an_offer_that_was_heard_is_booked(talk: Talk) -> None:
    assert await offered(talk) == OFFER
    assert await book(talk, "13:00") == [ONE]
    assert talk.outcome == ("book", "suitable_lawyer")


async def test_an_offer_that_was_not_heard_is_refused(talk: Talk) -> None:
    # Spoken, but the caller talked over it: the voice layer never marks it as heard.
    await offered(talk, heard=False)
    assert await book(talk, "13:00") == []
    assert talk.outcome is None


async def test_a_refused_book_gets_a_reply_and_the_call_goes_on(talk: Talk) -> None:
    await offered(talk, heard=False)
    reply = await talk.say("Yes", use("book", option_id=talk.option("13:00")), OFFER)
    assert reply == OFFER
    assert await book(talk, "13:00") == [ONE]


async def test_a_slot_that_was_not_said_is_refused(talk: Talk) -> None:
    await offered(talk)
    assert await book(talk, "13:30") == []
    assert await book(talk, "14:00") == []


async def test_a_slot_that_was_found_but_never_spoken_is_refused(talk: Talk) -> None:
    await offered(talk, "Let me see. What kind of will do you need?")
    assert await book(talk, "13:00") == []


async def test_not_in_the_same_run_as_it_was_found(talk: Talk) -> None:
    """The model finds a slot and books it before the caller has heard anything."""
    script = [new_caller(), check(), find_will()]

    async def book_first(text: str) -> None:
        await talk.say(text, *script, use("book", option_id="opt-1"), OFFER)

    await book_first("I'm Quillon Xavierby, I'd like a will")
    assert "opt-1" in talk.state["options"]
    assert bookings(talk) == []


async def test_not_in_a_run_that_searches_again_for_the_same_time(talk: Talk) -> None:
    await offered(talk)
    old = talk.option("13:00")
    await talk.say("Yes", find_will(), use("book", option_id=old), "Let me look again.")
    assert bookings(talk) == []
    assert old not in talk.state["options"]
    assert talk.state["heard"] == []


async def test_an_option_that_does_not_exist_is_refused(talk: Talk) -> None:
    await offered(talk)
    await talk.say("Yes", use("book", option_id="opt-99"), "Shall we try again?")
    assert bookings(talk) == []


@pytest.mark.parametrize(
    "words",
    [
        "Bruno Castellane is free at one o'clock.",
        "Bruno Castellane is free at 1:00 p.m. today.",
        "How about 1 PM with Bruno Castellane?",
        "I have 13:00 on Monday, November 2nd.",
        "Would one in the afternoon suit you?",
    ],
)
async def test_the_time_may_be_said_in_any_form(words: str, talk: Talk) -> None:
    assert await offered(talk, words) == words
    assert talk.state["offered"] == [talk.option("13:00")]
    assert await book(talk, "13:00") == [ONE]


async def test_noon_is_twelve_oclock(talk: Talk) -> None:
    # A client's own lawyer, who is busy until 12:00.
    script = [zoe(), check("Ivor Marlowe"), find_family(), "Rosalind Ferreira is free at noon."]
    said = "Zoe Marlowe, April 17 1980, about Ivor Marlowe"
    assert await talk.say(said, *script) == "Rosalind Ferreira is free at noon."
    assert await book(talk, "12:00") == [datetime(2026, 11, 2, 12)]


async def test_two_offers_in_one_reply_can_each_be_booked(talk: Talk) -> None:
    await offered(talk, "I have one o'clock or one thirty today. Which do you prefer?")
    assert await book(talk, "13:30", "The second one") == [HALF_PAST]


def test_two_days_that_share_a_time_need_their_day_said(talk: Talk) -> None:
    """4:30 on Thursday and 4:30 on Friday are different slots."""
    thursday, friday = "2026-11-12T16:30:00", "2026-11-13T16:30:00"
    options = {
        "opt-a": {"lawyer_id": "L007", "start": thursday, "reason": "suitable_lawyer"},
        "opt-b": {"lawyer_id": "L007", "start": friday, "reason": "suitable_lawyer"},
    }
    now = talk.firm.now
    assert guard.offered_by("I have 4:30 for you.", options, now) == []
    assert guard.offered_by("I have Thursday at 4:30.", options, now) == ["opt-a"]
    assert guard.offered_by("I have 4:30 on November 13.", options, now) == ["opt-b"]
    assert guard.offered_by("Thursday or Friday, both at 4:30.", options, now) == ["opt-a", "opt-b"]
    one = {"opt-a": options["opt-a"]}
    assert guard.offered_by("I have 4:30 for you.", one, now) == ["opt-a"]


async def test_an_offer_stays_bookable_while_they_talk_about_something_else(talk: Talk) -> None:
    await offered(talk)
    await talk.say("Will it take long?", "I don't have that. Shall I go ahead?")
    assert await book(talk, "13:00") == [ONE]


# The second offer.


async def test_the_second_offer_is_booked_when_heard(talk: Talk) -> None:
    await offered(talk)
    await talk.say("Too early", SECOND_OFFER)
    assert await book(talk, "14:00") == [TWO]


async def test_a_second_offer_that_was_not_heard_is_refused(talk: Talk) -> None:
    """The first offer was heard. That must not count for the second one, which was cut off
    before its first audio, so nothing ever marked it."""
    await offered(talk)
    await talk.say("Too early", SECOND_OFFER, heard=False)
    assert await book(talk, "14:00") == []
    assert talk.outcome is None


async def test_a_greeting_or_technical_line_never_marks_the_offer_as_heard(talk: Talk) -> None:
    await offered(talk, heard=False)
    talk.context.played_in_full("I'm sorry, I'm having a technical problem.")
    assert await book(talk, "13:00") == []


async def test_part_of_the_offer_is_not_the_offer(talk: Talk) -> None:
    await offered(talk, heard=False)
    talk.context.played_in_full(OFFER[: len(OFFER) // 2])
    assert await book(talk, "13:00") == []


# What is booked is what the row says.


async def test_a_taken_slot_is_not_booked_and_confirms_nothing(talk: Talk, engine: Engine) -> None:
    await offered(talk)
    other = talk.firm.repository.book(
        "another call", "L007", ONE, tools.Reason.SUITABLE_LAWYER, talk.firm.now
    )
    assert other is not None
    again = "I'm sorry, that time has gone. Shall I look again?"
    reply = await talk.say("Yes", use("book", option_id=talk.option("13:00")), again)
    assert reply == again
    assert "opt-1" not in talk.state["options"]
    assert [row["call_id"] for row in talk.rows(schema.bookings)] == ["another call"]
    assert talk.outcome is None


async def test_the_line_confirms_the_lawyer_and_the_time_in_the_row(talk: Talk) -> None:
    await offered(talk)
    reply = await talk.say("Yes", use("book", option_id=talk.option("13:00")))
    assert "Bruno Castellane" in reply
    assert "1:00 PM" in reply
    assert "Monday, November 2" in reply


# Mutants.


def speak_without_reset(self: CallContext, text: str) -> None:
    self.spoken = text


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: speak keeps `heard`")
async def test_mutant_speak_does_not_reset_heard(
    talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(CallContext, "speak", speak_without_reset)
    await test_a_second_offer_that_was_not_heard_is_refused(talk)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: option time not compared")
async def test_mutant_option_time_not_compared(talk: Talk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(guard, "offered_by", lambda text, options, now: list(options))
    await test_a_slot_that_was_not_said_is_refused(talk)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: heard from the same run")
async def test_mutant_heard_read_from_the_same_run(
    talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    def every_option(state: dict[str, Any]) -> list[str]:
        return list(state.get("options") or {})

    monkeypatch.setattr(tools, "heard_options", every_option)
    await test_not_in_the_same_run_as_it_was_found(talk)
