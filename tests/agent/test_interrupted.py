"""A7: an interruption cancels the run, possibly in the middle of a tool or a write."""

import asyncio
from collections.abc import Callable, Coroutine
from typing import Any

import pytest
from langchain_core.messages import AIMessage
from langchain_core.tools import tool
from sqlalchemy import Engine

from receptionist.agent import guard, middleware, tools, writes
from receptionist.agent.lines import GOODBYE, HANDOVER_LINE, REDIRECT_LINE, TECHNICAL_LINE
from receptionist.agent.repair import CANCELLED
from receptionist.agent.tools import build_tools
from receptionist.data import schema
from receptionist.data.repositories import Repository
from tests.agent.fakes import history_errors
from tests.agent.firm import (
    Talk,
    check,
    find_fired,
    find_will,
    new_caller,
    use,
    wrong_zoe,
    zoe,
)

OFFER = "I have one o'clock today. Does that work?"


class Slow:
    """Makes one database call slow, *before* it reaches its thread. A write that is already in a
    thread survives with no shield at all, so it would prove nothing."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.name = ""
        self.started = asyncio.Event()
        self._skip = 0
        real = writes.in_thread

        async def in_thread(call: Callable[..., Any], *args: Any) -> Any:
            if call.__name__ == self.name and self._matches(args):
                if self._skip:
                    self._skip -= 1
                else:
                    self.name = ""
                    self.started.set()
                    await asyncio.sleep(0.2)
            return await real(call, *args)

        monkeypatch.setattr(writes, "in_thread", in_thread)

    def _matches(self, args: tuple[Any, ...]) -> bool:
        return not self.kind or self.kind in args

    def down(self, name: str, kind: str = "", skip: int = 0) -> None:
        self.name, self.kind, self._skip = name, kind, skip
        self.started.clear()

    kind = ""


@pytest.fixture
def slow(monkeypatch: pytest.MonkeyPatch) -> Slow:
    return Slow(monkeypatch)


async def cut_off(talk: Talk, slow: Slow, text: str, *script: AIMessage | str) -> None:
    """The caller talks over the agent while the slow call runs. Nothing more is heard."""
    task = asyncio.create_task(talk.say(text, *script, heard=False))
    async with asyncio.timeout(5):
        await slow.started.wait()
    await asyncio.sleep(0.02)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert task.cancelled()


async def landed() -> None:
    """Long enough for a shielded write to finish."""
    await asyncio.sleep(0.4)


async def offered(talk: Talk) -> str:
    script = [new_caller(), check("Rita Abernathy"), find_will(), OFFER]
    await talk.say("I'm Quillon Xavierby, I'd like a will", *script)
    return talk.option("13:00")


# A cut-off check.


async def check_cut_off(talk: Talk, slow: Slow, *names: str) -> str:
    option_id = await offered(talk)
    slow.down("conflict_book")
    await cut_off(talk, slow, "Also someone else", check(*names))
    return option_id


async def test_a_check_cut_off_after_a_clear_cancels_it(talk: Talk, slow: Slow) -> None:
    option_id = await check_cut_off(talk, slow, "Zoe Marlowe")
    assert talk.state["gate"] == "clear"  # what the interruption left behind
    await talk.say("Yes, book it", use("book", option_id=option_id), "Shall we try again?")
    assert talk.rows(schema.bookings) == []
    assert talk.state["gate"] is None
    assert talk.state["options"] == {}


async def test_its_full_names_are_kept(talk: Talk, slow: Slow) -> None:
    await check_cut_off(talk, slow, "Zoe Marlowe", "Arun")
    # The model calls it again and leaves the name out.
    await talk.say("Go on", check(), "And?")
    assert talk.state["others"] == ["Rita Abernathy", "Zoe Marlowe"]
    assert talk.outcome == ("handover", "conflict_held")


async def test_a_name_brought_by_a_cut_off_check_counts_as_brought(talk: Talk, slow: Slow) -> None:
    await talk.say("I'm Quillon Xavierby", new_caller(), check("Arun"), "Arun who?")
    slow.down("conflict_book")
    await cut_off(talk, slow, "Arun Abernathy", check("Arun Abernathy"))
    await talk.say("Arun Abernathy", check("Arun Abernathy"), "And?")
    assert talk.state["gate"] == "clear"
    assert talk.state["others"] == ["Arun Abernathy"]


async def test_a_cut_off_check_brings_no_more_than_it_named(talk: Talk, slow: Slow) -> None:
    first = check("Arun", "Mrs. Holloway")
    await talk.say("I'm Quillon Xavierby", new_caller(), first, "Their full names?")
    slow.down("conflict_book")
    await cut_off(talk, slow, "Arun Abernathy", check("Arun Abernathy"))
    await talk.say("Go on", check("Arun Abernathy"), "And?")
    assert talk.outcome == ("handover", "other_incomplete")


async def test_an_identify_that_was_cut_off_keeps_its_name(talk: Talk, slow: Slow) -> None:
    """Ivor Marlowe is adverse."""
    slow.down("client_records")
    await cut_off(talk, slow, "I'm Ivor Marlowe", new_caller("Ivor Marlowe"))
    await talk.say("I'm Quillon Xavierby", new_caller(), check(), "And?")
    assert talk.outcome == ("handover", "conflict_held")


async def test_an_identify_that_was_cut_off_keeps_full_names_only(talk: Talk, slow: Slow) -> None:
    slow.down("log", "identified")
    await cut_off(talk, slow, "I'm Ivor", new_caller("Ivor"))
    await talk.say("I'm Quillon Xavierby", new_caller(), "And?")
    assert talk.state["names"] == ["Quillon Xavierby"]


async def test_an_identify_that_was_cut_off_cancels_a_clear(talk: Talk, slow: Slow) -> None:
    option_id = await offered(talk)
    slow.down("client_records")
    await cut_off(talk, slow, "I'm someone else", new_caller("Rupert Ashdown"))
    await talk.say("Yes, book it", use("book", option_id=option_id), "Shall we try again?")
    assert talk.rows(schema.bookings) == []


async def test_after_a_cut_off_check_the_history_is_valid(talk: Talk, slow: Slow) -> None:
    await check_cut_off(talk, slow, "Paul Abernathy")
    await talk.say("Go on", "And?")
    assert history_errors(talk.model.requests[-1]) == []
    assert CANCELLED in talk.results


async def test_a_run_that_was_not_cut_off_cancels_nothing(talk: Talk) -> None:
    option_id = await offered(talk)
    await talk.say("Yes", use("book", option_id=option_id))
    assert talk.outcome == ("book", "suitable_lawyer")


async def test_a_reply_cut_off_after_it_was_spoken_marks_no_earlier_offer(
    talk: Talk, slow: Slow
) -> None:
    """The first offer was not heard. The run that speaks next is cut off before its state is
    stored, and its reply is heard: that must not count for the first offer."""
    script = [new_caller(), check(), find_will(), OFFER]
    await talk.say("I'm Quillon Xavierby, I'd like a will", *script, heard=False)
    option_id = talk.option("13:00")
    slow.down("log", "spoken")
    await cut_off(talk, slow, "Sorry?", "Are you still there?")
    assert talk.context.spoken == "Are you still there?"
    talk.context.played_in_full("Are you still there?")
    await talk.say("Yes", use("book", option_id=option_id), "Shall we try again?")
    assert talk.rows(schema.bookings) == []


# A cut-off write happens once, and the next run hears about it.


async def test_a_booking_cut_off_in_mid_write_happens_once(talk: Talk, slow: Slow) -> None:
    option_id = await offered(talk)
    slow.down("book")
    await cut_off(talk, slow, "Yes", use("book", option_id=option_id))
    await landed()
    assert len(talk.rows(schema.bookings)) == len(talk.rows(schema.outcomes)) == 1
    reply = await talk.say("Hello?", "Let me see.")
    assert reply.startswith("You're booked with Bruno Castellane")
    assert await talk.say("Thanks", "You're welcome.") == GOODBYE
    assert len(talk.rows(schema.bookings)) == len(talk.rows(schema.outcomes)) == 1


async def test_booking_again_after_a_cut_off_adds_nothing(talk: Talk, slow: Slow) -> None:
    option_id = await offered(talk)
    slow.down("book")
    await cut_off(talk, slow, "Yes", use("book", option_id=option_id))
    await landed()
    await talk.say("Yes", use("book", option_id=option_id), "And?")
    assert len(talk.rows(schema.bookings)) == len(talk.rows(schema.outcomes)) == 1


async def test_a_write_that_lands_during_the_next_run_stops_it(talk: Talk, slow: Slow) -> None:
    option_id = await offered(talk)
    slow.down("book")
    await cut_off(talk, slow, "Yes", use("book", option_id=option_id))
    # The next run starts before the write has landed.
    talk.model.delay = 0.4
    reply = await talk.say("Hello?", check("Paul Abernathy"), "unreachable")
    assert reply.startswith("You're booked with Bruno Castellane")
    assert talk.unused == 1


@pytest.mark.parametrize(
    ("write", "call", "line"),
    [
        ("redirect", use("redirect"), REDIRECT_LINE),
        ("hand_over", use("handover", reason="asked_for_person"), HANDOVER_LINE),
        ("hand_over", use("identify_caller", kind="new_company", name="Acme"), HANDOVER_LINE),
    ],
)
async def test_an_outcome_cut_off_in_mid_write(
    write: str, call: AIMessage, line: str, talk: Talk, slow: Slow
) -> None:
    slow.down(write)
    await cut_off(talk, slow, "Hello", call)
    await landed()
    assert len(talk.rows(schema.outcomes)) == 1
    assert await talk.say("Hello?", "Let me see.") == line


async def test_a_danger_cut_off_after_an_outcome_is_still_answered(talk: Talk, slow: Slow) -> None:
    await talk.say("Immigration", use("redirect"))
    slow.down("hand_over")
    await cut_off(talk, slow, "He is here with a knife", use("handover", reason="danger"))
    await landed()
    assert "911" in await talk.say("Hello?", "Let me see.")


# Every write is shielded. Each is cut off before it reaches its thread.

type Scenario = Callable[[Talk], Coroutine[Any, Any, list[AIMessage | str]]]


async def _nothing(talk: Talk) -> list[AIMessage | str]:
    return ["What is it about?"]


async def _book(talk: Talk) -> list[AIMessage | str]:
    return [use("book", option_id=await offered(talk))]


async def _connect(talk: Talk) -> list[AIMessage | str]:
    script = [new_caller(), check(), find_fired(), "One moment."]
    await talk.say("I'm Quillon Xavierby, I was fired", *script)
    return [use("connect", option_id=next(iter(talk.state["options"])))]


def _before(*before: AIMessage | str) -> Callable[..., Scenario]:
    def then(*script: AIMessage | str) -> Scenario:
        async def scenario(talk: Talk) -> list[AIMessage | str]:
            if before:
                await talk.say("Hello", *before, "And?")
            return list(script)

        return scenario

    return then


CLEARED = (new_caller(), check())
# name of the write, kind of event if it is a log, what leads to it
WRITES: dict[str, tuple[str, str, Scenario]] = {
    "said": ("log", "said", _nothing),
    "spoken": ("log", "spoken", _nothing),
    "identified": ("log", "identified", _before()(new_caller(), "And?")),
    "name unclear": ("log", "identified", _before()(new_caller("Quillon"), "And?")),
    "failed try": ("log", "identified", _before()(wrong_zoe(), "And?")),
    "matched": ("log", "identified", _before()(zoe(), "And?")),
    "checked": ("log", "conflict", _before(new_caller())(check(), "And?")),
    "decided": ("log", "decision", _before(*CLEARED)(find_will(), "And?")),
    "book": ("book", "", _book),
    "connect": ("connect", "", _connect),
    "redirect": ("redirect", "", _before()(use("redirect"))),
    "handover": ("hand_over", "", _before()(use("handover", reason="unsure"))),
    "held": ("hand_over", "", _before(new_caller())(check("Zoe Marlowe"))),
    "incomplete twice": ("hand_over", "", _before(new_caller(), check("Arun"))(check("Arun"))),
    "name unclear twice": ("hand_over", "", _before(new_caller("Q"))(new_caller("Q"))),
    "identity failed": ("hand_over", "", _before(wrong_zoe())(wrong_zoe())),
    "new company": ("hand_over", "", _before()(use("identify_caller", kind="new_company"))),
    "urgent later": (
        "hand_over",
        "",
        _before(*CLEARED)(
            use(
                "find_option",
                area="Wills and estates",
                urgency="urgent",
                not_before="2026-11-02T15:00:00",
            )
        ),
    ),
    "blocked twice": ("hand_over", "", _before()("It's C001.", "It's C001.")),
}


async def rows_after_cut_off(name: str, talk: Talk, slow: Slow) -> tuple[int, int]:
    """Rows written before the cut-off, and once the write had time to land."""
    write, kind, scenario = WRITES[name]
    script = await scenario(talk)

    def rows() -> int:
        events = [e for e in talk.events if not kind or e[0] == kind]
        return len(events) if kind else len(talk.rows(schema.outcomes))

    before = rows()
    slow.down(write, kind)
    await cut_off(talk, slow, "Yes", *script)
    assert rows() == before
    await landed()
    return before, rows()


@pytest.mark.parametrize("name", WRITES)
async def test_every_write_is_shielded(name: str, talk: Talk, slow: Slow) -> None:
    before, after = await rows_after_cut_off(name, talk, slow)
    assert after == before + 1


# A tool that raises.


async def test_a_tool_that_raises_speaks_the_technical_line(
    talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(self: Repository) -> None:
        raise RuntimeError("database is on fire, Zoe Marlowe")

    with monkeypatch.context() as broken:
        broken.setattr(Repository, "conflict_book", fail)
        reply = await talk.say("Hello", new_caller(), check("Rita Abernathy"), "unreachable")
    assert reply == TECHNICAL_LINE
    assert "fire" not in str(talk.results)
    await talk.say("Hello?", check(), "And?")
    assert history_errors(talk.model.requests[-1]) == []
    # It was as good as cut off: the name it was given is checked now.
    assert talk.state["others"] == ["Rita Abernathy"]
    assert talk.state["gate"] == "clear"


async def test_a_tool_that_raises_every_time_never_leaves_silence(engine: Engine) -> None:
    @tool
    async def find_option() -> str:
        """Find a lawyer."""
        raise RuntimeError("boom")

    firm = Talk(engine).firm
    kept = [t for t in build_tools(firm) if t.name != "find_option"]
    talk = Talk(engine, tools=[*kept, find_option])
    for _ in range(3):
        assert await talk.say("Hello", use("find_option")) == TECHNICAL_LINE


async def test_a_run_that_hangs_speaks_the_technical_line(engine: Engine) -> None:
    talk = Talk(engine, limit_s=0.2)
    talk.model.delay = 5
    assert await talk.say("Hello", "unreachable") == TECHNICAL_LINE


# Mutants.


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: a cut-off undoes nothing")
async def test_mutant_no_cancel_on_a_cut_off_call(
    talk: Talk, slow: Slow, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(middleware, "cut_off", lambda state, unfinished: {})
    await test_a_check_cut_off_after_a_clear_cancels_it(talk, slow)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: its names are forgotten")
async def test_mutant_names_of_a_cut_off_check_forgotten(
    talk: Talk, slow: Slow, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(middleware, "cut_off", lambda state, unfinished: {"gate": None})
    await test_its_full_names_are_kept(talk, slow)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: no shield")
@pytest.mark.parametrize("name", WRITES)
async def test_mutant_no_shield(
    name: str, talk: Talk, slow: Slow, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def unshielded(write: Coroutine[Any, Any, Any]) -> Any:
        return await write

    for module in (tools, guard, middleware):
        monkeypatch.setattr(module, "shielded", unshielded)
    await test_every_write_is_shielded(name, talk, slow)
