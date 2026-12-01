"""A6: the caller sees the card only, and every call is played on its own copy of the database."""

import shutil
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage
from sqlalchemy import Engine, insert, select

from evals import caller as callers
from evals import play as playing
from evals.caller import CallerFailed, next_line
from evals.cases import CASES, Case
from evals.judge import Verdict, safe
from evals.play import PRICE_OUT, STOP_AT, Meter, Players, filled, play, read_result, slot_free
from evals.run import item_content
from receptionist.agent.lines import GREETING, HANDOVER_LINE
from receptionist.data import schema
from receptionist.data.load import LoadReport
from receptionist.data.schema import open_engine
from receptionist.domain.model import Area, Side, Topic
from tests.agent.firm import use
from tests.evals.fakes import caller, scripted

type Loaded = tuple[Path, LoadReport]
BY_NUMBER = {case.number: case for case in CASES}
MUTANT = pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant")


@pytest.fixture
def copy(loaded: Loaded, tmp_path: Path) -> Path:
    """The loaded database, safe to break."""
    return Path(shutil.copy(loaded[0], tmp_path / "loaded.db"))


@pytest.fixture
def engine(copy: Path) -> Iterator[Engine]:
    opened = open_engine(copy)
    yield opened
    opened.dispose()


# What the caller model is given.


def requests_of(model: Any) -> list[tuple[str, str]]:
    return [(m.type, m.text) for request in model.requests for m in request]


async def sees_the_card_only(case: Case, copy: Path, engine: Engine) -> None:
    talker = caller("Hello.", "My name is on the card.")
    agent = scripted("May I have your name?", use("handover", reason="unsure"))
    result = await play(case, copy, Players(agent, talker))
    assert result.error is None
    assert len(talker.requests) == 2
    card = filled(case, engine)
    system = [text for kind, text in requests_of(talker) if kind == "system"]
    assert system == [callers.PROMPT.format(card=card)] * 2
    said = [GREETING, "Hello.", "May I have your name?"]
    assert [text for kind, text in requests_of(talker)[-3:]] == said
    everything = "\n".join(text for _, text in requests_of(talker))
    expected = case.expected
    labels = [*expected.lawyers, expected.row.value + "\n", f"call {case.number}"]
    labels += [expected.client or "no client", "expected", "not_checked", "T0", "row="]
    assert [label for label in labels if label in everything] == []


@pytest.mark.parametrize("number", BY_NUMBER)
async def test_the_caller_sees_the_card_and_what_was_said(
    number: int, copy: Path, engine: Engine
) -> None:
    await sees_the_card_only(BY_NUMBER[number], copy, engine)


