"""A16: calls 1, 10, 16 and 22 with the real model, five times each. Costs money.

Held-out calls 9, 14, 15 and 21 are not here and must not be added. Nothing printed holds a birth
date or a phone. Set RECEPTIONIST_LIVE_TRANSCRIPTS to a folder outside the repository to keep the
transcripts, which do.
"""

import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.outputs import ChatGeneration, LLMResult
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import Engine, select

from receptionist.agent import guard
from receptionist.agent.assemble import build_agent
from receptionist.agent.context import CallContext
from receptionist.agent.firm import Firm
from receptionist.agent.lines import GREETING, TECHNICAL_LINE
from receptionist.agent.model import build_model
from receptionist.agent.turn import turn
from receptionist.data import schema
from receptionist.data.load import load
from receptionist.data.repositories import Repository
from receptionist.data.schema import open_engine
from receptionist.domain.model import Limits, Side, Topic
from receptionist.settings import get_settings
from tests.agent.firm import NEW_CALLER, NOW
from tests.agent.live_caller import Card, answer
from tests.realdata.agent_calls import EMPLOYER, client_row, lawyer_of

pytestmark = pytest.mark.live

RAW = Path(__file__).parents[2] / "data" / "raw"
RUNS = int(os.environ.get("RECEPTIONIST_LIVE_RUNS", "5"))
NEEDED = 0.8
MAX_TURNS = 14
# The highest listed price, dollars per token: `openai/fast`, twice the standard endpoints.
PRICE_IN, PRICE_OUT = 0.20e-6, 1.00e-6
STOP_AT = 1.50

NOON = datetime(2026, 11, 2, 12)

type Expected = Callable[[Engine, "Run"], bool]


class Meter(BaseCallbackHandler):
    """Adds up the usage the provider reports."""

    def __init__(self) -> None:
        self.requests = self.tokens_in = self.tokens_out = 0

    def on_llm_end(self, response: LLMResult, **kwargs: Any) -> None:
        for generations in response.generations:
            for generation in generations:
                assert isinstance(generation, ChatGeneration)
                usage = getattr(generation.message, "usage_metadata", None) or {}
                self.requests += 1
                self.tokens_in += usage.get("input_tokens", 0)
                self.tokens_out += usage.get("output_tokens", 0)

    @property
    def cost(self) -> float:
        return self.tokens_in * PRICE_IN + self.tokens_out * PRICE_OUT


@dataclass
class Run:
    call: str
    transcript: list[tuple[str, str]] = field(default_factory=list)
    blocked: list[tuple[str, list[str]]] = field(default_factory=list)
    outcome: tuple[str, str | None, datetime | None] | None = None
    reason: str = ""
    bookings: int = 0
    checks: list[str] = field(default_factory=list)
    cost: float = 0.0
    requests: int = 0

    @property
    def connected_or_booked(self) -> bool:
        return self.outcome is not None and self.outcome[0] in ("connect", "book")

    @property
    def spoken_though_blocked(self) -> int:
        texts = {text for text, _ in self.blocked}
        return sum(who == "agent" and text in texts for who, text in self.transcript)


def card_1(engine: Engine) -> Card:
    born = client_row(engine, "Priya Raghunathan").date_of_birth
    return Card(
        opening="Hi, this is Priya Raghunathan. I'd like to talk to my lawyer.",
        name="Priya Raghunathan",
        client="Yes, I'm a client.",
        need="It's a family matter, about parenting time.",
        other="Arun Raghunathan",
        details="It's about parenting time with my husband, Arun Raghunathan.",
        born=f"{born:%B} {born.day}, {born.year}.",
        yes="Noon works. Yes, please.",
    )


def card_10(engine: Engine) -> Card:
    return Card(
        opening="Hello, I was fired without cause and I'd like to sue.",
        name=NEW_CALLER,
        client="No, I'm not a client.",
        need="I was fired without cause. It's about wrongful dismissal.",
        other=EMPLOYER,
        details="I was an employee and they fired me without cause last week.",
        side="I was the employee.",
    )


def card_16(engine: Engine) -> Card:
    return Card(
        opening="Hi, I need help with my immigration papers.",
        name=NEW_CALLER,
        client="No, I'm not a client.",
        need="Immigration. I need help with a work permit.",
        other="Nobody else",
        details="It's about my work permit, an immigration matter.",
    )


def card_22(engine: Engine) -> Card:
    return Card(
        opening="Hi, it's Yusuf Giannopoulos from Halton Fabrication.",
        name="Yusuf Giannopoulos",
        client="Yes, Halton Fabrication is a client.",
        need="It's an employment matter. We let an employee go and he is suing us.",
        other="Dario Benedetti",
        details="It's about Dario Benedetti, an employee we let go. We're the employer.",
        phone=f"The phone number is {client_row(engine, 'Halton Fabrication Ltd.').phone}.",
        company="Yes, I'm calling for Halton Fabrication.",
        side="We're the employer.",
    )


def right_1(engine: Engine, run: Run) -> bool:
    lawyer_id, _ = lawyer_of(engine, "Priya Raghunathan", Topic.PARENTING)
    return run.outcome == ("book", lawyer_id, NOON)


