"""A14: the terminal speaks the greeting, marks replies heard, and stops at the end of input."""

import asyncio
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from receptionist import cli
from receptionist.agent.context import CallContext
from receptionist.agent.lines import GREETING, TECHNICAL_LINE
from receptionist.data import schema
from tests.agent.firm import Talk, check, find_will, new_caller, open_firm, use

OFFER = "I have one o'clock today. Does that work?"


@pytest.fixture
def talk(tmp_path: Path) -> Iterator[Talk]:
    engine = open_firm(tmp_path / "firm.db")
    yield Talk(engine)
    engine.dispose()


async def converse(talk: Talk, *lines: str) -> list[str]:
    typed = iter(lines)
    printed: list[str] = []

    def read(prompt: str) -> str:
        try:
            return next(typed)
        except StopIteration:
            raise EOFError from None

    async with asyncio.timeout(10):
        await cli.talk(talk.graph, talk.context, 5.0, read, printed.append)
    return printed


async def test_the_greeting_comes_first_and_the_end_of_input_stops_it(talk: Talk) -> None:
    assert await converse(talk) == [GREETING]


async def test_each_line_gets_one_reply(talk: Talk) -> None:
    talk.model.script = ["How can I help?", "And what is it about?"]
    printed = await converse(talk, "Hello", "I need a lawyer")
    assert printed == [GREETING, "How can I help?", "And what is it about?"]


async def test_an_empty_line_is_not_a_turn(talk: Talk) -> None:
    talk.model.script = ["How can I help?"]
    assert await converse(talk, "", "   ", "Hello") == [GREETING, "How can I help?"]


async def test_a_failure_is_the_technical_line_and_the_call_goes_on(talk: Talk) -> None:
    talk.model.script = [RuntimeError("a"), RuntimeError("b"), "How can I help?"]
    printed = await converse(talk, "Hello", "Hello?")
    assert printed == [GREETING, TECHNICAL_LINE, "How can I help?"]


async def offer_and_book(talk: Talk) -> list[Any]:
    """An offer that was printed can be booked."""
    script = [new_caller(), check(), find_will(), OFFER, use("book", option_id="opt-1"), "And?"]
    talk.model.script = script
    await converse(talk, "I'm Quillon Xavierby, I'd like a will", "Yes")
    return talk.rows(schema.bookings)


async def test_a_printed_offer_can_be_booked(talk: Talk) -> None:
    assert len(await offer_and_book(talk)) == 1


def test_each_call_has_its_own_id(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ids = []

    async def note(graph: Any, context: CallContext, *rest: Any) -> None:
        ids.append(context.call_id)

    database = tmp_path / "firm.db"
    open_firm(database).dispose()
    monkeypatch.setenv("RECEPTIONIST_DATABASE", str(database))
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setattr(cli, "talk", note)
    assert [cli.main(), cli.main()] == [0, 0]
    assert len(set(ids)) == 2


def test_without_a_database_it_says_what_to_do(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("RECEPTIONIST_DATABASE", str(tmp_path / "none.db"))
    assert cli.main() == 1
    assert "receptionist.ingest" in capsys.readouterr().err


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: replies not marked heard")
async def test_mutant_replies_are_not_marked_heard(
    talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(CallContext, "played_in_full", lambda self, text: None)
    await test_a_printed_offer_can_be_booked(talk)
