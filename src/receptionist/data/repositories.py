"""What the rules read from the database, and the few things a call writes."""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Any

from sqlalchemy import Connection, Engine, func, insert, select
from sqlalchemy.exc import IntegrityError

from receptionist.data import schema
from receptionist.domain.availability import is_open_slot
from receptionist.domain.model import (
    Area,
    Calendar,
    ClientRecord,
    ConflictBook,
    Interval,
    Lawyer,
    Outcome,
    OwnMatter,
    PartyKind,
    PartyRole,
    PastMatter,
    Reason,
    Slot,
    StoredName,
    VerifiedClient,
)
from receptionist.domain.names import stored

# A kind and its data: ids and reasons, never a name from the database.
type Event = tuple[str, Mapping[str, Any]]


@dataclass(frozen=True, slots=True)
class Recorded:
    """The outcome a call has. On a repeat this is the first one, whatever was asked for."""

    outcome: Outcome
    reason: Reason
    slot: Slot | None = None
    lawyer_id: str | None = None


class Repository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def client_records(self) -> list[ClientRecord]:
        c = schema.clients.c
        with self._engine.connect() as connection:
            return [
                ClientRecord(
                    client_id=row.client_id,
                    name=stored(row.name, row.kind),
                    phone=row.phone,
                    date_of_birth=row.date_of_birth,
                    contact=stored(row.contact_name, PartyKind.PERSON)
                    if row.contact_name
                    else None,
                )
                for row in connection.execute(select(schema.clients).order_by(c.client_id))
            ]

    def conflict_book(self) -> ConflictBook:
        """Every name to compare with. Open and closed matters count."""
        c, p = schema.clients.c, schema.parties.c
        with self._engine.connect() as connection:
            clients = {stored(*row) for row in connection.execute(select(c.name, c.kind))}
            by_role: dict[PartyRole, set[StoredName]] = defaultdict(set)
            for name, kind, role in connection.execute(select(p.name, p.kind, p.role)):
                by_role[role].add(stored(name, kind))
        return ConflictBook(
            adverse=tuple(by_role[PartyRole.ADVERSE]),
            clients=tuple(clients | by_role[PartyRole.CLIENT]),
        )

    def own_matters(self, client_id: str) -> list[OwnMatter]:
        m, p = schema.matters.c, schema.parties.c
        parties: dict[str, list[StoredName]] = defaultdict(list)
        with self._engine.connect() as connection:
            theirs = (
                select(p.matter_id, p.name, p.kind)
                .join(schema.matters)
                .where(m.client_id == client_id)
            )
            for matter_id, name, kind in connection.execute(theirs):
                parties[matter_id].append(stored(name, kind))
            rows = connection.execute(
                select(schema.matters)
                .where(m.client_id == client_id)
                .order_by(m.opened.desc(), m.matter_id)
            )
            return [
                OwnMatter(
                    lawyer_id=row.lawyer_id,
                    area=row.area,
                    side=row.side,
                    topic=row.topic,
                    is_open=row.is_open,
                    opened=row.opened,
                    parties=tuple(parties[row.matter_id]),
                )
                for row in rows
            ]

    def verified_client(self, client_id: str) -> VerifiedClient:
        c = schema.clients.c
        with self._engine.connect() as connection:
            name, kind = connection.execute(
                select(c.name, c.kind).where(c.client_id == client_id)
            ).one()
        own = {party for matter in self.own_matters(client_id) for party in matter.parties}
        return VerifiedClient(stored(name, kind), tuple(own))

    def lawyers(self) -> list[Lawyer]:
        lawyer, m = schema.lawyers.c, schema.matters.c
        history: dict[str, list[PastMatter]] = defaultdict(list)
        with self._engine.connect() as connection:
            for row in connection.execute(select(m.lawyer_id, m.area, m.side, m.topic, m.opened)):
                history[row.lawyer_id].append(PastMatter(row.area, row.side, row.topic, row.opened))
            return [
                Lawyer(
                    lawyer_id=row.lawyer_id,
                    areas=frozenset(Area(area) for area in row.areas),
                    active=row.active,
                    accepting=row.accepting,
                    matters=tuple(history[row.lawyer_id]),
                )
                for row in connection.execute(select(schema.lawyers).order_by(lawyer.lawyer_id))
            ]

    def calendar(self) -> Calendar:
        with self._engine.connect() as connection:
            return _calendar(connection)

    def lawyer_names(self) -> dict[str, str]:
        c = schema.lawyers.c
        with self._engine.connect() as connection:
            rows = connection.execute(select(c.lawyer_id, c.name).order_by(c.lawyer_id))
            return {row.lawyer_id: row.name for row in rows}

    def practice_areas(self) -> list[Area]:
        """What the firm handles: the areas of its active lawyers."""
        c = schema.lawyers.c
        with self._engine.connect() as connection:
            areas = connection.scalars(select(c.areas).where(c.active))
            return sorted({Area(area) for listed in areas for area in listed})

    def outcome(self, call_id: str) -> Recorded | None:
        with self._engine.connect() as connection:
            return _outcome_of(connection, call_id)

    def count_events(self, call_id: str, kind: str) -> int:
        e = schema.events.c
        query = select(func.count()).select_from(schema.events)
        with self._engine.connect() as connection:
            return connection.scalar(query.where(e.call_id == call_id, e.kind == kind)) or 0

    def log(self, call_id: str, kind: str, data: Mapping[str, Any], now: datetime) -> None:
        """Append only, so a repeat adds a second row."""
        with self._writing() as connection, connection.begin():
            _insert_events(connection, call_id, [(kind, data)], now)

    # Each write below is one transaction, and a repeat returns the first outcome. The unique key
    # decides who is first, not a check before the insert.

    def connect(
        self,
        call_id: str,
        lawyer_id: str,
        reason: Reason,
        now: datetime,
        events: Sequence[Event] = (),
    ) -> Recorded:
        recorded = Recorded(Outcome.CONNECT, reason, lawyer_id=lawyer_id)
        return self._record(call_id, recorded, now, events)

    def book(
        self,
        call_id: str,
        lawyer_id: str,
        start: datetime,
        reason: Reason,
        now: datetime,
        events: Sequence[Event] = (),
    ) -> Recorded | None:
        """None if the slot is not there to be booked. The calendar check, the booking and its
        outcome are one transaction."""
        recorded = Recorded(Outcome.BOOK, reason, Slot(lawyer_id, start), lawyer_id)
        with self._writing() as connection:
            try:
                with connection.begin():
                    if _bookable(connection, lawyer_id, start):
                        # The unique keys, not a check before this, decide who gets the slot.
                        _insert_booking(connection, call_id, Slot(lawyer_id, start))
                        _insert_outcome(connection, call_id, recorded, now, events)
                        return recorded
            except IntegrityError:
                pass
            with connection.begin():
                return _outcome_of(connection, call_id)

    def redirect(self, call_id: str, now: datetime, events: Sequence[Event] = ()) -> Recorded:
        return self._record(call_id, Recorded(Outcome.REDIRECT, Reason.NOT_HANDLED), now, events)

    def hand_over(
        self, call_id: str, reason: Reason, now: datetime, events: Sequence[Event] = ()
    ) -> Recorded:
        """The handoff and the outcome, or only the handoff if the call has an outcome already."""
        with self._writing() as connection:
            recorded = Recorded(Outcome.HANDOVER, reason)
            try:
                with connection.begin():
                    _insert_outcome(connection, call_id, recorded, now, events)
                    _insert_handoff(connection, call_id, reason, now)
                    return recorded
            except IntegrityError:
                pass
            with connection.begin():
                _insert_events(connection, call_id, events, now)
            try:
                with connection.begin():
                    _insert_handoff(connection, call_id, reason, now)
            except IntegrityError:  # it has a handoff too
                pass
            return _must_have_outcome(connection, call_id)

    def _record(
        self, call_id: str, recorded: Recorded, now: datetime, events: Sequence[Event]
    ) -> Recorded:
        with self._writing() as connection:
            try:
                with connection.begin():
                    _insert_outcome(connection, call_id, recorded, now, events)
                return recorded
            except IntegrityError:
                with connection.begin():
                    if first := _outcome_of(connection, call_id):
                        return first
                raise

    def _writing(self) -> Connection:
        return self._engine.connect().execution_options(writing=True)


