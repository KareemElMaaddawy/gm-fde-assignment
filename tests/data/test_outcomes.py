"""One outcome per call, written together with the booking or the handoff. Invented people."""

import threading
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, UniqueConstraint, insert, select, text

from receptionist.data import repositories, schema
from receptionist.data.repositories import Recorded, Repository
from receptionist.data.schema import create_all, open_engine
from receptionist.domain.model import Area, Outcome, Reason, Slot

NOW = datetime(2026, 11, 2, 10)
NOON = datetime(2026, 11, 2, 12)
ONE = datetime(2026, 11, 2, 13)


def fill(engine: Engine) -> None:
    with engine.begin() as connection:
        for lawyer_id, name, active, areas in [
            ("L1", "Rosalind Ferreira", True, [Area.FAMILY, Area.WILLS]),
            ("L2", "Tobias Vanterpool", True, [Area.FAMILY]),
            ("L3", "Mei Lo", False, [Area.CRIMINAL]),
        ]:
            row = {"lawyer_id": lawyer_id, "name": name, "areas": areas, "accepting": True}
            connection.execute(insert(schema.lawyers), {**row, "active": active})
        for day in (2, 13):
            start = datetime(2026, 11, day, 9)
            entry = {"lawyer_id": "L1", "start": start, "end": start + timedelta(hours=1)}
            connection.execute(insert(schema.schedule_entries), entry)


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    opened = open_engine(tmp_path / "outcomes.db")
    create_all(opened)
    fill(opened)
    yield opened
    opened.dispose()


@pytest.fixture
def repository(engine: Engine) -> Repository:
    return Repository(engine)


def rows(engine: Engine, table: Any) -> list[dict[str, Any]]:
    with engine.connect() as connection:
        found = connection.execute(select(table).order_by(table.c.id))
        return [{k: v for k, v in row._mapping.items() if k != "id"} for row in found]


def counts(engine: Engine) -> tuple[int, int, int]:
    tables = (schema.outcomes, schema.bookings, schema.handoffs)
    return tuple(len(rows(engine, table)) for table in tables)  # type: ignore[return-value]


type Write = Callable[[Repository], Recorded | None]

WRITES: dict[Outcome, Write] = {
    Outcome.CONNECT: lambda r: r.connect("call", "L1", Reason.SUITABLE_LAWYER, NOW),
    Outcome.BOOK: lambda r: r.book("call", "L1", NOON, Reason.OWN_LAWYER, NOW),
    Outcome.REDIRECT: lambda r: r.redirect("call", NOW),
    Outcome.HANDOVER: lambda r: r.hand_over("call", Reason.CONFLICT_HELD, NOW),
}
RECORDED = {
    Outcome.CONNECT: Recorded(Outcome.CONNECT, Reason.SUITABLE_LAWYER, None, "L1"),
    Outcome.BOOK: Recorded(Outcome.BOOK, Reason.OWN_LAWYER, Slot("L1", NOON), "L1"),
    Outcome.REDIRECT: Recorded(Outcome.REDIRECT, Reason.NOT_HANDLED),
    Outcome.HANDOVER: Recorded(Outcome.HANDOVER, Reason.CONFLICT_HELD),
}
COUNTS = {
    Outcome.CONNECT: (1, 0, 0),
    Outcome.BOOK: (1, 1, 0),
    Outcome.REDIRECT: (1, 0, 0),
    Outcome.HANDOVER: (1, 0, 1),
}


@pytest.mark.parametrize("outcome", WRITES)
def test_each_outcome_is_written_and_read_back(
    outcome: Outcome, engine: Engine, repository: Repository
) -> None:
    assert repository.outcome("call") is None
    assert WRITES[outcome](repository) == RECORDED[outcome]
    assert repository.outcome("call") == RECORDED[outcome]
    assert repository.outcome("other") is None
    assert counts(engine) == COUNTS[outcome]


def test_the_row(engine: Engine, repository: Repository) -> None:
    WRITES[Outcome.BOOK](repository)
    assert rows(engine, schema.outcomes) == [
        {
            "call_id": "call",
            "at": NOW,
            "outcome": "book",
            "reason": "own_lawyer",
            "lawyer_id": "L1",
            "start": NOON,
        }
    ]


def test_the_handoff_row(engine: Engine, repository: Repository) -> None:
    WRITES[Outcome.HANDOVER](repository)
    expected = {"call_id": "call", "at": NOW, "reason": "conflict_held"}
    assert rows(engine, schema.handoffs) == [expected]