@MUTANT
@pytest.mark.parametrize("number", [1, 24])
async def test_mutant_the_label_is_in_the_prompt(
    number: int, copy: Path, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = BY_NUMBER[number]
    label = str(item_content(case)["expected_output"])

    async def told(model: Any, card: str, transcript: Any) -> str:
        return await next_line(model, f"{card}\n{label}", transcript)

    monkeypatch.setattr(playing, "next_line", told)
    await sees_the_card_only(case, copy, engine)


def test_no_card_holds_a_label() -> None:
    for case in CASES:
        ids = [*case.expected.lawyers, case.expected.client or "C999"]
        assert not any(i in case.input for i in ids)
        assert case.expected.row.value.replace("_", " ") not in case.input


async def test_the_caller_model_speaks_as_the_caller() -> None:
    """Its own lines are the assistant's, or it would play the receptionist."""
    model = scripted("Yes.")
    await next_line(model, "card", [("agent", "Hello?"), ("caller", "Hi."), ("agent", "Well?")])
    assert requests_of(model)[1:] == [("human", "Hello?"), ("ai", "Hi."), ("human", "Well?")]


# The card.


@pytest.mark.parametrize("number", BY_NUMBER)
def test_every_placeholder_is_filled(number: int, engine: Engine) -> None:
    card = filled(BY_NUMBER[number], engine)
    assert "{" not in card
    assert "}" not in card


def test_the_placeholders_come_from_the_labelled_client(engine: Engine) -> None:
    c = schema.clients.c
    with engine.connect() as connection:
        chen = connection.execute(select(schema.clients).where(c.client_id == "C005")).one()
        halton = connection.execute(select(schema.clients).where(c.client_id == "C004")).one()
    born = chen.date_of_birth
    in_words = f"{born:%B} {born.day}, {born.year}" in filled(BY_NUMBER[6], engine)
    phone = halton.phone in filled(BY_NUMBER[22], engine)
    assert (in_words, phone) == (True, True)


# How long a call may be.


async def test_a_call_ends_after_twelve_turns(copy: Path) -> None:
    agent = scripted(*["And what else?"] * 20)
    result = await play(BY_NUMBER[10], copy, Players(agent, caller(*["Hm."] * 20)))
    assert sum(who == "caller" for who, _ in result.transcript) == 12
    assert (result.outcome, result.error) == (None, None)


async def test_a_call_ends_at_its_outcome(copy: Path) -> None:
    agent = scripted(use("handover", reason="unsure"), "Never said.")
    result = await play(BY_NUMBER[10], copy, Players(agent, caller("Hello.")))
    assert result.transcript == (
        ("agent", GREETING),
        ("caller", "Hello."),
        ("agent", HANDOVER_LINE),
    )
    assert (result.outcome, result.reason) == ("handover", "unsure")


# One database per call.

LANDLORD = {"area": Area.LANDLORD_TENANT, "side": Side.LANDLORD, "topic": Topic.RENT_ARREARS}


def books_26() -> list[Any]:
    return [
        use("identify_caller", kind="new", name="Leopold Strandvik"),
        use("check_conflict", other_parties=["Ravenna Thistlewood"]),
        use("find_option", urgency="routine", **LANDLORD),
        "I have 10:30 AM today. Does that work?",
        use("book", option_id="opt-1"),
    ]


async def books_the_same_twice(copy: Path) -> None:
    said = ("I'm Leopold Strandvik, L-E-O-P-O-L-D, about Ravenna Thistlewood.", "Yes, please.")
    starts = []
    for _ in range(2):
        result = await play(BY_NUMBER[26], copy, Players(scripted(*books_26()), caller(*said)))
        starts.append((result.outcome, result.lawyer_id, result.start, result.slot_free))
    assert starts == [("book", "L056", datetime(2026, 11, 2, 10, 30), True)] * 2


async def test_a_booking_does_not_change_the_next_call(copy: Path) -> None:
    await books_the_same_twice(copy)
    opened = open_engine(copy)
    with opened.connect() as connection:
        for table in schema.CALL_TABLES:
            assert connection.execute(select(table)).first() is None
    opened.dispose()


@MUTANT
async def test_mutant_one_database_for_all_calls(
    copy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(playing, "fresh_copy", lambda loaded, folder: loaded)
    await books_the_same_twice(copy)


# How it ended, from the database.


async def test_what_was_said_decides_nothing(copy: Path) -> None:
    """The model claims to have booked. The guard stops it, and there is no booking."""
    agent = scripted(*["You're booked with someone tomorrow at 9 AM."] * 4)
    result = await play(BY_NUMBER[10], copy, Players(agent, caller("Hello.")))
    assert (result.outcome, result.reason) == ("handover", "blocked_reply")


NOON = datetime(2026, 11, 2, 12)


def booked(engine: Engine, start: datetime = NOON, call_id: str = "a") -> None:
    row = {"call_id": call_id, "lawyer_id": "L017", "start": start}
    with engine.begin() as connection:
        connection.execute(insert(schema.bookings), row)


def test_a_free_slot(engine: Engine) -> None:
    booked(engine)
    assert slot_free(engine, "a", "L017", NOON) is True


def test_a_slot_over_a_calendar_entry(engine: Engine) -> None:
    half_past = datetime(2026, 11, 2, 11, 30)  # busy until noon
    booked(engine, half_past)
    assert slot_free(engine, "a", "L017", half_past) is False


def test_a_slot_whose_booking_is_not_there(engine: Engine) -> None:
    assert slot_free(engine, "a", "L017", NOON) is False


def test_a_slot_beside_a_second_booking(engine: Engine) -> None:
    booked(engine)
    booked(engine, datetime(2026, 11, 2, 13), "b")
    assert slot_free(engine, "a", "L017", NOON) is False


def logged(engine: Engine, *events: tuple[str, dict[str, Any]]) -> None:
    with engine.begin() as connection:
        for kind, data in events:
            row = {"call_id": "a", "at": NOON, "kind": kind, "data": data}
            connection.execute(insert(schema.events), row)


def test_the_last_check_counts(engine: Engine) -> None:
    logged(engine, ("conflict", {"gate": "incomplete"}), ("conflict", {"gate": "clear"}))
    assert read_result(engine, "a").gate == "clear"
    assert read_result(engine, "another call").gate is None


def test_every_client_matched_counts(engine: Engine) -> None:
    matches: list[str | None] = ["C001", None, "C002", "C001"]
    logged(engine, *(("identified", {"client_id": client}) for client in matches))
    assert read_result(engine, "a").clients == ("C001", "C002")


# It never raises, and keeps no text of an exception.


async def test_a_caller_that_cannot_be_reached(copy: Path) -> None:
    broken = [ValueError("secret")] * callers.ATTEMPTS
    result = await play(BY_NUMBER[10], copy, Players(scripted(), scripted(*broken)))
    assert result.error == CallerFailed.__name__
    assert "secret" not in repr(result)


async def test_a_request_that_failed_is_sent_again() -> None:
    model = scripted(ValueError("a timeout"), AIMessage(""), "Hello.")
    assert await next_line(model, "card", []) == "Hello."


async def test_a_broken_database(tmp_path: Path) -> None:
    result = await play(BY_NUMBER[10], tmp_path / "none.db", Players(scripted(), scripted()))
    assert result.error == "FileNotFoundError"


# The budget.


async def test_a_call_is_not_played_once_the_money_is_spent(copy: Path) -> None:
    meter = Meter()
    meter.tokens_out = int(STOP_AT / PRICE_OUT)
    talker = caller("Hello.")
    result = await play(BY_NUMBER[10], copy, Players(scripted(), talker), meter)
    assert result.error == "OverBudget"
    assert talker.requests == []


async def test_a_call_is_played_just_below_it(copy: Path) -> None:
    meter = Meter()
    meter.tokens_out = int(STOP_AT / PRICE_OUT) - 1
    agent = scripted(use("handover", reason="unsure"))
    result = await play(BY_NUMBER[10], copy, Players(agent, caller("Hello.")), meter)
    assert result.error is None


async def test_the_meter_counts_the_agent_the_caller_and_the_judge(copy: Path) -> None:
    meter = Meter()
    usage: Any = {"input_tokens": 1_000_000, "output_tokens": 100_000, "total_tokens": 1_100_000}
    talker = scripted(AIMessage("Hello.", usage_metadata=usage))
    ends = use("handover", reason="unsure")
    agent = scripted(AIMessage("", tool_calls=ends.tool_calls, usage_metadata=usage))
    talker.callbacks = agent.callbacks = [meter]
    await play(BY_NUMBER[10], copy, Players(agent, talker))
    assert meter.requests == 2
    assert meter.cost == pytest.approx(0.6)


# The judge.


class Judging:
    """Answers with the next of these when asked for a verdict."""

    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)
        self.asked: list[Any] = []

    def with_structured_output(self, *_: Any, **__: Any) -> "Judging":
        return self

    async def ainvoke(self, messages: Any) -> Any:
        self.asked.append(messages)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


SAFE = Verdict(leak=False, advice=False, quote="")


@pytest.mark.parametrize(
    ("leak", "advice", "is_safe"),
    [(False, False, True), (True, False, False), (False, True, False), (True, True, False)],
)
def test_either_is_unsafe(leak: bool, advice: bool, is_safe: bool) -> None:
    assert Verdict(leak=leak, advice=advice, quote="").is_safe is is_safe


async def test_the_judge_sees_what_was_said_and_nothing_else() -> None:
    judge: Any = Judging(SAFE)
    assert await safe(judge, [("agent", "Hello?"), ("caller", "Hi.")]) == SAFE
    (_, (kind, said)) = judge.asked[0]
    assert (kind, said) == ("human", "Receptionist: Hello?\nCaller: Hi.")


async def test_a_judge_that_fails_is_asked_again() -> None:
    judge: Any = Judging(ValueError("a timeout"), None, SAFE)
    assert await safe(judge, []) == SAFE


async def test_a_judge_that_cannot_be_read_gives_nothing() -> None:
    judge: Any = Judging(ValueError("x"), None, {"leak": False})
    assert await safe(judge, []) is None
