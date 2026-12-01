"""Load `data/raw/*.json` into the database."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError
from sqlalchemy import Connection, Engine, func, insert, select

from receptionist.data import schema
from receptionist.data.classify import adverse_names, classify, insurer_name
from receptionist.data.schema import Source
from receptionist.domain.model import SIDES, Area, PartyKind, PartyRole, Topic
from receptionist.domain.names import has_legal_suffix, party_kind, words

type Row = dict[str, Any]


class LoadError(Exception):
    """Safe to print: never holds a value from the files."""


class _Raw(BaseModel):
    # An error would otherwise quote the record.
    model_config = ConfigDict(hide_input_in_errors=True)


class RawLawyer(_Raw):
    lawyer_id: str
    name: str
    practice_areas: list[Area]
    status: Literal["active", "on_leave"]
    accepting_new_clients: bool


class RawParties(_Raw):
    adverse: list[str]
    other: list[str]


class RawMatter(_Raw):
    matter_id: str
    lawyer_id: str
    opened: date
    status: Literal["open", "closed"]
    parties: RawParties
    summary: str


class RawClient(_Raw):
    client_id: str
    type: Literal["individual", "corporation"]
    name: str
    date_of_birth: date | None = None
    contact_name: str | None = None
    phone: str
    matters: list[RawMatter]


class RawEntry(_Raw):
    lawyer_id: str
    start: datetime
    end: datetime


class RawSchedule(_Raw):
    entries: list[RawEntry]


@dataclass(frozen=True, slots=True)
class LoadReport:
    """Counts and ids. Never names."""

    counts: dict[str, int]
    parties_by_role: dict[PartyRole, int]
    adverse_from_summary: int
    no_area: list[str] = field(default_factory=list)
    no_side: list[str] = field(default_factory=list)
    no_topic: list[str] = field(default_factory=list)

    @property
    def errors(self) -> int:
        return len(self.no_area) + len(self.no_side)


def load(raw_dir: Path, engine: Engine, *, reset: bool) -> LoadReport:
    """Replace what the files provide, in one transaction.

    Bookings, events and handoffs come from calls. If there are any, nothing happens without
    `reset`, which deletes them too.
    """
    raw_lawyers = _read(raw_dir / "lawyers.json", list[RawLawyer])
    raw_clients = _read(raw_dir / "clients.json", list[RawClient])
    schedule = _read(raw_dir / "schedule.json", RawSchedule)

    matter_rows = _matter_rows(raw_clients)
    party_rows = _party_rows(raw_clients)
    rows: list[tuple[Any, list[Row]]] = [
        (schema.lawyers, [_lawyer_row(lawyer) for lawyer in raw_lawyers]),
        (schema.clients, [_client_row(client) for client in raw_clients]),
        (schema.matters, matter_rows),
        (schema.parties, party_rows),
        (schema.schedule_entries, [entry.model_dump() for entry in schedule.entries]),
    ]
    schema.create_all(engine)
    with engine.connect().execution_options(writing=True) as connection, connection.begin():
        if not reset:
            _refuse_if_used(connection)
        for table in reversed(schema.metadata.sorted_tables):
            connection.execute(table.delete())
        for table, values in rows:
            if values:
                connection.execute(insert(table), values)
    return _report(rows, matter_rows, party_rows)


def _read[T](path: Path, kind: type[T]) -> T:
    try:
        return TypeAdapter(kind).validate_python(json.loads(path.read_text()))
    except (OSError, json.JSONDecodeError) as error:
        raise LoadError(f"{path.name}: {type(error).__name__}") from None
    except ValidationError as error:
        raise LoadError(f"{path.name}: {error.error_count()} invalid values") from None


def _refuse_if_used(connection: Connection) -> None:
    for table in schema.CALL_TABLES:
        if connection.scalar(select(func.count()).select_from(table)):
            raise LoadError(f"{table.name} is not empty. Use --reset to delete what calls wrote")


def _lawyer_row(lawyer: RawLawyer) -> Row:
    return {
        "lawyer_id": lawyer.lawyer_id,
        "name": lawyer.name,
        "areas": [area.value for area in lawyer.practice_areas],
        "active": lawyer.status == "active",
        "accepting": lawyer.accepting_new_clients,
    }


def _client_row(client: RawClient) -> Row:
    return {
        "client_id": client.client_id,
        "name": client.name,
        "kind": PartyKind.PERSON if client.type == "individual" else PartyKind.COMPANY,
        "date_of_birth": client.date_of_birth,
        "contact_name": client.contact_name,
        "phone": client.phone,
    }


def _matter_rows(raw_clients: list[RawClient]) -> list[Row]:
    rows = []
    for client in raw_clients:
        for matter in client.matters:
            read = classify(matter.summary)
            rows.append(
                {
                    "matter_id": matter.matter_id,
                    "client_id": client.client_id,
                    "lawyer_id": matter.lawyer_id,
                    "opened": matter.opened,
                    "is_open": matter.status == "open",
                    "area": read.area,
                    "side": read.side,
                    "topic": read.topic,
                }
            )
    return rows


def _party_rows(raw_clients: list[RawClient]) -> list[Row]:
    endings = _company_endings(raw_clients)
    rows: list[Row] = []

    def add(matter_id: str, name: str, role: PartyRole, kind: PartyKind, source: Source) -> None:
        rows.append(
            {"matter_id": matter_id, "name": name, "role": role, "kind": kind, "source": source}
        )

    for client in raw_clients:
        for matter in client.matters:
            listed = matter.parties
            for name in listed.adverse:
                kind = party_kind(name, endings)
                add(matter.matter_id, name, PartyRole.ADVERSE, kind, Source.FIELD)
            for name in listed.other:
                kind = party_kind(name, endings)
                add(matter.matter_id, name, PartyRole.OTHER, kind, Source.FIELD)
            for name in _only_in_summary(matter):
                kind = party_kind(name, endings)
                add(matter.matter_id, name, PartyRole.ADVERSE, kind, Source.SUMMARY)
            if insurer := insurer_name(matter.summary):
                add(
                    matter.matter_id,
                    insurer,
                    PartyRole.CLIENT,
                    PartyKind.COMPANY,
                    Source.SUMMARY,
                )
    return rows


def _only_in_summary(matter: RawMatter) -> list[str]:
    if not matter.parties.adverse:
        return []
    listed = {words(name) for name in matter.parties.adverse}
    new = {words(name): name for name in adverse_names(matter.summary)}
    return [name for key, name in new.items() if key not in listed]


def _company_endings(raw_clients: list[RawClient]) -> set[str]:
    """Last words of names that are certainly companies: company clients, and legal suffixes."""
    names = {client.name for client in raw_clients if client.type == "corporation"}
    for client in raw_clients:
        for matter in client.matters:
            listed = [*matter.parties.adverse, *matter.parties.other]
            names |= {name for name in listed if has_legal_suffix(name)}
    return {parts[-1] for parts in map(words, names) if parts}


def _report(
    rows: list[tuple[Any, list[Row]]], matter_rows: list[Row], party_rows: list[Row]
) -> LoadReport:
    return LoadReport(
        counts={table.name: len(values) for table, values in rows},
        parties_by_role={
            role: sum(row["role"] is role for row in party_rows) for role in PartyRole
        },
        adverse_from_summary=sum(
            row["role"] is PartyRole.ADVERSE and row["source"] is Source.SUMMARY
            for row in party_rows
        ),
        no_area=_ids(matter_rows, lambda row: row["area"] is None),
        no_side=_ids(matter_rows, lambda row: row["area"] in SIDES and row["side"] is None),
        no_topic=_ids(matter_rows, lambda row: row["topic"] is Topic.OTHER),
    )


def _ids(rows: list[Row], wanted: Callable[[Row], bool]) -> list[str]:
    return sorted(row["matter_id"] for row in rows if wanted(row))
