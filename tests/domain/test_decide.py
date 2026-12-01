"""Spec 5, decide. Every row fires, the nearest case does not, and the earlier row wins."""

from dataclasses import replace
from datetime import date, datetime

import pytest

from receptionist.domain import decide as module
from receptionist.domain.decide import decide
from receptionist.domain.model import (
    Area,
    Calendar,
    Candidate,
    Case,
    Decision,
    Gate,
    Interval,
    Need,
    Outcome,
    Ranked,
    Reason,
    Relation,
    Side,
    Slot,
    Topic,
)

NOW = datetime(2026, 11, 2, 10)  # a Monday
NEED = Need(Area.EMPLOYMENT, Side.EMPLOYEE, Topic.DISMISSAL)
NEW = Case(Gate.CLEAR, need=NEED)
OWN = replace(NEW, relation=Relation.OWN_MATTER, need=replace(NEED, own_lawyer="OWN"))
PAST = replace(NEW, relation=Relation.PAST, former_lawyer="OLD")


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 11, day, hour, minute)


def calendar(**busy_until: datetime) -> Calendar:
    """Each lawyer is busy from the start of the calendar until then, and free after."""
    entries = {who: (Interval(at(2, 0), until),) for who, until in busy_until.items()}
    return Calendar(date(2026, 11, 2), date(2026, 11, 13), entries, {})


def ranked(*lawyers: str) -> Ranked:
    return Ranked(tuple(Candidate(who, 0, None) for who in lawyers), {})


def run(case: Case, *lawyers: str, **busy_until: datetime) -> Decision:
    return decide(case, ranked(*lawyers), calendar(**busy_until), NOW)


def connect(who: str, reason: Reason) -> Decision:
    return Decision(Outcome.CONNECT, reason, who)


def hand_over(reason: Reason) -> Decision:
    return Decision(Outcome.HANDOVER, reason)


def first_slot(decision: Decision) -> tuple[Reason, Slot]:
    assert decision.outcome is Outcome.BOOK
    return decision.reason, decision.slots[0]


NEVER = at(14, 0)

# Rows 1 and 2.

DANGER = {"danger": True}
ROW_2 = {
    Reason.ASKED_FOR_PERSON: {"asks_for_person": True},
    Reason.CONFLICT_HELD: {"gate": Gate.HELD},
    Reason.NAME_UNCLEAR: {"name_unclear": True},
    Reason.IDENTITY_FAILED: {"identity_failed": True},
    Reason.NOT_LEGAL_HELP: {"seeks_legal_help": False},
}


def test_row_1_danger() -> None:
    assert run(replace(NEW, danger=True), "A") == hand_over(Reason.DANGER)


@pytest.mark.parametrize("reason", ROW_2)
def test_row_2(reason: Reason) -> None:
    case: Case = replace(NEW, **ROW_2[reason])  # type: ignore[arg-type]
    assert run(case, "A") == hand_over(reason)


def test_rows_1_and_2_do_not_fire() -> None:
    assert run(NEW, "A") == connect("A", Reason.SUITABLE_LAWYER)


@pytest.mark.parametrize("reason", ROW_2)
def test_row_1_wins_over_row_2(reason: Reason) -> None:
    case: Case = replace(NEW, danger=True, **ROW_2[reason])  # type: ignore[arg-type]
    assert run(case, "A") == hand_over(Reason.DANGER)


@pytest.mark.parametrize("reason", ROW_2)
def test_row_2_wins_over_rows_3_and_4(reason: Reason) -> None:
    case: Case = replace(NEW, **ROW_2[reason])  # type: ignore[arg-type]
    assert run(replace(case, handled=False), "A") == hand_over(reason)
    assert run(replace(case, urgent=True), "A") == hand_over(reason)


# Row 3.


@pytest.mark.parametrize("gate", [None, Gate.CLEAR])
def test_row_3_redirect_needs_no_conflict_check(gate: Gate | None) -> None:
    case = Case(gate, handled=False)
    assert run(case, "A") == Decision(Outcome.REDIRECT, Reason.NOT_HANDLED)


def test_row_3_wins_over_row_4() -> None:
    assert run(replace(NEW, handled=False, urgent=True), "A").outcome is Outcome.REDIRECT


# Fail closed.


@pytest.mark.parametrize("case", [NEW, OWN, PAST, replace(NEW, urgent=True)])
def test_no_gate_hands_over(case: Case) -> None:
    unchecked = replace(case, gate=None)
    assert run(unchecked, "A", "OWN", "OLD") == hand_over(Reason.NOT_CHECKED)


