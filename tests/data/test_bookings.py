"""Booking: at most one per lawyer and time, and one per call. Invented people."""

import threading
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import Engine, UniqueConstraint, insert, select, text

from receptionist.data import repositories, schema
from receptionist.data.repositories import Recorded, Repository
from receptionist.data.schema import create_all, open_engine
from receptionist.domain.model import Area, Outcome, Reason, Slot

TEN = datetime(2026, 11, 2, 10)
ELEVEN = datetime(2026, 11, 2, 11)


def booked(lawyer: str = "L1", start: datetime = TEN) -> Recorded:
    return Recorded(Outcome.BOOK, Reason.OWN_LAWYER, Slot(lawyer, start), lawyer)


TAKEN = None


class Bookings(Repository):
    """Every booking here has the same reason and the same moment."""

    def book(self, call_id: str, lawyer_id: str, start: datetime) -> Recorded | None:  # type: ignore[override]
        return super().book(call_id, lawyer_id, start, Reason.OWN_LAWYER, TEN)


def fill(engine: Engine) -> None:
    with engine.begin() as connection:
        for lawyer_id, active in [("L1", True), ("L2", True), ("L3", False)]:
            connection.execute(
                insert(schema.lawyers),
                {
                    "lawyer_id": lawyer_id,
                    "name": "Invented",
                    "areas": [Area.FAMILY],
                    "active": active,
                    "accepting": True,
                },
            )
        # These also set the calendar: Nov 2 to Nov 13.
        for day in (2, 13):
            connection.execute(
                insert(schema.schedule_entries),
                {
                    "lawyer_id": "L1",
                    "start": datetime(2026, 11, day, 9),
                    "end": datetime(2026, 11, day, 10),
                },
            )


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    opened = open_engine(tmp_path / "bookings.db")
    create_all(opened)
    fill(opened)
    yield opened
    opened.dispose()


@pytest.fixture
def without_unique_keys(engine: Engine) -> Engine:
    with engine.begin() as connection:
        connection.execute(text("DROP TABLE bookings"))
        connection.execute(
            text("CREATE TABLE bookings (id INTEGER PRIMARY KEY, call_id, lawyer_id, start)")
        )
        # A booking now comes with its outcome, whose key would hide the missing one.
        connection.execute(text("DROP TABLE outcomes"))
        connection.execute(
            text(
                "CREATE TABLE outcomes"
                " (id INTEGER PRIMARY KEY, call_id, at, outcome, reason, lawyer_id, start)"
            )
        )
    return engine


def rows(engine: Engine) -> list[tuple[str, str]]:
    b = schema.bookings.c
    with engine.connect() as connection:
        return [tuple(row) for row in connection.execute(select(b.call_id, b.lawyer_id))]


def race(
    engine: Engine, monkeypatch: pytest.MonkeyPatch, *requests: tuple[str, str, datetime]
) -> list[Recorded | None]:
    """Two connections, each in its own thread, released together just before they begin."""
    together = threading.Barrier(len(requests), timeout=5)
    results: list[Recorded | None] = []

    def one(request: tuple[str, str, datetime]) -> None:
        own = open_engine(Path(str(engine.url.database)))
        own.connect().close()
        together.wait()
        results.append(Bookings(own).book(*request))
        own.dispose()

    # Make each check slow, so that checks done outside the lock would overlap.
    checking = repositories._bookable

    def slow(*args: object) -> bool:
        answer = checking(*args)  # type: ignore[arg-type]
        threading.Event().wait(0.1)
        return answer

    monkeypatch.setattr(repositories, "_bookable", slow)
    threads = [threading.Thread(target=one, args=(request,)) for request in requests]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return results


def test_booked(engine: Engine) -> None:
    assert Bookings(engine).book("call", "L1", TEN) == booked()
    assert rows(engine) == [("call", "L1")]


