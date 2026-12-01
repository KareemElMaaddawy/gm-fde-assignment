"""Which lawyers could take this caller, best first, and why each other one was dropped."""

from collections.abc import Sequence
from datetime import date, datetime

from receptionist.domain.availability import next_slots
from receptionist.domain.model import (
    SIDES,
    Calendar,
    Candidate,
    Dropped,
    Lawyer,
    Need,
    Ranked,
    Topic,
)

RECENT_YEARS = 2


def suitable(need: Need, lawyers: Sequence[Lawyer], calendar: Calendar, now: datetime) -> Ranked:
    """Active, right area, right side, taking new clients. Ranked by matters on the same topic in
    the last 24 months, then earliest slot, then id."""
    candidates: list[Candidate] = []
    dropped: dict[str, Dropped] = {}
    start = max(now, need.not_before or now)
    for lawyer in lawyers:
        if reason := _drop_reason(need, lawyer):
            dropped[lawyer.lawyer_id] = reason
            continue
        slots = next_slots(lawyer.lawyer_id, calendar, start, 1)
        recent = _recent_on_topic(need, lawyer, now.date())
        candidates.append(Candidate(lawyer.lawyer_id, recent, slots[0] if slots else None))
    candidates.sort(key=lambda c: (-c.recent_on_topic, c.earliest or datetime.max, c.lawyer_id))
    return Ranked(tuple(candidates), dropped)


def _drop_reason(need: Need, lawyer: Lawyer) -> Dropped | None:
    if not lawyer.active:
        return Dropped.INACTIVE
    # Only current practice areas, so an old file in another area can never count.
    if need.area not in lawyer.areas:
        return Dropped.WRONG_AREA
    if not _right_side(need, lawyer):
        return Dropped.WRONG_SIDE
    if not lawyer.accepting and lawyer.lawyer_id != need.own_lawyer:
        return Dropped.NOT_ACCEPTING
    return None


def _right_side(need: Need, lawyer: Lawyer) -> bool:
    """The lawyer has acted for that side in that area. No side known means no lawyer is right."""
    if need.area not in SIDES:
        return True
    return need.side is not None and any(
        matter.area is need.area and matter.side is need.side for matter in lawyer.matters
    )


def _recent_on_topic(need: Need, lawyer: Lawyer, today: date) -> int:
    if need.topic is Topic.OTHER:
        return 0
    since = _years_before(today, RECENT_YEARS)
    return sum(
        matter.area is need.area and matter.topic is need.topic and since <= matter.opened <= today
        for matter in lawyer.matters
    )


def _years_before(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year - years)
    except ValueError:  # February 29
        return day.replace(year=day.year - years, day=28)