@pytest.mark.parametrize("urgent", [True, False])
def test_an_unclear_matter_hands_over(urgent: bool) -> None:
    unclear = replace(NEW, relation=Relation.MATTER_UNCLEAR, urgent=urgent)
    assert run(unclear, "A") == hand_over(Reason.MATTER_UNCLEAR)


@pytest.mark.parametrize("side", [None, Side.TENANT])
@pytest.mark.parametrize("urgent", [True, False])
def test_no_side_where_the_area_has_sides_hands_over(side: Side | None, urgent: bool) -> None:
    case = replace(NEW, need=replace(NEED, side=side), urgent=urgent)
    assert run(case, "A") == hand_over(Reason.NEED_UNCLEAR)


def test_no_side_where_the_area_has_none_is_fine() -> None:
    case = replace(NEW, need=Need(Area.FAMILY, None, Topic.DIVORCE))
    assert run(case, "A") == connect("A", Reason.SUITABLE_LAWYER)


def test_no_need_hands_over() -> None:
    assert run(replace(NEW, need=None), "A") == hand_over(Reason.NEED_UNCLEAR)


def test_an_own_matter_without_a_lawyer_hands_over() -> None:
    assert run(replace(OWN, need=NEED), "A") == hand_over(Reason.MATTER_UNCLEAR)


# Row 4.

URGENT = replace(NEW, urgent=True)


def test_row_4_connects_the_best_ranked_lawyer_free_now() -> None:
    assert run(URGENT, "A", "B") == connect("A", Reason.URGENT)
    assert run(URGENT, "A", "B", A=at(2, 11)) == connect("B", Reason.URGENT)


def test_row_4_hands_over_when_nobody_is_free_and_never_books() -> None:
    nobody = hand_over(Reason.URGENT_NOBODY_FREE)
    assert run(URGENT, "A", A=at(2, 10, 30)) == nobody
    assert run(URGENT) == nobody


def test_row_4_tries_the_own_requested_and_former_lawyer_first() -> None:
    assert run(replace(OWN, urgent=True), "A", "OWN") == connect("OWN", Reason.URGENT)
    requested = replace(URGENT, requested_lawyer="B")
    assert run(requested, "A", "B") == connect("B", Reason.URGENT)
    assert run(replace(PAST, urgent=True), "A", "OLD") == connect("OLD", Reason.URGENT)


def test_row_4_wins_over_row_5() -> None:
    # Row 5 would book the own lawyer at 11:00.
    case = replace(OWN, urgent=True)
    assert run(case, "OWN", "A", OWN=at(2, 11)) == connect("A", Reason.URGENT)
    assert run(case, "OWN", OWN=at(2, 11)) == hand_over(Reason.URGENT_NOBODY_FREE)


LATER = replace(NEED, not_before=at(2, 14))


@pytest.mark.parametrize("case", [NEW, OWN, PAST])
def test_row_4_hands_over_an_urgent_caller_who_asks_for_later(case: Case) -> None:
    assert case.need is not None
    later = replace(case, urgent=True, need=replace(case.need, not_before=at(2, 10, 1)))
    assert run(later, "A", "OWN", "OLD") == hand_over(Reason.URGENT_LATER)


@pytest.mark.parametrize("not_before", [None, at(2, 10), at(2, 9), at(1, 12)])
def test_row_4_connects_when_the_time_asked_for_is_not_later_than_now(
    not_before: datetime | None,
) -> None:
    case = replace(URGENT, need=replace(NEED, not_before=not_before))
    assert run(case, "A") == connect("A", Reason.URGENT)


def test_row_4_earlier_rows_still_win_over_asking_for_later() -> None:
    case = replace(URGENT, need=LATER, gate=Gate.HELD)
    assert run(case, "A") == hand_over(Reason.CONFLICT_HELD)


# An incomplete gate is not a clear one.


@pytest.mark.parametrize("case", [NEW, OWN, PAST, URGENT])
def test_an_incomplete_gate_hands_over(case: Case) -> None:
    incomplete = replace(case, gate=Gate.INCOMPLETE)
    assert run(incomplete, "A", "OWN", "OLD") == hand_over(Reason.NOT_CHECKED)


# Row 5.


def test_row_5_own_lawyer_if_free() -> None:
    assert run(OWN, "A", "OWN") == connect("OWN", Reason.OWN_LAWYER)


def test_row_5_else_their_slots_even_if_a_colleague_is_free() -> None:
    decision = run(OWN, "A", "OWN", OWN=at(2, 12))
    assert decision.slots == tuple(
        Slot("OWN", at(2, h, m)) for h, m in [(12, 0), (12, 30), (13, 0)]
    )
    assert decision.reason is Reason.OWN_LAWYER


