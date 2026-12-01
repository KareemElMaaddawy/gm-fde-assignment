"""What the rules read from the database, and the one thing they write."""

from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, datetime
from enum import StrEnum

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
    OwnMatter,
    PartyKind,
    PartyRole,
    PastMatter,
    Slot,
    StoredName,
    VerifiedClient,
)
from receptionist.domain.names import stored


class BookStatus(StrEnum):
    BOOKED = "booked"
    TAKEN = "taken"


@dataclass(frozen=True, slots=True)
class BookResult:
    status: BookStatus
    # What this call has booked. On a repeat this is the first booking, whatever was asked for.
    slot: Slot | None = None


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

    def book(self, call_id: str, lawyer_id: str, start: datetime) -> BookResult:
        """Book once per call. The calendar check and the insert are one transaction."""
        row = {"call_id": call_id, "lawyer_id": lawyer_id, "start": start}
        with self._engine.connect().execution_options(writing=True) as connection:
            try:
                with connection.begin():
                    if _bookable(connection, lawyer_id, start):
                        # The unique keys, not a check before this, decide who gets the slot.
                        connection.execute(insert(schema.bookings), row)
                        return BookResult(BookStatus.BOOKED, Slot(lawyer_id, start))
            except IntegrityError:
                pass
            with connection.begin():
                first = _booked_by(connection, call_id)
        return BookResult(BookStatus.BOOKED if first else BookStatus.TAKEN, first)


def _bookable(connection: Connection, lawyer_id: str, start: datetime) -> bool:
    """An active lawyer, and a real slot over no calendar entry."""
    active = select(schema.lawyers.c.active).where(schema.lawyers.c.lawyer_id == lawyer_id)
    if not connection.scalar(active):
        return False
    entries_only = replace(_calendar(connection, lawyer_id), bookings={})
    return is_open_slot(lawyer_id, entries_only, start)


def _booked_by(connection: Connection, call_id: str) -> Slot | None:
    b = schema.bookings.c
    row = connection.execute(select(b.lawyer_id, b.start).where(b.call_id == call_id)).first()
    return Slot(row.lawyer_id, row.start) if row else None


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