def test_two_connections_race_for_one_slot(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    results = race(engine, monkeypatch, ("one", "L1", TEN), ("two", "L1", TEN))
    assert sorted(results, key=lambda r: r is TAKEN) == [booked(), TAKEN]
    assert len(rows(engine)) == 1


def test_two_connections_race_with_one_call(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    results = race(engine, monkeypatch, ("call", "L1", TEN), ("call", "L2", ELEVEN))
    assert results[0] == results[1]
    assert results[0] is not TAKEN
    assert len(rows(engine)) == 1


def test_two_lawyers_at_one_time_are_two_bookings(engine: Engine) -> None:
    repository = Bookings(engine)
    assert repository.book("one", "L1", TEN) == booked()
    assert repository.book("two", "L2", TEN) == booked("L2")
    assert len(rows(engine)) == 2


def test_the_same_call_twice_is_one_row(engine: Engine) -> None:
    repository = Bookings(engine)
    assert repository.book("call", "L1", TEN) == booked()
    assert repository.book("call", "L1", TEN) == booked()
    assert len(rows(engine)) == 1


@pytest.mark.parametrize(
    ("lawyer", "start"), [("L2", ELEVEN), ("L1", datetime(2026, 11, 2, 9)), ("L9", TEN)]
)
def test_a_repeat_returns_the_first_booking_whatever_it_asks_for(
    lawyer: str, start: datetime, engine: Engine
) -> None:
    repository = Bookings(engine)
    repository.book("call", "L1", TEN)
    assert repository.book("call", lawyer, start) == booked()
    assert rows(engine) == [("call", "L1")]


def test_a_taken_slot_is_taken(engine: Engine) -> None:
    repository = Bookings(engine)
    repository.book("one", "L1", TEN)
    assert repository.book("two", "L1", TEN) == TAKEN
    assert repository.book("two", "L1", ELEVEN) == booked(start=ELEVEN)


@pytest.mark.parametrize("hour", [9, 9.5])
def test_over_a_calendar_entry_is_refused(hour: float, engine: Engine) -> None:
    start = datetime(2026, 11, 2, int(hour), 30 if hour % 1 else 0)
    assert Bookings(engine).book("call", "L1", start) == TAKEN
    assert rows(engine) == []


def test_next_to_a_calendar_entry_is_booked(engine: Engine) -> None:
    assert Bookings(engine).book("call", "L1", TEN) == booked()
    # Another lawyer's entry does not count.
    nine = datetime(2026, 11, 2, 9)
    assert Bookings(engine).book("other", "L2", nine) == booked("L2", nine)


@pytest.mark.parametrize(
    ("lawyer", "start"),
    [
        ("L1", datetime(2026, 11, 2, 10, 15)),
        ("L1", datetime(2026, 11, 2, 17)),
        ("L1", datetime(2026, 11, 7, 10)),
        ("L1", datetime(2026, 11, 16, 10)),
        ("L3", TEN),  # on leave
        ("L9", TEN),  # nobody
    ],
)
def test_what_is_not_a_real_slot_is_refused(lawyer: str, start: datetime, engine: Engine) -> None:
    assert Bookings(engine).book("call", lawyer, start) == TAKEN
    assert rows(engine) == []


def test_a_booking_makes_the_lawyer_busy(engine: Engine) -> None:
    repository = Bookings(engine)
    repository.book("call", "L1", TEN)
    assert repository.calendar().bookings == {"L1": (TEN,)}


def test_an_empty_calendar_covers_no_day(tmp_path: Path) -> None:
    empty = open_engine(tmp_path / "empty.db")
    create_all(empty)
    calendar = Repository(empty).calendar()
    assert calendar.first > calendar.last


def test_a_writer_locks_before_it_reads(engine: Engine) -> None:
    """What `begin()` alone does not do (the plan's unknown)."""
    other = open_engine(Path(str(engine.url.database)))
    with other.connect() as second:
        second.exec_driver_sql("PRAGMA busy_timeout = 0")
        second.rollback()
        with (
            engine.connect().execution_options(writing=True) as first,
            first.begin(),
            pytest.raises(Exception, match="locked"),
        ):
            second.execution_options(writing=True).begin()
    other.dispose()


def test_the_keys_are_in_the_schema() -> None:
    keys = {
        tuple(column.name for column in constraint.columns)
        for constraint in schema.bookings.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    assert keys == {("lawyer_id", "start"), ("call_id",)}


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: no unique key")
def test_mutant_no_unique_key_race(
    without_unique_keys: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    test_two_connections_race_for_one_slot(without_unique_keys, monkeypatch)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: no unique key")
def test_mutant_no_unique_key_repeat(without_unique_keys: Engine) -> None:
    test_the_same_call_twice_is_one_row(without_unique_keys)