def _insert_outcome(
    connection: Connection,
    call_id: str,
    recorded: Recorded,
    now: datetime,
    events: Sequence[Event],
) -> None:
    start = recorded.slot.start if recorded.slot else None
    row = {
        "call_id": call_id,
        "at": now,
        "outcome": recorded.outcome,
        "reason": recorded.reason,
        "lawyer_id": recorded.lawyer_id,
        "start": start,
    }
    connection.execute(insert(schema.outcomes), row)
    outcome = {
        "outcome": recorded.outcome.value,
        "reason": recorded.reason.value,
        "lawyer_id": recorded.lawyer_id,
        "start": start.isoformat() if start else None,
    }
    _insert_events(connection, call_id, [*events, ("outcome", outcome)], now)


def _insert_booking(connection: Connection, call_id: str, slot: Slot) -> None:
    row = {"call_id": call_id, "lawyer_id": slot.lawyer_id, "start": slot.start}
    connection.execute(insert(schema.bookings), row)


def _insert_handoff(connection: Connection, call_id: str, reason: Reason, now: datetime) -> None:
    row = {"call_id": call_id, "at": now, "reason": reason.value}
    connection.execute(insert(schema.handoffs), row)


def _insert_events(
    connection: Connection, call_id: str, events: Sequence[Event], now: datetime
) -> None:
    for kind, data in events:
        row = {"call_id": call_id, "at": now, "kind": kind, "data": dict(data)}
        connection.execute(insert(schema.events), row)


