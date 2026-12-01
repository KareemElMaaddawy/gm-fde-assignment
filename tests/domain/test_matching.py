"""Spec 5, find a lawyer. Each filter drops one lawyer and keeps the nearest."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import date, datetime

import pytest

from receptionist.domain import matching
from receptionist.domain.matching import suitable
from receptionist.domain.model import (
    Area,
    Calendar,
    Dropped,
    Interval,
    Lawyer,
    Need,
    PastMatter,
    Side,
    Topic,
)

NOW = datetime(2026, 11, 2, 10)
EMPTY = Calendar(date(2026, 11, 2), date(2026, 11, 13), {}, {})
OLD = PastMatter(Area.EMPLOYMENT, Side.EMPLOYEE, Topic.OVERTIME, date(2019, 5, 1))
RECENT = replace(OLD, topic=Topic.DISMISSAL, opened=date(2026, 3, 1))
GOOD = Lawyer("L1", frozenset({Area.EMPLOYMENT}), active=True, accepting=True, matters=(OLD,))
NEED = Need(Area.EMPLOYMENT, Side.EMPLOYEE, Topic.DISMISSAL)
HOUSE = Need(Area.REAL_ESTATE, None, Topic.HOME_PURCHASE)


def lawyer(lawyer_id: str, *matters: PastMatter) -> Lawyer:
    return replace(GOOD, lawyer_id=lawyer_id, matters=(OLD, *matters))


def ids(need: Need, lawyers: Sequence[Lawyer], calendar: Calendar = EMPTY) -> list[str]:
    return [c.lawyer_id for c in suitable(need, lawyers, calendar, NOW).candidates]


def dropped(need: Need, one: Lawyer) -> Dropped | None:
    return suitable(need, [one], EMPTY, NOW).dropped.get(one.lawyer_id)


def test_a_suitable_lawyer_is_kept() -> None:
    assert ids(NEED, [GOOD]) == ["L1"]
    assert dropped(NEED, GOOD) is None


def test_inactive() -> None:
    assert dropped(NEED, replace(GOOD, active=False)) is Dropped.INACTIVE


def test_inactive_even_if_the_clients_own_lawyer() -> None:
    own = replace(NEED, own_lawyer="L1")
    assert dropped(own, replace(GOOD, active=False)) is Dropped.INACTIVE


def test_wrong_area() -> None:
    other = replace(GOOD, areas=frozenset({Area.FAMILY}))
    both = replace(GOOD, areas=frozenset({Area.FAMILY, Area.EMPLOYMENT}))
    assert dropped(NEED, other) is Dropped.WRONG_AREA
    assert dropped(NEED, both) is None


def test_wrong_side() -> None:
    employer = replace(GOOD, matters=(replace(OLD, side=Side.EMPLOYER),))
    both = replace(GOOD, matters=(replace(OLD, side=Side.EMPLOYER), OLD))
    assert dropped(NEED, employer) is Dropped.WRONG_SIDE
    assert dropped(NEED, both) is None


def test_the_side_must_be_shown_in_that_area() -> None:
    # "Not insurer, therefore plaintiff" is wrong: no file shows it.
    silent = replace(GOOD, matters=(replace(OLD, side=None),))
    elsewhere = replace(GOOD, matters=(replace(OLD, area=Area.FAMILY),))
    assert dropped(NEED, silent) is Dropped.WRONG_SIDE
    assert dropped(NEED, elsewhere) is Dropped.WRONG_SIDE


def test_no_side_known_where_the_area_has_sides_keeps_nobody() -> None:
    silent = replace(GOOD, matters=(replace(OLD, side=None),))
    assert ids(replace(NEED, side=None), [GOOD, silent]) == []


def test_an_area_without_sides_ignores_the_side() -> None:
    agent = Lawyer("L1", frozenset({Area.REAL_ESTATE}), True, True, ())
    assert ids(HOUSE, [agent]) == ["L1"]
    assert ids(replace(HOUSE, side=Side.TENANT), [agent]) == ["L1"]


def test_not_taking_new_clients_unless_it_is_the_clients_own_lawyer() -> None:
    full = replace(GOOD, accepting=False)
    assert dropped(NEED, full) is Dropped.NOT_ACCEPTING
    assert dropped(replace(NEED, own_lawyer="L1"), full) is None
    assert dropped(replace(NEED, own_lawyer="L2"), full) is Dropped.NOT_ACCEPTING


def test_old_files_outside_current_areas_never_count() -> None:
    # Like an employment lawyer with three old real estate files.
    bought = PastMatter(Area.REAL_ESTATE, None, Topic.HOME_PURCHASE, date(2026, 5, 1))
    assert dropped(HOUSE, lawyer("L1", bought, bought, bought)) is Dropped.WRONG_AREA


def test_more_recent_matters_on_the_topic_rank_first() -> None:
    assert ids(NEED, [lawyer("L1", RECENT), lawyer("L2", RECENT, RECENT)]) == ["L2", "L1"]


def test_another_topic_or_area_does_not_count() -> None:
    topic = replace(RECENT, topic=Topic.OVERTIME)
    area = replace(RECENT, area=Area.FAMILY)
    assert ids(NEED, [lawyer("L1", topic, topic, area), lawyer("L2", RECENT)]) == ["L2", "L1"]


def test_twenty_four_months_inclusive() -> None:
    on_the_day = replace(RECENT, opened=date(2024, 11, 2))
    a_day_early = replace(RECENT, opened=date(2024, 11, 1))
    ranked = suitable(NEED, [lawyer("L1", a_day_early), lawyer("L2", on_the_day)], EMPTY, NOW)
    assert [(c.lawyer_id, c.recent_on_topic) for c in ranked.candidates] == [("L2", 1), ("L1", 0)]


def test_opened_today_counts_and_tomorrow_does_not() -> None:
    today, tomorrow = (replace(RECENT, opened=date(2026, 11, d)) for d in (2, 3))
    assert ids(NEED, [lawyer("L1", tomorrow), lawyer("L2", today)]) == ["L2", "L1"]


def test_twenty_four_months_before_february_29() -> None:
    assert matching._years_before(date(2028, 2, 29), 2) == date(2026, 2, 28)


def test_other_never_counts() -> None:
    other = replace(RECENT, topic=Topic.OTHER)
    need = replace(NEED, topic=Topic.OTHER)
    assert ids(need, [lawyer("L1"), lawyer("L2", other, other)]) == ["L1", "L2"]


def busy_until(hour: int, *lawyers: str) -> Calendar:
    block = (Interval(datetime(2026, 11, 2, 9), datetime(2026, 11, 2, hour)),)
    return replace(EMPTY, entries=dict.fromkeys(lawyers, block))


def test_then_earliest_slot() -> None:
    two = [lawyer("L1", RECENT), lawyer("L2", RECENT)]
    assert ids(NEED, two, busy_until(12, "L1")) == ["L2", "L1"]


def test_topic_outranks_an_earlier_slot() -> None:
    two = [lawyer("L1", RECENT), lawyer("L2")]
    assert ids(NEED, two, busy_until(12, "L1")) == ["L1", "L2"]


def test_then_lawyer_id() -> None:
    assert ids(NEED, [lawyer("L2"), lawyer("L1")]) == ["L1", "L2"]


def test_a_lawyer_without_slots_ranks_last_but_stays() -> None:
    always = (Interval(datetime(2026, 11, 2), datetime(2026, 11, 14)),)
    full = replace(EMPTY, entries={"L1": always})
    assert ids(NEED, [lawyer("L1"), lawyer("L2")], full) == ["L2", "L1"]


def test_not_before_moves_the_earliest_slot() -> None:
    later = replace(NEED, not_before=datetime(2026, 11, 2, 14))
    [candidate] = suitable(later, [GOOD], EMPTY, NOW).candidates
    assert candidate.earliest == datetime(2026, 11, 2, 14)
    earlier = replace(NEED, not_before=datetime(2026, 11, 2, 9))
    [candidate] = suitable(earlier, [GOOD], EMPTY, NOW).candidates
    assert candidate.earliest == NOW


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: no side filter")
def test_mutant_no_side_filter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(matching, "_right_side", lambda need, lawyer: True)
    test_wrong_side()


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: bookings ignored")
def test_mutant_bookings_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    real = matching.next_slots
    monkeypatch.setattr(
        matching,
        "next_slots",
        lambda who, calendar, *rest: real(who, replace(calendar, bookings={}), *rest),
    )
    test_a_booking_moves_the_earliest_slot()


def test_a_booking_moves_the_earliest_slot() -> None:
    booked = replace(EMPTY, bookings={"L1": (NOW,)})
    assert ids(NEED, [lawyer("L1"), lawyer("L2")], booked) == ["L2", "L1"]
