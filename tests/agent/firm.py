"""An invented firm, and a caller who talks to the real agent with a scripted model."""

from collections.abc import Sequence
from datetime import date, datetime
from enum import Enum
from pathlib import Path
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.tools import BaseTool
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import Engine, insert, select

from receptionist.agent.assemble import build_agent
from receptionist.agent.context import CallContext
from receptionist.agent.firm import Firm
from receptionist.agent.turn import turn
from receptionist.data import schema
from receptionist.data.repositories import Repository
from receptionist.data.schema import Source, create_all, open_engine
from receptionist.domain.model import Area, Limits, PartyKind, PartyRole, Side, Topic
from tests.agent.fakes import ScriptedModel

NOW = datetime(2026, 11, 2, 10)  # a Monday
BORN = date(1980, 4, 17)
PHONE = "416-555-0142"
NEW_CALLER = "Quillon Xavierby"

PERSON, COMPANY = PartyKind.PERSON, PartyKind.COMPANY
EMPLOYEE, EMPLOYER = Side.EMPLOYEE, Side.EMPLOYER

# id, name, areas, active, accepting, busy until this hour on November 2
LAWYERS = [
    ("L001", "Rosalind Ferreira", [Area.FAMILY], True, False, 12),
    ("L002", "Tobias Vanterpool", [Area.EMPLOYMENT], True, True, 9),
    ("L003", "Grace Holloway", [Area.EMPLOYMENT], True, True, 11),
    ("L004", "Tobias Ferreira", [Area.FAMILY], True, True, 14),
    ("L005", "Mei Lo", [Area.EMPLOYMENT], True, True, 9),
    ("L006", "Esme Ostrander", [Area.CRIMINAL], False, True, 9),
    ("L007", "Bruno Castellane", [Area.WILLS], True, True, 13),
    ("L008", "Ingrid Solberg", [Area.WILLS], True, True, 13),
]
# id, name, kind, birth date, contact, phone
CLIENTS = [
    ("C001", "Zoe Marlowe", PERSON, BORN, None, "416-555-0101"),
    ("C002", "Acme Foods Inc.", COMPANY, None, "Nina Osgood", PHONE),
    ("C003", "Jana Holt", PERSON, date(1975, 1, 2), None, "416-555-0103"),
    ("C004", "Jane Holt", PERSON, date(1975, 1, 2), None, "416-555-0104"),
    ("C005", "Petra Quill", PERSON, date(1991, 9, 30), None, "416-555-0105"),
    ("C006", "Two Rivers Ltd.", COMPANY, None, "Wendell Abara", "416-555-0106"),
]
# id, client, lawyer, open, area, side, topic, adverse
MATTERS = [
    ("M001", "C001", "L001", True, Area.FAMILY, None, Topic.PARENTING, "Ivor Marlowe"),
    ("M002", "C002", "L005", True, Area.EMPLOYMENT, EMPLOYER, Topic.DISMISSAL, "Adam Quince"),
    ("M003", "C003", "L004", True, Area.FAMILY, None, Topic.DIVORCE, "Sven Holt"),
    ("M004", "C004", "L004", True, Area.FAMILY, None, Topic.DIVORCE, "Otto Holt"),
    ("M005", "C005", "L003", False, Area.EMPLOYMENT, EMPLOYEE, Topic.DISMISSAL, "Northwind Ltd."),
    ("M006", "C006", "L002", False, Area.EMPLOYMENT, EMPLOYEE, Topic.DISMISSAL, "Southwind Ltd."),
    ("M007", "C006", "L008", True, Area.WILLS, None, Topic.PROBATE, "Acme Food Ltd."),
]


def open_firm(path: Path) -> Engine:
    engine = open_engine(path)
    create_all(engine)
    with engine.begin() as connection:
        for lawyer_id, name, areas, active, accepting, busy_until in LAWYERS:
            row = {"lawyer_id": lawyer_id, "name": name, "areas": areas}
            connection.execute(
                insert(schema.lawyers), {**row, "active": active, "accepting": accepting}
            )
            for day, until in ((2, busy_until), (13, 9)):
                start, end = datetime(2026, 11, day, 8), datetime(2026, 11, day, until)
                entry = {"lawyer_id": lawyer_id, "start": start, "end": end}
                connection.execute(insert(schema.schedule_entries), entry)
        for client_id, name, kind, born, contact, phone in CLIENTS:
            row = {"client_id": client_id, "name": name, "kind": kind, "phone": phone}
            connection.execute(
                insert(schema.clients), {**row, "date_of_birth": born, "contact_name": contact}
            )
        for matter_id, client_id, lawyer_id, is_open, area, side, topic, adverse in MATTERS:
            row = {"matter_id": matter_id, "client_id": client_id, "lawyer_id": lawyer_id}
            row |= {"is_open": is_open, "area": area, "side": side, "topic": topic}
            connection.execute(insert(schema.matters), {**row, "opened": date(2026, 1, 5)})
            kind = COMPANY if adverse.endswith((".", "Foods")) else PERSON
            party = {"matter_id": matter_id, "name": adverse, "role": PartyRole.ADVERSE}
            connection.execute(
                insert(schema.parties), {**party, "kind": kind, "source": Source.FIELD}
            )
    return engine