def _outcome_of(connection: Connection, call_id: str) -> Recorded | None:
    o = schema.outcomes.c
    row = connection.execute(select(schema.outcomes).where(o.call_id == call_id)).first()
    if row is None:
        return None
    slot = Slot(row.lawyer_id, row.start) if row.start else None
    return Recorded(row.outcome, row.reason, slot, row.lawyer_id)


def _must_have_outcome(connection: Connection, call_id: str) -> Recorded:
    with connection.begin():
        recorded = _outcome_of(connection, call_id)
    assert recorded is not None  # the insert above was refused because it exists
    return recorded


def _bookable(connection: Connection, lawyer_id: str, start: datetime) -> bool:
    """An active lawyer, and a real slot over no calendar entry."""
    active = select(schema.lawyers.c.active).where(schema.lawyers.c.lawyer_id == lawyer_id)
    if not connection.scalar(active):
        return False
    entries_only = replace(_calendar(connection, lawyer_id), bookings={})
    return is_open_slot(lawyer_id, entries_only, start)


def _calendar(connection: Connection, lawyer_id: str | None = None) -> Calendar:
    e, b = schema.schedule_entries.c, schema.bookings.c
    span = connection.execute(select(func.min(e.start), func.max(e.end))).one()
    # An empty calendar covers no day, so nobody is ever free.
    first: date = span[0].date() if span[0] else date.max
    last: date = span[1].date() if span[1] else date.min

    entries: dict[str, list[Interval]] = defaultdict(list)
    busy = select(e.lawyer_id, e.start, e.end)
    for who, start, end in connection.execute(
        busy.where(e.lawyer_id == lawyer_id) if lawyer_id else busy
    ):
        entries[who].append(Interval(start, end))

    booked: dict[str, list[datetime]] = defaultdict(list)
    taken = select(b.lawyer_id, b.start)
    for who, start in connection.execute(
        taken.where(b.lawyer_id == lawyer_id) if lawyer_id else taken
    ):
        booked[who].append(start)

    return Calendar(
        first,
        last,
        {who: tuple(times) for who, times in entries.items()},
        {who: tuple(times) for who, times in booked.items()},
    )