def test_row_5_by_the_end_of_the_next_business_day_and_no_later() -> None:
    last = run(OWN, "A", "OWN", OWN=at(3, 16, 30))
    assert last.slots == (Slot("OWN", at(3, 16, 30)),)
    assert run(OWN, "A", "OWN", OWN=at(3, 16, 31)) == connect("A", Reason.COLLEAGUE)


def test_row_5_else_a_colleague_by_connecting_or_booking() -> None:
    assert run(OWN, "OWN", "A", OWN=NEVER) == connect("A", Reason.COLLEAGUE)
    booked = run(OWN, "OWN", "A", OWN=NEVER, A=at(2, 13))
    assert first_slot(booked) == (Reason.COLLEAGUE, Slot("A", at(2, 13)))


def test_row_5_a_colleague_is_never_the_own_lawyer_who_was_too_late() -> None:
    decision = run(OWN, "OWN", "A", OWN=at(5, 9), A=at(6, 9))
    assert {slot.lawyer_id for slot in decision.slots} == {"A"}
    assert run(OWN, "OWN", OWN=at(5, 9)) == hand_over(Reason.NOBODY_FOUND)


def test_row_5_own_lawyer_who_was_dropped_means_a_colleague() -> None:
    # On leave, for example: not among the candidates.
    assert run(OWN, "A") == connect("A", Reason.COLLEAGUE)


def test_row_5_friday_counts_monday_as_the_next_business_day() -> None:
    friday = at(6, 10)
    busy = calendar(OWN=at(9, 16, 30))
    decision = decide(OWN, ranked("OWN", "A"), busy, friday)
    assert first_slot(decision) == (Reason.OWN_LAWYER, Slot("OWN", at(9, 16, 30)))
    busy = calendar(OWN=at(9, 16, 31))
    assert decide(OWN, ranked("OWN", "A"), busy, friday) == connect("A", Reason.COLLEAGUE)


def test_row_5_counts_from_not_before() -> None:
    assert OWN.need is not None
    later = replace(OWN, need=replace(OWN.need, not_before=at(5, 13)))
    busy = calendar(OWN=at(6, 16, 30))
    decision = decide(later, ranked("OWN", "A"), busy, NOW)
    assert first_slot(decision) == (Reason.OWN_LAWYER, Slot("OWN", at(6, 16, 30)))
    decision = decide(later, ranked("OWN", "A"), calendar(OWN=at(6, 16, 31)), NOW)
    assert first_slot(decision) == (Reason.COLLEAGUE, Slot("A", at(5, 13)))


def test_a_caller_who_asked_for_later_is_not_connected_now() -> None:
    assert OWN.need is not None
    later = replace(OWN, need=replace(OWN.need, not_before=at(2, 14)))
    assert first_slot(run(later, "OWN")) == (Reason.OWN_LAWYER, Slot("OWN", at(2, 14)))
    earlier = replace(OWN, need=replace(OWN.need, not_before=at(2, 9)))
    assert run(earlier, "OWN") == connect("OWN", Reason.OWN_LAWYER)


def test_row_5_wins_over_the_requested_lawyer_who_is_first_among_colleagues() -> None:
    case = replace(OWN, requested_lawyer="B")
    assert run(case, "A", "B", "OWN") == connect("OWN", Reason.OWN_LAWYER)
    assert run(case, "A", "B", "OWN", OWN=NEVER) == connect("B", Reason.REQUESTED_LAWYER)


def test_own_lawyer_counts_only_on_their_own_matter() -> None:
    # A new problem uses the new-caller row, even if a lawyer is filled in.
    case = replace(OWN, relation=Relation.NEW)
    assert run(case, "A", "OWN") == connect("A", Reason.SUITABLE_LAWYER)


# Row 6.


def test_row_6_former_lawyer_first_if_free() -> None:
    assert run(PAST, "A", "OLD") == connect("OLD", Reason.FORMER_LAWYER)


def test_row_6_else_their_slot_by_the_end_of_the_next_business_day() -> None:
    decision = run(PAST, "A", "OLD", OLD=at(3, 16, 30))
    assert first_slot(decision) == (Reason.FORMER_LAWYER, Slot("OLD", at(3, 16, 30)))
    assert run(PAST, "A", "OLD", OLD=at(3, 16, 31)) == connect("A", Reason.SUITABLE_LAWYER)


def test_row_6_former_lawyer_who_is_not_suitable_is_ignored() -> None:
    assert run(PAST, "A") == connect("A", Reason.SUITABLE_LAWYER)


def test_row_6_is_for_past_clients_only() -> None:
    case = replace(PAST, relation=Relation.NEW)
    assert run(case, "A", "OLD") == connect("A", Reason.SUITABLE_LAWYER)


# Row 7, with a lawyer asked for by name.


