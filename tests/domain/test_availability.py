"""Spec 5, availability. The calendar is Mon Nov 2 to Fri Nov 13, 2026."""

from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest

from receptionist.domain import availability
from receptionist.domain.availability import free_now, is_open_slot, next_business_day, next_slots
from receptionist.domain.model import Calendar, Interval

EMPTY = Calendar(date(2026, 11, 2), date(2026, 11, 13), {}, {})


def at(day: int, hour: int, minute: int = 0, second: int = 0) -> datetime:
    return datetime(2026, 11, day, hour, minute, second)


def entry(start: datetime, end: datetime, lawyer: str = "L1") -> Calendar:
    return replace(EMPTY, entries={lawyer: (Interval(start, end),)})


def booking(start: datetime, lawyer: str = "L1") -> Calendar:
    return replace(EMPTY, bookings={lawyer: (start,)})


def free(now: datetime, calendar: Calendar = EMPTY) -> bool:
    return free_now("L1", calendar, now)


def first(start: datetime, calendar: Calendar = EMPTY, limit: int = 1) -> list[datetime]:
    return next_slots("L1", calendar, start, limit)


@pytest.mark.parametrize("now", [at(2, 9), at(2, 10, 7), at(2, 16, 59, 59), at(13, 16, 59)])
def test_free(now: datetime) -> None:
    assert free(now)


@pytest.mark.parametrize(
    "now",
    [
        at(2, 8, 59, 59),
        at(2, 17),
        at(7, 10),  # Saturday
        at(8, 10),  # Sunday
        at(1, 10),
        datetime(2026, 10, 30, 10),  # the Friday before the calendar
        at(16, 10),  # the Monday after it
    ],
)
def test_outside_hours_or_the_calendar_nobody_is_free(now: datetime) -> None:
    assert not free(now)


def test_an_entry_is_busy_from_its_start_until_its_end() -> None:
    busy = entry(at(2, 10), at(2, 11))
    assert free(at(2, 9, 59, 59), busy)
    assert not free(at(2, 10), busy)
    assert not free(at(2, 10, 59, 59), busy)
    assert free(at(2, 11), busy)


def test_a_booking_is_busy_for_thirty_minutes() -> None:
    busy = booking(at(2, 10))
    assert free(at(2, 9, 59), busy)
    assert not free(at(2, 10), busy)
    assert not free(at(2, 10, 29), busy)
    assert free(at(2, 10, 30), busy)


def test_another_lawyers_calendar_does_not_count() -> None:
    assert free(at(2, 10), entry(at(2, 10), at(2, 11), "L2"))
    assert free(at(2, 10), booking(at(2, 10), "L2"))


def test_slots_start_at_the_time_asked_for_or_later() -> None:
    assert first(at(2, 10)) == [at(2, 10)]
    assert first(at(2, 10, 0, 1)) == [at(2, 10, 30)]
    assert first(at(2, 10, 1), limit=3) == [at(2, 10, 30), at(2, 11), at(2, 11, 30)]


def test_first_and_last_slot_of_the_day() -> None:
    assert first(at(2, 7)) == [at(2, 9)]
    assert first(at(2, 16, 30)) == [at(2, 16, 30)]
    assert first(at(2, 16, 31)) == [at(3, 9)]


def test_friday_to_monday() -> None:
    assert first(at(6, 16, 45)) == [at(9, 9)]
    assert first(at(7, 10)) == [at(9, 9)]


def test_no_slot_outside_the_calendar() -> None:
    assert first(datetime(2026, 10, 1, 9)) == [at(2, 9)]
    assert first(at(13, 16, 30), limit=3) == [at(13, 16, 30)]
    assert first(at(13, 16, 31)) == []
    assert first(at(20, 9)) == []


def test_a_slot_needs_its_whole_half_hour() -> None:
    assert first(at(2, 9), entry(at(2, 9, 15), at(2, 9, 45))) == [at(2, 10)]
    # An entry that only touches the slot does not block it.
    assert first(at(2, 9), entry(at(2, 9, 30), at(2, 17))) == [at(2, 9)]
    assert first(at(2, 9), entry(at(2, 8), at(2, 9))) == [at(2, 9)]


def test_a_booked_slot_is_taken() -> None:
    assert first(at(2, 10), booking(at(2, 10))) == [at(2, 10, 30)]
    assert first(at(2, 10), booking(at(2, 10), "L2")) == [at(2, 10)]


@pytest.mark.parametrize(
    ("start", "expected"),
    [
        (at(2, 9), True),
        (at(2, 16, 30), True),
        (at(2, 17), False),
        (at(2, 8, 30), False),
        (at(2, 9, 15), False),
        (at(2, 9, 0, 1), False),
        (at(7, 9), False),
        (at(16, 9), False),
    ],
)
def test_only_real_slots_are_open(start: datetime, expected: bool) -> None:
    assert is_open_slot("L1", EMPTY, start) is expected


def test_a_slot_over_an_entry_or_a_booking_is_not_open() -> None:
    assert not is_open_slot("L1", entry(at(2, 9), at(2, 9, 30)), at(2, 9))
    assert is_open_slot("L1", entry(at(2, 9), at(2, 9, 30)), at(2, 9, 30))
    assert not is_open_slot("L1", booking(at(2, 9)), at(2, 9))


@pytest.mark.parametrize(("day", "expected"), [(2, 3), (5, 6), (6, 9), (7, 9), (8, 9)])
def test_next_business_day(day: int, expected: int) -> None:
    assert next_business_day(date(2026, 11, day)) == date(2026, 11, expected)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: bookings ignored")
@pytest.mark.parametrize("check", ["free", "slots"])
def test_mutant_bookings_ignored(check: str, monkeypatch: pytest.MonkeyPatch) -> None:
    real = availability._busy

    def entries_only(lawyer: str, calendar: Calendar, start: datetime, end: datetime) -> bool:
        return real(lawyer, replace(calendar, bookings={}), start, end)

    monkeypatch.setattr(availability, "_busy", entries_only)
    if check == "free":
        test_a_booking_is_busy_for_thirty_minutes()
    else:
        test_a_booked_slot_is_taken()


def test_a_working_day_has_sixteen_slots() -> None:
    assert len(first(at(2, 0), limit=17)) == 17
    assert first(at(2, 0), limit=17)[15:] == [at(2, 16, 30), at(3, 9)]
    assert at(2, 16, 30) + timedelta(minutes=30) == at(2, 17)
