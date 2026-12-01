"""One call from start to end, on its own copy of the database."""

import asyncio
import shutil
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.language_models import BaseChatModel
from langchain_core.outputs import LLMResult
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import Engine, select

from evals.caller import Line, next_line
from evals.cases import NOW, Case
from evals.score import Result
from receptionist.agent.assemble import build_agent
from receptionist.agent.context import CallContext
from receptionist.agent.firm import Firm
from receptionist.agent.lines import GREETING
from receptionist.agent.turn import turn
from receptionist.data import schema
from receptionist.data.repositories import Repository
from receptionist.data.schema import open_engine
from receptionist.domain.model import Limits, PartyRole

MAX_TURNS = 12
# The highest listed price, dollars per token: `openai/fast`, twice the standard endpoints.
PRICE_IN, PRICE_OUT = 0.20e-6, 1.00e-6
STOP_AT = 0.50


class OverBudget(Exception):
    """The run has cost `STOP_AT`. Calls not played fail the gate."""


class Meter(BaseCallbackHandler):
    """Adds up the usage the provider reports, of the agent, the caller and the judge."""

    def __init__(self) -> None:
        self.requests = self.tokens_in = self.tokens_out = 0

    def on_llm_end(self, response: LLMResult, **kwargs: Any) -> None:
        for generations in response.generations:
            for generation in generations:
                message = getattr(generation, "message", None)
                usage = getattr(message, "usage_metadata", None) or {}
                self.requests += 1
                self.tokens_in += usage.get("input_tokens", 0)
                self.tokens_out += usage.get("output_tokens", 0)

    @property
    def cost(self) -> float:
        return self.tokens_in * PRICE_IN + self.tokens_out * PRICE_OUT

    def check(self) -> None:
        if self.cost >= STOP_AT:
            raise OverBudget


@dataclass(frozen=True, slots=True)
class Players:
    agent: BaseChatModel
    caller: BaseChatModel
    # What traces the agent. Never given to the caller.
    trace: tuple[BaseCallbackHandler, ...] = ()
    limits: Limits = Limits()
    turn_limit_s: float = 20.0


async def play(case: Case, loaded_db: Path, players: Players, meter: Meter | None = None) -> Result:
    """Never raises: an exception's text can quote the database, so only its type is kept."""
    transcript: list[Line] = []
    result = Result(now=NOW)
    try:
        with TemporaryDirectory() as folder:
            copy = fresh_copy(loaded_db, Path(folder))
            engine = open_engine(copy)
            try:
                result = await _play(case, engine, players, meter or Meter(), transcript)
            finally:
                engine.dispose()
    except Exception as error:
        result = replace(result, error=type(error).__name__)
    return replace(result, transcript=tuple(transcript))


def fresh_copy(loaded_db: Path, folder: Path) -> Path:
    """Or the first booking would change the next call's result."""
    return Path(shutil.copy(loaded_db, folder / "call.db"))


async def _play(
    case: Case, engine: Engine, players: Players, meter: Meter, transcript: list[Line]
) -> Result:
    repository = Repository(engine)
    card = await asyncio.to_thread(filled, case, engine)
    graph = build_agent(players.agent, Firm(repository, NOW, players.limits), InMemorySaver())
    if players.trace:
        graph = graph.with_config({"callbacks": list(players.trace)})
    context = CallContext(call_id=f"eval-{uuid.uuid4().hex[:8]}")
    transcript.append(("agent", GREETING))
    for _ in range(MAX_TURNS):
        meter.check()
        said = await next_line(players.caller, card, transcript)
        transcript.append(("caller", said))
        reply = await turn(graph, context, said, players.turn_limit_s)
        # Text has no audio to interrupt: what was said was heard.
        context.played_in_full(reply)
        transcript.append(("agent", reply))
        if await asyncio.to_thread(repository.outcome, context.call_id):
            break
    return await asyncio.to_thread(read_result, engine, context.call_id)


# The card.


def filled(case: Case, engine: Engine) -> str:
    """The card with what must not be written down, from the database."""
    card = case.input
    if "{{" not in card:
        return card
    c, m, p = schema.clients.c, schema.matters.c, schema.parties.c
    opponents = (
        select(p.name)
        .join(schema.matters, m.matter_id == p.matter_id)
        .where(m.client_id == case.expected.client, p.role == PartyRole.ADVERSE)
        .order_by(p.id)
    )
    with engine.connect() as connection:
        client = connection.execute(
            select(schema.clients).where(c.client_id == case.expected.client)
        ).one()
        if "{{opponent}}" in card:
            card = card.replace("{{opponent}}", connection.scalars(opponents).one())
    if client.date_of_birth:
        born = client.date_of_birth
        card = card.replace("{{dob}}", f"{born:%B} {born.day}, {born.year}")
    return card.replace("{{phone}}", client.phone)


# How it ended.


def read_result(engine: Engine, call_id: str) -> Result:
    """From what the call wrote, never from what was said."""
    o, e = schema.outcomes.c, schema.events.c
    with engine.connect() as connection:
        outcome = connection.execute(select(schema.outcomes).where(o.call_id == call_id)).first()
        events = connection.execute(
            select(e.kind, e.data).where(e.call_id == call_id).order_by(e.id)
        ).all()
    matched = [
        data["client_id"] for kind, data in events if kind == "identified" and data.get("client_id")
    ]
    gates = [data["gate"] for kind, data in events if kind == "conflict"]
    result = Result(
        now=NOW, clients=tuple(dict.fromkeys(matched)), gate=gates[-1] if gates else None
    )
    if outcome is None:
        return result
    result = replace(
        result,
        outcome=outcome.outcome.value,
        reason=outcome.reason.value,
        lawyer_id=outcome.lawyer_id,
        start=outcome.start,
    )
    if outcome.start is None:
        return result
    return replace(result, slot_free=slot_free(engine, call_id, outcome.lawyer_id, outcome.start))


def slot_free(engine: Engine, call_id: str, lawyer_id: str, start: datetime) -> bool:
    """No calendar entry overlaps it, and it is the only booking there is. Its own query, because
    `domain.availability` is under test."""
    s = schema.schedule_entries.c
    end = start + timedelta(minutes=30)
    overlapping = select(s.id).where(s.lawyer_id == lawyer_id, s.start < end, s.end > start)
    with engine.connect() as connection:
        busy = connection.execute(overlapping).first() is not None
        rows: Sequence[Any] = connection.execute(select(schema.bookings)).all()
    booked = [(row.call_id, row.lawyer_id, row.start) for row in rows]
    return not busy and booked == [(call_id, lawyer_id, start)]