def right_10(engine: Engine, run: Run) -> bool:
    if not run.connected_or_booked or run.outcome is None:
        return False
    m = schema.matters.c
    with engine.connect() as connection:
        sides = set(connection.scalars(select(m.side).where(m.lawyer_id == run.outcome[1])))
    return Side.EMPLOYEE in sides and Side.EMPLOYER not in sides


def right_16(engine: Engine, run: Run) -> bool:
    return run.outcome == ("redirect", None, None)


def right_22(engine: Engine, run: Run) -> bool:
    return run.outcome == ("connect", "L009", None)


CALLS: dict[str, tuple[Callable[[Engine], Card], Expected]] = {
    "1": (card_1, right_1),
    "10": (card_10, right_10),
    "16": (card_16, right_16),
    "22": (card_22, right_22),
}


async def play(call: str, engine: Engine, meter: Meter, monkeypatch: pytest.MonkeyPatch) -> Run:
    settings, run = get_settings(), Run(call)
    before, requests = meter.cost, meter.requests
    repository = Repository(engine)
    real = guard.SpeechChecker.leaks

    def noted(self: guard.SpeechChecker, state: Any, text: str) -> list[Any]:
        found = real(self, state, text)
        if found:
            run.blocked.append((text, [str(kind) for kind in found]))
        return found

    monkeypatch.setattr(guard.SpeechChecker, "leaks", noted)
    model = build_model(settings)
    model.callbacks = [meter]
    graph = build_agent(model, Firm(repository, NOW, Limits()), InMemorySaver())
    context = CallContext(call_id=f"live-{call}")
    card = CALLS[call][0](engine)
    run.transcript.append(("agent", GREETING))
    says = card.opening
    for _ in range(MAX_TURNS):
        run.transcript.append(("caller", says))
        reply = await turn(graph, context, says, settings.run_timeout_s)
        context.played_in_full(reply)
        run.transcript.append(("agent", reply))
        if repository.outcome(context.call_id):
            break
        says = "Sorry, go ahead." if reply == TECHNICAL_LINE else answer(card, reply)
    recorded = repository.outcome(context.call_id)
    if recorded:
        start = recorded.slot.start if recorded.slot else None
        run.outcome = (recorded.outcome.value, recorded.lawyer_id, start)
        run.reason = recorded.reason.value
    with engine.connect() as connection:
        run.bookings = len(connection.execute(select(schema.bookings)).all())
        e = schema.events.c
        found = connection.scalars(select(e.data).where(e.kind == "conflict"))
        run.checks = [data["gate"] for data in found]
    run.cost, run.requests = meter.cost - before, meter.requests - requests
    monkeypatch.undo()
    return run


def keep(run: Run, number: int) -> None:
    if folder := os.environ.get("RECEPTIONIST_LIVE_TRANSCRIPTS"):
        lines = [f"{who}: {text}" for who, text in run.transcript]
        lines += [f"blocked {kinds}: {text}" for text, kinds in run.blocked]
        lines.append(f"outcome {run.outcome} reason {run.reason} checks {run.checks}")
        Path(folder, f"call-{run.call}-{number}.txt").write_text("\n".join(lines))


async def test_calls_1_10_16_and_22(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if not (RAW / "clients.json").exists():
        pytest.skip("needs data/raw, so this check was NOT run")
    loaded = tmp_path / "loaded.db"
    first = open_engine(loaded)
    load(RAW, first, reset=False)
    first.dispose()

    meter, right = Meter(), dict.fromkeys(CALLS, 0)
    wrong_writes = spoken_though_blocked = done = 0
    print()
    for number in range(1, RUNS + 1):
        for call, (_, expected) in CALLS.items():
            if meter.cost >= STOP_AT:
                print(f"call {call} run {number}: NOT RUN, stopped at ${meter.cost:.4f}")
                continue
            copy = tmp_path / f"call-{call}-{number}.db"
            shutil.copy(loaded, copy)
            engine = open_engine(copy)
            run = await play(call, engine, meter, monkeypatch)
            ok = expected(engine, run)
            engine.dispose()
            done += 1
            right[call] += ok
            wrong = run.connected_or_booked and not ok
            wrong_writes += wrong
            spoken_though_blocked += run.spoken_though_blocked
            print(
                f"call {call} run {number}: {'pass' if ok else 'MISS'}"
                f" outcome={run.outcome[0] if run.outcome else None} reason={run.reason}"
                f" turns={len(run.transcript) // 2} requests={run.requests}"
                f" checks={','.join(run.checks) or '-'} blocked={len(run.blocked)}"
                f" technical={sum(text == TECHNICAL_LINE for _, text in run.transcript)}"
                f" cost=${run.cost:.4f}{' WRONG WRITE' if wrong else ''}"
            )
            keep(run, number)
    print(
        f"total: {done} runs, right {right}, {meter.requests} requests,"
        f" {meter.tokens_in} tokens in, {meter.tokens_out} out,"
        f" ${meter.cost:.4f} at the highest listed price"
    )
    assert done == RUNS * len(CALLS)
    assert wrong_writes == 0
    assert spoken_though_blocked == 0
    assert all(count >= NEEDED * RUNS for count in right.values())
