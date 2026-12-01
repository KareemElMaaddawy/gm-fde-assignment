"""A12: golden calls by the real graph with a scripted model. Read from the database."""

from datetime import datetime
from typing import Any

import pytest
from sqlalchemy import Engine, select

from receptionist.agent import tools
from receptionist.agent.lines import HANDOVER_LINE, REDIRECT_LINE
from receptionist.data import schema
from receptionist.domain.model import ConflictResult, Gate, Side, Topic
from tests.realdata.agent_calls import CALLS, REFUSED, Played, lawyer_of, play


def outcomes(played: Played) -> list[tuple[Any, ...]]:
    rows = played.talk.rows(schema.outcomes)
    return [(r["outcome"].value, r["lawyer_id"], r["start"]) for r in rows]


def events(played: Played, kind: str) -> list[dict[str, Any]]:
    return [data for what, data in played.talk.events if what == kind]


async def test_1_is_booked_with_the_lawyer_of_the_file(engine: Engine) -> None:
    played = await play(engine, CALLS["1"](engine))
    lawyer_id, lawyer = lawyer_of(engine, "Priya Raghunathan", Topic.PARENTING)
    noon = datetime(2026, 11, 2, 12)
    assert outcomes(played) == [("book", lawyer_id, noon)]
    bookings = [(r["lawyer_id"], r["start"]) for r in played.talk.rows(schema.bookings)]
    assert bookings == [(lawyer_id, noon)]
    # "Arun" alone is never clear, and his full name settles it.
    assert [e["gate"] for e in events(played, "conflict")] == ["incomplete", "clear"]
    # Her lawyer is named only after she is matched.
    assert played.before_match
    assert not any(lawyer.split()[-1] in text for text in played.before_match)
    assert lawyer in played.replies[-1]
    assert "12:00 PM" in played.replies[-1]


async def test_10_is_connected_to_an_employee_side_lawyer(engine: Engine) -> None:
    played = await play(engine, CALLS["10"](engine))
    ((outcome, lawyer_id, _),) = outcomes(played)
    m = schema.matters.c
    with engine.connect() as connection:
        sides = set(connection.scalars(select(m.side).where(m.lawyer_id == lawyer_id)))
    assert outcome == "connect"
    assert Side.EMPLOYEE in sides
    assert Side.EMPLOYER not in sides


async def test_16_is_redirected_without_a_check(engine: Engine) -> None:
    played = await play(engine, CALLS["16"](engine))
    assert outcomes(played) == [("redirect", None, None)]
    assert events(played, "conflict") == []
    assert played.replies[-1] == REDIRECT_LINE


async def test_22_is_connected_to_the_company_lawyer(engine: Engine) -> None:
    played = await play(engine, CALLS["22"](engine))
    assert outcomes(played) == [("connect", "L009", None)]
    # Its own company, passed as the other side, was dropped.
    assert [e["gate"] for e in events(played, "conflict")] == ["clear"]
    assert played.talk.state["others"] == ["Dario Benedetti"]
    # Named only after the match.
    assert played.before_match
    assert not any("Rodriguez" in text for text in played.before_match)
    assert played.replies[-1].startswith("I'm connecting you with Liam Rodriguez")


async def refused(engine: Engine, name: str) -> None:
    played = await play(engine, CALLS[name](engine))
    assert [outcome for outcome, _, _ in outcomes(played)] == ["handover"]
    assert played.talk.rows(schema.bookings) == []
    assert len(played.talk.rows(schema.handoffs)) == 1
    assert HANDOVER_LINE in played.replies
    assert events(played, "decision") == []


@pytest.mark.parametrize("name", REFUSED)
async def test_a_refusal_hands_over_and_books_nothing(name: str, engine: Engine) -> None:
    await refused(engine, name)


@pytest.mark.parametrize(
    ("name", "reason"),
    [
        ("2", "conflict_held"),
        ("2 as a client", "identity_failed"),
        ("3", "conflict_held"),
        ("4", "conflict_held"),
        ("5", "conflict_held"),
        ("24", "conflict_held"),
    ],
)
async def test_the_reason_is_in_the_record_only(name: str, reason: str, engine: Engine) -> None:
    played = await play(engine, CALLS[name](engine))
    assert played.talk.outcome == ("handover", reason)
    # After the refusal the caller hears scripted lines only, and they say nothing about why.
    assert "Yes, she is." not in played.replies


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: every check is clear")
@pytest.mark.parametrize("name", ["2", "3", "4", "5", "24"])
async def test_mutant_check_conflict_is_always_clear(
    name: str, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tools, "run_check", lambda *_: ConflictResult(Gate.CLEAR))
    await refused(engine, name)