def test_row_7_connects_the_best_ranked_lawyer_free_now() -> None:
    assert run(NEW, "A", "B") == connect("A", Reason.SUITABLE_LAWYER)
    assert run(NEW, "A", "B", A=at(2, 11)) == connect("B", Reason.SUITABLE_LAWYER)


def test_row_7_else_three_slots_by_time_then_rank() -> None:
    # One slot per start time, with the best-ranked lawyer free then.
    decision = run(NEW, "A", "B", "C", A=at(2, 12), B=at(2, 11, 30), C=at(2, 12))
    assert decision.slots == (
        Slot("B", at(2, 11, 30)),
        Slot("A", at(2, 12)),
        Slot("A", at(2, 12, 30)),
    )


def test_one_offer_never_holds_the_same_time_twice() -> None:
    for busy in ({"A": at(2, 12), "B": at(2, 12)}, {"A": at(3, 9), "B": at(2, 16)}):
        decision = run(NEW, "A", "B", **busy)
        starts = [slot.start for slot in decision.slots]
        assert len(starts) == 3
        assert starts == sorted(set(starts))


def test_two_free_times_are_still_two_slots() -> None:
    decision = run(NEW, "A", "B", A=at(13, 16), B=at(13, 16))
    assert decision.slots == (Slot("A", at(13, 16)), Slot("A", at(13, 16, 30)))


def test_row_7_books_however_late() -> None:
    decision = run(NEW, "A", A=at(12, 9))
    assert first_slot(decision) == (Reason.SUITABLE_LAWYER, Slot("A", at(12, 9)))


def test_requested_lawyer_goes_first() -> None:
    case = replace(NEW, requested_lawyer="B")
    assert run(case, "A", "B") == connect("B", Reason.REQUESTED_LAWYER)
    decision = run(case, "A", "B", B=at(3, 16, 30))
    assert first_slot(decision) == (Reason.REQUESTED_LAWYER, Slot("B", at(3, 16, 30)))


def test_requested_lawyer_who_is_too_late_or_not_suitable_is_row_7() -> None:
    case = replace(NEW, requested_lawyer="B")
    assert run(case, "A", "B", B=at(3, 16, 31)) == connect("A", Reason.SUITABLE_LAWYER)
    assert run(case, "A") == connect("A", Reason.SUITABLE_LAWYER)


def test_requested_lawyer_goes_before_the_former_one() -> None:
    case = replace(PAST, requested_lawyer="B")
    assert run(case, "A", "B", "OLD") == connect("B", Reason.REQUESTED_LAWYER)
    assert run(case, "A", "B", "OLD", B=NEVER) == connect("OLD", Reason.FORMER_LAWYER)


# Row 8.


@pytest.mark.parametrize("case", [NEW, OWN, PAST])
def test_row_8_nobody(case: Case) -> None:
    assert run(case) == hand_over(Reason.NOBODY_FOUND)
    everyone = {"A": NEVER, "OWN": NEVER, "OLD": NEVER}
    assert run(case, "A", "OWN", "OLD", **everyone) == hand_over(Reason.NOBODY_FOUND)


# Mutants.


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: held checked after urgent")
def test_mutant_held_checked_after_urgent(monkeypatch: pytest.MonkeyPatch) -> None:
    def cleared(case: Case) -> Case:
        return replace(case, gate=Gate.CLEAR) if case.urgent else case

    # Both checks see an urgent call as clear, so it reaches row 4 with the gate held.
    for check in (module._must_hand_over, module._not_ready):
        monkeypatch.setattr(module, check.__name__, lambda case, real=check: real(cleared(case)))
    assert run(replace(URGENT, gate=Gate.HELD), "A").outcome is Outcome.HANDOVER


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: no gate treated as clear")
@pytest.mark.parametrize("case", [NEW, OWN, PAST, URGENT])
def test_mutant_missing_gate_is_clear(case: Case, monkeypatch: pytest.MonkeyPatch) -> None:
    real = module._not_ready

    def trusting(unchecked: Case) -> Reason | None:
        return real(replace(unchecked, gate=unchecked.gate or Gate.CLEAR))

    monkeypatch.setattr(module, "_not_ready", trusting)
    test_no_gate_hands_over(case)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: repeated times kept")
def test_mutant_repeated_times_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "_one_per_start", lambda slots: list(slots))
    test_one_offer_never_holds_the_same_time_twice()


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: later ignored on urgent")
@pytest.mark.parametrize("case", [NEW, OWN, PAST])
def test_mutant_not_before_ignored_on_urgent(case: Case, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module._Desk, "_asked_for_later", lambda self: False)
    test_row_4_hands_over_an_urgent_caller_who_asks_for_later(case)
