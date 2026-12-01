"""A4, the read side: what the page reads of a call. Written before `calls.py`."""

from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import Engine, event

from receptionist.data.calls import LISTED, CallLog
from receptionist.data.repositories import Repository
from receptionist.domain.model import Outcome, Reason
from tests.agent.firm import open_firm

NOW = datetime(2026, 11, 2, 10)
ONE = datetime(2026, 11, 2, 13)


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    opened = open_firm(tmp_path / "firm.db")
    yield opened
    opened.dispose()


@pytest.fixture
def repository(engine: Engine) -> Repository:
    return Repository(engine)


@pytest.fixture
def log(engine: Engine) -> CallLog:
    return CallLog(engine)


def test_the_newest_call_is_first_by_its_last_event(repository: Repository, log: CallLog) -> None:
    """Every event has the same time, because the clock is frozen."""
    for call_id in ("a", "b", "a", "c"):
        repository.log(call_id, "said", {"text": "x"}, NOW)
    assert [row.call_id for row in log.calls()] == ["c", "a", "b"]


def test_the_list_is_the_newest_fifty(repository: Repository, log: CallLog) -> None:
    for number in range(LISTED + 3):
        repository.log(f"call-{number}", "said", {"text": "x"}, NOW)
    ids = [row.call_id for row in log.calls()]
    assert len(ids) == LISTED == 50
    assert ids[0] == f"call-{LISTED + 2}"
    assert "call-2" not in ids and "call-3" in ids


def test_a_row_has_the_outcome_if_there_is_one(repository: Repository, log: CallLog) -> None:
    repository.log("open", "said", {"text": "x"}, NOW)
    repository.redirect("done", NOW)
    rows = {row.call_id: row for row in log.calls()}
    assert (rows["done"].outcome, rows["done"].reason) == (Outcome.REDIRECT, Reason.NOT_HANDLED)
    assert (rows["open"].outcome, rows["open"].reason) == (None, None)


def test_events_are_in_order_and_of_one_call(repository: Repository, log: CallLog) -> None:
    for call_id, text in (("a", "1"), ("b", "2"), ("a", "3")):
        repository.log(call_id, "said", {"text": text}, NOW)
    record = log.call("a")
    assert [(e.kind, e.data) for e in record.events] == [
        ("said", {"text": "1"}),
        ("said", {"text": "3"}),
    ]
    assert record.outcome is None and record.handoff is None


def test_an_unknown_call_is_empty(log: CallLog) -> None:
    record = log.call("nobody")
    assert record.call_id == "nobody"
    assert (record.outcome, record.handoff, record.events, record.lawyers) == (None, None, (), {})


def test_a_booking_has_its_lawyer_and_time(repository: Repository, log: CallLog) -> None:
    repository.book("a", "L007", ONE, Reason.SUITABLE_LAWYER, NOW)
    outcome = log.call("a").outcome
    assert outcome is not None
    assert (outcome.outcome, outcome.lawyer_id, outcome.start) == (Outcome.BOOK, "L007", ONE)
    assert log.call("a").lawyers == {"L007": "Bruno Castellane"}


def test_a_handoff_after_an_outcome_shows_next_to_it(repository: Repository, log: CallLog) -> None:
    repository.redirect("a", NOW)
    repository.hand_over("a", Reason.ASKED_FOR_PERSON, NOW)
    record = log.call("a")
    assert record.outcome is not None and record.outcome.outcome is Outcome.REDIRECT
    assert record.handoff == Reason.ASKED_FOR_PERSON


def test_every_lawyer_in_a_decision_is_named(repository: Repository, log: CallLog) -> None:
    decision = {
        "lawyer_id": None,
        "slots": [["L007", ONE.isoformat()]],
        "ranked": ["L008"],
        "dropped": {"L006": "inactive"},
    }
    repository.log("a", "decision", decision, NOW)
    repository.log("a", "decision", {**decision, "lawyer_id": "L001"}, NOW)
    assert set(log.call("a").lawyers) == {"L001", "L006", "L007", "L008"}


def test_only_lawyers_that_were_mentioned_are_named(repository: Repository, log: CallLog) -> None:
    """What a caller types is not a mention."""
    repository.log("a", "said", {"text": "L003"}, NOW)
    assert log.call("a").lawyers == {}


def tables_read(log: CallLog, engine: Engine) -> str:
    statements: list[str] = []

    @event.listens_for(engine, "before_cursor_execute")
    def note(conn: object, cursor: object, statement: str, *rest: object) -> None:
        statements.append(statement)

    log.calls()
    log.call("a")
    return " ".join(statements)


def test_no_client_or_party_table_is_read(
    repository: Repository, log: CallLog, engine: Engine
) -> None:
    repository.book("a", "L007", ONE, Reason.SUITABLE_LAWYER, NOW)
    read = tables_read(log, engine)
    assert "events" in read and "lawyers" in read
    assert not any(table in read for table in ("clients", "parties", "matters"))


def test_reading_changes_nothing(repository: Repository, log: CallLog, engine: Engine) -> None:
    repository.book("a", "L007", ONE, Reason.SUITABLE_LAWYER, NOW)
    read = tables_read(log, engine).upper()
    assert not any(word in read for word in ("INSERT", "UPDATE", "DELETE", "CREATE", "IMMEDIATE"))