@pytest.mark.parametrize("second", WRITES)
@pytest.mark.parametrize("first", WRITES)
def test_a_repeat_returns_the_first(
    first: Outcome, second: Outcome, engine: Engine, repository: Repository
) -> None:
    WRITES[first](repository)
    assert WRITES[second](repository) == RECORDED[first]
    outcomes, bookings, handoffs = counts(engine)
    assert (outcomes, bookings) == COUNTS[first][:2]
    # A handoff is the one thing that may be added to a call that already has an outcome.
    assert handoffs == int(Outcome.HANDOVER in (first, second))


def test_a_booking_reports_the_slot_in_the_row(repository: Repository) -> None:
    WRITES[Outcome.BOOK](repository)
    again = repository.book("call", "L2", ONE, Reason.COLLEAGUE, NOW)
    assert again == RECORDED[Outcome.BOOK]


def test_two_calls_have_two_outcomes(engine: Engine, repository: Repository) -> None:
    WRITES[Outcome.CONNECT](repository)
    repository.redirect("other", NOW)
    assert counts(engine) == (2, 0, 0)


# A slot that is gone.


def test_taken_writes_nothing(engine: Engine, repository: Repository) -> None:
    repository.book("other", "L1", NOON, Reason.OWN_LAWYER, NOW)
    assert repository.book("call", "L1", NOON, Reason.OWN_LAWYER, NOW) is None
    assert repository.outcome("call") is None
    assert counts(engine) == (1, 1, 0)
    assert [e["call_id"] for e in rows(engine, schema.events)] == ["other"]


def test_a_call_whose_slot_was_taken_can_still_book(engine: Engine, repository: Repository) -> None:
    repository.book("other", "L1", NOON, Reason.OWN_LAWYER, NOW)
    repository.book("call", "L1", NOON, Reason.OWN_LAWYER, NOW)
    later = repository.book("call", "L1", ONE, Reason.OWN_LAWYER, NOW)
    assert later is not None
    assert later.slot == Slot("L1", ONE)


def test_an_unknown_lawyer_is_an_error_and_writes_nothing(
    engine: Engine, repository: Repository
) -> None:
    with pytest.raises(Exception, match="FOREIGN KEY"):
        repository.connect("call", "L9", Reason.SUITABLE_LAWYER, NOW)
    assert counts(engine) == (0, 0, 0)


# Handoffs.


def test_a_second_handoff_is_refused(engine: Engine, repository: Repository) -> None:
    repository.hand_over("call", Reason.ASKED_FOR_PERSON, NOW)
    repository.hand_over("call", Reason.UNSURE, NOW)
    assert [row["reason"] for row in rows(engine, schema.handoffs)] == ["asked_for_person"]
    assert counts(engine) == (1, 0, 1)


def test_a_second_handoff_after_a_booking_is_refused(
    engine: Engine, repository: Repository
) -> None:
    WRITES[Outcome.BOOK](repository)
    repository.hand_over("call", Reason.ASKED_FOR_PERSON, NOW)
    repository.hand_over("call", Reason.UNSURE, NOW)
    assert [row["reason"] for row in rows(engine, schema.handoffs)] == ["asked_for_person"]
    assert repository.outcome("call") == RECORDED[Outcome.BOOK]


# Never one without the other.


def fail(*_: object) -> None:
    raise RuntimeError("the power went out")