# What the scripted model calls. Ids are unique, as a provider's are.

_next_id = 0


def use(tool: str, /, **args: Any) -> AIMessage:
    global _next_id
    _next_id += 1
    # As a provider sends them: an enum in a message would be stored as our own type.
    args = {k: v.value if isinstance(v, Enum) else v for k, v in args.items()}
    return AIMessage("", tool_calls=[{"name": tool, "args": args, "id": f"call-{_next_id}"}])


def together(*replies: AIMessage) -> AIMessage:
    """Several tool calls in one reply."""
    return AIMessage("", tool_calls=[call for reply in replies for call in reply.tool_calls])


def new_caller(name: str = NEW_CALLER) -> AIMessage:
    return use("identify_caller", kind="new", name=name)


def zoe() -> AIMessage:
    return use("identify_caller", kind="individual", name="Zoe Marlowe", dob=BORN.isoformat())


def wrong_zoe() -> AIMessage:
    return use("identify_caller", kind="individual", name="Zoe Marlowe", dob="1980-04-18")


def acme(**changed: Any) -> AIMessage:
    given = {"name": "Acme Foods", "contact": "Nina Osgood", "phone": PHONE, **changed}
    return use("identify_caller", kind="company", **given)


def check(*others: str) -> AIMessage:
    return use("check_conflict", other_parties=list(others))


def find(
    area: Area, topic: Topic = Topic.OTHER, side: Side | None = None, **more: Any
) -> AIMessage:
    return use("find_option", area=area, topic=topic, side=side, urgency="routine", **more)


def find_will(**more: Any) -> AIMessage:
    """Nobody is free before 13:00, so this offers slots: 13:00, 13:30 and 14:00."""
    return find(Area.WILLS, Topic.WILL_DRAFTING, **more)


def find_fired(**more: Any) -> AIMessage:
    """L002 is free now, so this offers to connect."""
    return find(Area.EMPLOYMENT, Topic.DISMISSAL, EMPLOYEE, **more)


def find_family(**more: Any) -> AIMessage:
    return find(Area.FAMILY, Topic.PARENTING, **more)


class Talk:
    """One call, through the same `turn` the terminal uses."""

    def __init__(
        self,
        engine: Engine,
        *,
        call_id: str = "call",
        limit_s: float = 20.0,
        middleware: Sequence[AgentMiddleware[Any, Any, Any]] | None = None,
        tools: Sequence[BaseTool] | None = None,
        now: datetime = NOW,
    ) -> None:
        self.engine = engine
        self.repository = Repository(engine)
        self.firm = Firm(self.repository, now, Limits())
        self.model = ScriptedModel(script=[])
        self.context = CallContext(call_id)
        self.limit_s = limit_s
        self.graph = build_agent(
            self.model, self.firm, InMemorySaver(), middleware=middleware, tools=tools
        )

    async def say(self, text: str, *script: AIMessage | str, heard: bool = True) -> str:
        """The caller says something. The model answers with the script."""
        self.model.script = list(script)
        reply = await turn(self.graph, self.context, text, self.limit_s)
        if heard:
            self.context.played_in_full(reply)
        return reply

    @property
    def unused(self) -> int:
        return len(self.model.script)

    @property
    def state(self) -> dict[str, Any]:
        config: Any = {"configurable": {"thread_id": self.context.call_id}}
        return self.graph.get_state(config).values

    @property
    def messages(self) -> list[BaseMessage]:
        return self.state["messages"]

    @property
    def results(self) -> list[Any]:
        """What each tool answered, in order."""
        return [m.content for m in self.messages if isinstance(m, ToolMessage)]

    def rows(self, table: Any) -> list[dict[str, Any]]:
        with self.engine.connect() as connection:
            found = connection.execute(select(table).order_by(table.c.id))
            return [dict(row._mapping) for row in found]

    @property
    def events(self) -> list[tuple[str, dict[str, Any]]]:
        return [(e["kind"], e["data"]) for e in self.rows(schema.events)]

    @property
    def outcome(self) -> tuple[str, str] | None:
        recorded = self.repository.outcome(self.context.call_id)
        return (recorded.outcome.value, recorded.reason.value) if recorded else None

    def option(self, time: str) -> str:
        """The id of the option that starts at this time, for example "13:00"."""
        return next(
            option_id
            for option_id, option in self.state["options"].items()
            if (option["start"] or "").endswith(f"T{time}:00")
        )
