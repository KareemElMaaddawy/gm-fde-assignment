"""What happens to a call. Spec 5: the first row that matches wins."""

from collections.abc import Sequence
from datetime import datetime

from receptionist.domain.availability import free_now, next_business_day, next_slots
from receptionist.domain.model import (
    SIDES,
    Calendar,
    Case,
    Decision,
    Gate,
    Need,
    Outcome,
    Ranked,
    Reason,
    Relation,
    Slot,
)

OFFERED = 3


def decide(case: Case, ranked: Ranked, calendar: Calendar, now: datetime) -> Decision:
    if reason := _must_hand_over(case):  # rows 1 and 2
        return _hand_over(reason)
    if not case.handled:  # row 3
        return Decision(Outcome.REDIRECT, Reason.NOT_HANDLED)
    if reason := _not_ready(case):
        return _hand_over(reason)
    assert case.need is not None  # _not_ready hands over without one
    desk = _Desk(case, case.need, ranked, calendar, now)
    if case.urgent:  # row 4
        return desk.urgent()
    return desk.own_lawyer() or desk.preferred() or desk.anyone()  # rows 5 to 8


def _must_hand_over(case: Case) -> Reason | None:
    if case.danger:
        return Reason.DANGER
    if case.asks_for_person:
        return Reason.ASKED_FOR_PERSON
    if case.gate is Gate.HELD:
        return Reason.CONFLICT_HELD
    if case.name_unclear:
        return Reason.NAME_UNCLEAR
    if case.identity_failed:
        return Reason.IDENTITY_FAILED
    if not case.seeks_legal_help:
        return Reason.NOT_LEGAL_HELP
    return None


def _not_ready(case: Case) -> Reason | None:
    """Fail closed: without a clear gate, a side or a matter, nobody is connected or booked."""
    if case.gate is not Gate.CLEAR:
        return Reason.NOT_CHECKED
    if case.relation is Relation.MATTER_UNCLEAR:
        return Reason.MATTER_UNCLEAR
    if case.need is None:
        return Reason.NEED_UNCLEAR
    if case.need.area in SIDES and case.need.side not in SIDES[case.need.area]:
        return Reason.NEED_UNCLEAR
    if case.relation is Relation.OWN_MATTER and case.need.own_lawyer is None:
        return Reason.MATTER_UNCLEAR
    return None


def _hand_over(reason: Reason) -> Decision:
    return Decision(Outcome.HANDOVER, reason)


class _Desk:
    """Rows 4 to 8: who is there for a caller who may be connected or booked."""

    def __init__(
        self, case: Case, need: Need, ranked: Ranked, calendar: Calendar, now: datetime
    ) -> None:
        self._calendar = calendar
        self._now = now
        self._start = max(now, need.not_before or now)
        self._candidates = [candidate.lawyer_id for candidate in ranked.candidates]
        self._own = need.own_lawyer if case.relation is Relation.OWN_MATTER else None
        wanted = [
            (case.requested_lawyer, Reason.REQUESTED_LAWYER),
            (
                case.former_lawyer if case.relation is Relation.PAST else None,
                Reason.FORMER_LAWYER,
            ),
        ]
        # Asked for by name, or former, only if they pass the same filters.
        self._preferred = [(who, why) for who, why in wanted if who in self._candidates]

    def urgent(self) -> Decision:
        # Connecting now would ignore what they asked for, and booking would treat it as routine.
        if self._asked_for_later():
            return _hand_over(Reason.URGENT_LATER)
        first = [self._own, *(who for who, _ in self._preferred)]
        order = [who for who in first if who in self._candidates] + self._candidates
        for lawyer_id in order:
            if lawyer_id and free_now(lawyer_id, self._calendar, self._now):
                return Decision(Outcome.CONNECT, Reason.URGENT, lawyer_id)
        return _hand_over(Reason.URGENT_NOBODY_FREE)

    def own_lawyer(self) -> Decision | None:
        if self._own is None or self._own not in self._candidates:
            return None
        return self._one_lawyer(self._own, Reason.OWN_LAWYER)

    def preferred(self) -> Decision | None:
        for lawyer_id, reason in self._preferred:
            if found := self._one_lawyer(lawyer_id, reason):
                return found
        return None

    def anyone(self) -> Decision:
        others = [lawyer_id for lawyer_id in self._candidates if lawyer_id != self._own]
        reason = Reason.COLLEAGUE if self._own else Reason.SUITABLE_LAWYER
        for lawyer_id in others:
            if self._can_connect(lawyer_id):
                return Decision(Outcome.CONNECT, reason, lawyer_id)
        if slots := self._earliest(others):
            return Decision(Outcome.BOOK, reason, slots=slots)
        return _hand_over(Reason.NOBODY_FOUND)

    def _one_lawyer(self, lawyer_id: str, reason: Reason) -> Decision | None:
        """Connect if free, else their slots by the end of the next business day, else nothing."""
        if self._can_connect(lawyer_id):
            return Decision(Outcome.CONNECT, reason, lawyer_id)
        last = next_business_day(self._start.date())
        starts = next_slots(lawyer_id, self._calendar, self._start, OFFERED)
        slots = tuple(Slot(lawyer_id, start) for start in starts if start.date() <= last)
        return Decision(Outcome.BOOK, reason, slots=slots) if slots else None

    def _can_connect(self, lawyer_id: str) -> bool:
        # A caller who asked for a later time is not put through now.
        return not self._asked_for_later() and free_now(lawyer_id, self._calendar, self._now)

    def _asked_for_later(self) -> bool:
        return self._start > self._now

    def _earliest(self, lawyer_ids: Sequence[str]) -> tuple[Slot, ...]:
        """By time, and at each time the best-ranked lawyer."""
        slots = [
            (start, rank, lawyer_id)
            for rank, lawyer_id in enumerate(lawyer_ids)
            for start in next_slots(lawyer_id, self._calendar, self._start, OFFERED)
        ]
        ordered = [Slot(lawyer_id, start) for start, _, lawyer_id in sorted(slots)]
        return tuple(_one_per_start(ordered)[:OFFERED])


def _one_per_start(slots: Sequence[Slot]) -> list[Slot]:
    """The first slot at each time, so that "noon" never means two different lawyers."""
    first: dict[datetime, Slot] = {}
    for slot in slots:
        first.setdefault(slot.start, slot)
    return list(first.values())