def test_a_booking_without_its_outcome_is_not_kept(
    engine: Engine, repository: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(repositories, "_insert_outcome", fail)
    with pytest.raises(RuntimeError):
        WRITES[Outcome.BOOK](repository)
    assert counts(engine) == (0, 0, 0)


def test_an_outcome_without_its_booking_is_not_kept(
    engine: Engine, repository: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(repositories, "_insert_booking", fail)
    with pytest.raises(RuntimeError):
        WRITES[Outcome.BOOK](repository)
    assert counts(engine) == (0, 0, 0)


@pytest.mark.parametrize("step", ["_insert_outcome", "_insert_handoff"])
def test_a_handoff_and_its_outcome_go_together(
    step: str, engine: Engine, repository: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(repositories, step, fail)
    with pytest.raises(RuntimeError):
        WRITES[Outcome.HANDOVER](repository)
    assert counts(engine) == (0, 0, 0)


# Events.


def test_the_tools_own_event_and_the_outcome_are_one_transaction(
    engine: Engine, repository: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    conflict = ("conflict", {"gate": "held"})
    repository.hand_over("call", Reason.CONFLICT_HELD, NOW, [conflict])
    assert [(e["kind"], e["data"]) for e in rows(engine, schema.events)] == [
        ("conflict", {"gate": "held"}),
        (
            "outcome",
            {"outcome": "handover", "reason": "conflict_held", "lawyer_id": None, "start": None},
        ),
    ]
    monkeypatch.setattr(repositories, "_insert_outcome", fail)
    with pytest.raises(RuntimeError):
        repository.hand_over("second", Reason.CONFLICT_HELD, NOW, [conflict])
    assert {e["call_id"] for e in rows(engine, schema.events)} == {"call"}


def test_events_are_append_only(engine: Engine, repository: Repository) -> None:
    repository.log("call", "danger", {}, NOW)
    repository.log("call", "danger", {}, NOW)
    assert [e["kind"] for e in rows(engine, schema.events)] == ["danger", "danger"]
    assert repository.count_events("call", "danger") == 2
    assert repository.count_events("other", "danger") == 0


def test_a_late_handoff_keeps_its_event_and_adds_no_outcome_event(
    engine: Engine, repository: Repository
) -> None:
    repository.redirect("call", NOW)
    for _ in range(2):
        repository.hand_over("call", Reason.DANGER, NOW, [("danger", {})])
    assert [e["kind"] for e in rows(engine, schema.events)] == ["outcome", "danger", "danger"]


# Two connections at once.


def race(engine: Engine, monkeypatch: pytest.MonkeyPatch, *writes: Write) -> list[Recorded | None]:
    together = threading.Barrier(len(writes), timeout=5)
    results: list[Recorded | None] = []

    def one(write: Write) -> None:
        own = open_engine(Path(str(engine.url.database)))
        own.connect().close()
        together.wait()
        results.append(write(Repository(own)))
        own.dispose()

    real = repositories._insert_outcome

    def slow(*args: Any) -> None:
        threading.Event().wait(0.1)
        real(*args)

    monkeypatch.setattr(repositories, "_insert_outcome", slow)
    threads = [threading.Thread(target=one, args=(write,)) for write in writes]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return results


@pytest.mark.parametrize("second", WRITES)
@pytest.mark.parametrize("first", WRITES)
def test_two_connections_race_and_there_is_one_outcome(
    first: Outcome, second: Outcome, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    results = race(engine, monkeypatch, WRITES[first], WRITES[second])
    assert len(results) == 2
    assert results[0] == results[1]
    assert results[0] in (RECORDED[first], RECORDED[second])
    winner = results[0].outcome if results[0] else None
    outcomes, bookings, _ = counts(engine)
    assert (outcomes, bookings) == (1, int(winner is Outcome.BOOK))


# What the agent reads.


def test_lawyer_names(repository: Repository) -> None:
    assert repository.lawyer_names() == {
        "L1": "Rosalind Ferreira",
        "L2": "Tobias Vanterpool",
        "L3": "Mei Lo",
    }


def test_the_practice_areas_are_those_of_active_lawyers(repository: Repository) -> None:
    assert repository.practice_areas() == [Area.FAMILY, Area.WILLS]


def test_the_key_is_in_the_schema() -> None:
    keys = {
        tuple(column.name for column in constraint.columns)
        for constraint in schema.outcomes.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    assert keys == {("call_id",)}
    assert schema.outcomes in schema.CALL_TABLES


# Mutants.


@pytest.fixture
def without_unique_keys(engine: Engine) -> Engine:
    with engine.begin() as connection:
        for table, columns in [
            ("outcomes", "call_id, at, outcome, reason, lawyer_id, start"),
            ("handoffs", "call_id, at, reason"),
        ]:
            connection.execute(text(f"DROP TABLE {table}"))
            connection.execute(text(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY, {columns})"))
    return engine


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: no unique key")
def test_mutant_no_unique_key_repeat(without_unique_keys: Engine) -> None:
    test_a_repeat_returns_the_first(
        Outcome.CONNECT, Outcome.REDIRECT, without_unique_keys, Repository(without_unique_keys)
    )


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: no unique key")
def test_mutant_no_unique_key_race(
    without_unique_keys: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    test_two_connections_race_and_there_is_one_outcome(
        Outcome.CONNECT, Outcome.REDIRECT, without_unique_keys, monkeypatch
    )


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: no unique key, handoffs")
def test_mutant_no_unique_key_handoffs(without_unique_keys: Engine) -> None:
    test_a_second_handoff_after_a_booking_is_refused(
        without_unique_keys, Repository(without_unique_keys)
    )


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: booking on its own")
def test_mutant_booking_outside_the_transaction(
    engine: Engine, repository: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = repositories._insert_booking

    def committed(connection: Connection, *args: Any) -> None:
        real(connection, *args)
        connection.exec_driver_sql("COMMIT")
        connection.exec_driver_sql("BEGIN IMMEDIATE")

    monkeypatch.setattr(repositories, "_insert_booking", committed)
    test_a_booking_without_its_outcome_is_not_kept(engine, repository, monkeypatch)
