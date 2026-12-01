"""When a lawyer is free. Outside working hours or outside the calendar, nobody is."""

from collections.abc import Iterator
from datetime import date, datetime, time, timedelta

from receptionist.domain.model import Calendar

SLOT = timedelta(minutes=30)
OPENS = time(9)
CLOSES = time(17)
_FRIDAY = 4


def free_now(lawyer_id: str, calendar: Calendar, now: datetime) -> bool:
    """No calendar entry and no booking right now."""
    if not _working_day(now.date(), calendar) or not OPENS <= now.time() < CLOSES:
        return False
    return not _busy(lawyer_id, calendar, now, now + timedelta.resolution)


def is_open_slot(lawyer_id: str, calendar: Calendar, start: datetime) -> bool:
    """A real 30-minute slot that nothing overlaps."""
    return start in set(_slots_on(start.date(), calendar)) and not _busy(
        lawyer_id, calendar, start, start + SLOT
    )


def next_slots(lawyer_id: str, calendar: Calendar, start: datetime, limit: int) -> list[datetime]:
    """The lawyer's first open slots that begin at `start` or later."""
    found: list[datetime] = []
    day = max(start.date(), calendar.first)
    while day <= calendar.last and len(found) < limit:
        for slot in _slots_on(day, calendar):
            if slot >= start and not _busy(lawyer_id, calendar, slot, slot + SLOT):
                found.append(slot)
        day += timedelta(days=1)
    return found[:limit]


def next_business_day(day: date) -> date:
    """Any weekday: holidays are not known (improvements I11)."""
    day += timedelta(days=1)
    while day.weekday() > _FRIDAY:
        day += timedelta(days=1)
    return day


def _working_day(day: date, calendar: Calendar) -> bool:
    return calendar.first <= day <= calendar.last and day.weekday() <= _FRIDAY


def _slots_on(day: date, calendar: Calendar) -> Iterator[datetime]:
    if not _working_day(day, calendar):
        return
    slot = datetime.combine(day, OPENS)
    while slot + SLOT <= datetime.combine(day, CLOSES):
        yield slot
        slot += SLOT


def _busy(lawyer_id: str, calendar: Calendar, start: datetime, end: datetime) -> bool:
    entries = calendar.entries.get(lawyer_id, ())
    booked = calendar.bookings.get(lawyer_id, ())
    return any(entry.start < end and start < entry.end for entry in entries) or any(
        booking < end and start < booking + SLOT for booking in booked
    )
