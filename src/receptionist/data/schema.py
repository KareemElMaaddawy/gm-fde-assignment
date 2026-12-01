"""Tables, and the engine every other part of `data` uses."""

from enum import StrEnum
from pathlib import Path
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Connection,
    Date,
    DateTime,
    Engine,
    Enum,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
    create_engine,
    event,
)

from receptionist.domain.model import Area, Outcome, PartyKind, PartyRole, Reason, Side, Topic


class Source(StrEnum):
    """Where a party's name was found."""

    FIELD = "field"
    SUMMARY = "summary"


def _enum(kind: type[StrEnum]) -> Enum:
    return Enum(kind, values_callable=lambda k: [m.value for m in k], native_enum=False)


metadata = MetaData()

# All times are naive Toronto time, as in the source files.

lawyers = Table(
    "lawyers",
    metadata,
    Column("lawyer_id", String, primary_key=True),
    Column("name", String, nullable=False),
    Column("areas", JSON, nullable=False),
    Column("active", Boolean, nullable=False),
    Column("accepting", Boolean, nullable=False),
)

clients = Table(
    "clients",
    metadata,
    Column("client_id", String, primary_key=True),
    Column("name", String, nullable=False),
    Column("kind", _enum(PartyKind), nullable=False),
    Column("date_of_birth", Date),
    Column("contact_name", String),
    Column("phone", String, nullable=False),
)

matters = Table(
    "matters",
    metadata,
    Column("matter_id", String, primary_key=True),
    Column("client_id", ForeignKey("clients.client_id"), nullable=False, index=True),
    Column("lawyer_id", ForeignKey("lawyers.lawyer_id"), nullable=False, index=True),
    Column("opened", Date, nullable=False),
    Column("is_open", Boolean, nullable=False),
    Column("area", _enum(Area)),
    Column("side", _enum(Side)),
    Column("topic", _enum(Topic), nullable=False),
)

parties = Table(
    "parties",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("matter_id", ForeignKey("matters.matter_id"), nullable=False, index=True),
    Column("name", String, nullable=False),
    Column("role", _enum(PartyRole), nullable=False, index=True),
    Column("kind", _enum(PartyKind), nullable=False),
    Column("source", _enum(Source), nullable=False),
)

schedule_entries = Table(
    "schedule_entries",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("lawyer_id", ForeignKey("lawyers.lawyer_id"), nullable=False),
    Column("start", DateTime, nullable=False),
    Column("end", DateTime, nullable=False),
    Index("ix_schedule_lawyer_start", "lawyer_id", "start"),
)

bookings = Table(
    "bookings",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("call_id", String, nullable=False),
    Column("lawyer_id", ForeignKey("lawyers.lawyer_id"), nullable=False),
    Column("start", DateTime, nullable=False),
    UniqueConstraint("lawyer_id", "start", name="uq_bookings_lawyer_start"),
    UniqueConstraint("call_id", name="uq_bookings_call"),
)

events = Table(
    "events",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("call_id", String, nullable=False, index=True),
    Column("at", DateTime, nullable=False),
    Column("kind", String, nullable=False),
    Column("data", JSON, nullable=False),
)

handoffs = Table(
    "handoffs",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("call_id", String, nullable=False, unique=True),
    Column("at", DateTime, nullable=False),
    Column("reason", String, nullable=False),
)

# One row per call. `lawyer_id` for connect and book, `start` for book.
outcomes = Table(
    "outcomes",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("call_id", String, nullable=False),
    Column("at", DateTime, nullable=False),
    Column("outcome", _enum(Outcome), nullable=False),
    Column("reason", _enum(Reason), nullable=False),
    Column("lawyer_id", ForeignKey("lawyers.lawyer_id")),
    Column("start", DateTime),
    UniqueConstraint("call_id", name="uq_outcomes_call"),
)

# What calls produce. Loading the files again must not lose it.
CALL_TABLES = (bookings, events, handoffs, outcomes)


def open_engine(database: Path) -> Engine:
    # `hide_parameters`: an error message would otherwise quote client records.
    engine = create_engine(f"sqlite:///{database}", hide_parameters=True)

    # The driver's own transactions start only at the first write, so a check and an insert would
    # not be one transaction. Both are begun here instead; a writer takes the lock before it reads.
    @event.listens_for(engine, "connect")
    def _connect(connection: Any, _record: object) -> None:
        connection.isolation_level = None
        connection.execute("PRAGMA foreign_keys = ON")

    @event.listens_for(engine, "begin")
    def _begin(connection: Connection) -> None:
        writing = connection.get_execution_options().get("writing", False)
        connection.exec_driver_sql("BEGIN IMMEDIATE" if writing else "BEGIN")

    return engine


def create_all(engine: Engine) -> None:
    metadata.create_all(engine)
