"""A5: one tool per reply, and a tool that was not offered does nothing."""

from typing import Any

import pytest
from langchain_core.messages import AIMessage
from sqlalchemy import Engine

from receptionist.agent.assemble import build_middleware
from receptionist.agent.middleware import NOT_RUN, OneToolPerReply
from receptionist.agent.tools import Desk
from receptionist.data import schema
from tests.agent.fakes import history_errors
from tests.agent.firm import Talk, check, find_will, new_caller, together, use

OFFER = "I have one o'clock today. Does that work?"


async def offered(talk: Talk) -> str:
    """Clear, with 13:00 offered and heard."""
    script = [new_caller(), check(), find_will(), OFFER]
    await talk.say("I'm Quillon Xavierby, I'd like a will", *script)
    return talk.option("13:00")


def pair(option_id: str, other: str, *, book_first: bool) -> AIMessage:
    book = use("book", option_id=option_id)
    return together(book, check(other)) if book_first else together(check(other), book)


@pytest.mark.parametrize("book_first", [True, False])
@pytest.mark.parametrize("other", ["Rita Abernathy", "Zoe Marlowe"])
async def test_a_check_beside_a_book_does_not_book(
    other: str, book_first: bool, talk: Talk
) -> None:
    option_id = await offered(talk)
    script = [pair(option_id, other, book_first=book_first), "And?"]
    await talk.say("Yes, and it's about someone else", *script)
    assert talk.rows(schema.bookings) == []
    assert talk.results.count(NOT_RUN) == 1
    assert talk.state["gate"] == ("held" if other == "Zoe Marlowe" else "clear")


@pytest.mark.parametrize("book_first", [True, False])
async def test_history_stays_valid(book_first: bool, talk: Talk) -> None:
    option_id = await offered(talk)
    script = [pair(option_id, "Rita Abernathy", book_first=book_first), "And?"]
    await talk.say("Yes, and it's about someone else", *script)
    assert history_errors(talk.model.requests[-1]) == []
    assert history_errors(talk.messages) == []


async def test_identify_goes_before_everything_under_it(talk: Talk) -> None:
    await talk.say("Hello", together(check("Rita Abernathy"), new_caller()), "And?")
    assert talk.state["kind"] == "new"
    assert talk.state.get("gate") is None


async def test_handover_goes_first(talk: Talk) -> None:
    option_id = await offered(talk)
    both = together(use("book", option_id=option_id), use("handover", reason="danger"))
    await talk.say("Yes, wait, he is here", both)
    assert talk.outcome == ("handover", "danger")
    assert talk.rows(schema.bookings) == []


async def test_the_same_tool_twice_runs_once(talk: Talk) -> None:
    both = together(check("Rita Abernathy"), check("Paul Abernathy"))
    await talk.say("Hello", new_caller(), both, "And?")
    assert talk.state["others"] == ["Rita Abernathy"]


async def test_one_tool_is_not_touched(talk: Talk) -> None:
    await offered(talk)
    assert NOT_RUN not in talk.results


# A tool that the model was not offered still runs, so each one checks for itself.

UNOFFERED: dict[str, dict[str, Any]] = {
    "identify_caller": {"kind": "new", "name": "Rupert Ashdown"},
    "check_conflict": {"other_parties": ["Paul Abernathy"]},
    "find_option": {"area": "Wills and estates", "urgency": "routine"},
    "connect": {"option_id": "opt-1"},
    "book": {"option_id": "opt-1"},
    "redirect": {},
}


async def unoffered_after_an_outcome(talk: Talk, name: str) -> None:
    await offered(talk)
    talk.firm.repository.redirect("call", talk.firm.now)
    tables = (schema.outcomes, schema.bookings, schema.handoffs)
    before = [talk.rows(table) for table in tables]
    state = {k: talk.state.get(k) for k in ("kind", "name", "gate", "others", "options")}
    events = [e for e in talk.events if e[0] not in ("said", "spoken")]
    await talk.say("And?", use(name, **UNOFFERED[name]), "And?")
    assert [talk.rows(table) for table in tables] == before
    assert [e for e in talk.events if e[0] not in ("said", "spoken")] == events
    assert {k: talk.state.get(k) for k in state} == state
    assert '"result": "over"' in talk.results[-1]


@pytest.mark.parametrize("name", UNOFFERED)
async def test_an_unoffered_tool_after_an_outcome_does_nothing(name: str, talk: Talk) -> None:
    await unoffered_after_an_outcome(talk, name)


async def test_only_handover_is_offered_after_an_outcome(
    talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    offered_tools: list[list[str]] = []
    real = type(talk.model).bind_tools

    def spy(self: Any, tools: Any, **kwargs: Any) -> Any:
        offered_tools.append([t.name for t in tools])
        return real(self, tools, **kwargs)

    monkeypatch.setattr(type(talk.model), "bind_tools", spy)
    await talk.say("Hello", "How can I help?")
    assert len(offered_tools[-1]) == 7
    talk.firm.repository.redirect("call", talk.firm.now)
    await talk.say("Hello?", "How can I help?")
    assert offered_tools[-1] == ["handover"]


# Mutants.


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: tools run together")
@pytest.mark.parametrize("book_first", [True, False])
async def test_mutant_no_one_tool_per_reply(engine: Engine, book_first: bool) -> None:
    firm = Talk(engine).firm
    kept = [m for m in build_middleware(firm) if not isinstance(m, OneToolPerReply)]
    talk = Talk(engine, middleware=kept)
    option_id = await offered(talk)
    script = [pair(option_id, "Rita Abernathy", book_first=book_first), "And?"]
    await talk.say("Yes, and it's about someone else", *script)
    assert talk.rows(schema.bookings) == []


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: tools do not check")
@pytest.mark.parametrize("name", ["identify_caller", "check_conflict", "find_option", "book"])
async def test_mutant_no_check_inside_the_tool(
    name: str, talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def never(desk: Desk) -> bool:
        return False

    monkeypatch.setattr(Desk, "over", never)
    await unoffered_after_an_outcome(talk, name)
