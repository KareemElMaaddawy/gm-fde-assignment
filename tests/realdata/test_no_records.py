"""A11: nothing from the database reaches the model or is stored, unless the caller said it.

Counts and kinds only: an assertion never shows a name.
"""

import json
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any

import pytest
from langchain_core.messages import ToolMessage
from langchain_core.utils.function_calling import convert_to_openai_tool
from sqlalchemy import Engine, select

from receptionist.agent import tools
from receptionist.agent.tools import build_tools
from receptionist.data import schema
from receptionist.domain.model import PartyKind
from receptionist.domain.names import stored
from tests.realdata.agent_calls import CALLS, REFUSED, Played, play

# A state value that came from us: what LangGraph and LangChain add themselves is not checked.
PLAIN = (str, int, float, bool, type(None))


@dataclass(frozen=True, repr=False)
class Records:
    names: frozenset[str]
    phones: frozenset[str]
    births: frozenset[str]
    lawyers: frozenset[str]


@pytest.fixture
def records(engine: Engine) -> Records:
    c, p, w = schema.clients.c, schema.parties.c, schema.lawyers.c
    with engine.connect() as connection:
        lawyers = set(connection.scalars(select(w.name)))
        names = set(connection.scalars(select(c.name))) | set(connection.scalars(select(p.name)))
        names |= set(connection.scalars(select(c.contact_name).where(c.contact_name.is_not(None))))
        phones = set(connection.scalars(select(c.phone)))
        births = set(
            connection.scalars(select(c.date_of_birth).where(c.date_of_birth.is_not(None)))
        )
    forms = {f"{b:{form}}" for b in births for form in ("%Y-%m-%d", "%B %-d, %Y", "%m/%d/%Y")}
    return Records(
        frozenset(n.lower() for n in names),
        frozenset("".join(c for c in phone if c.isdigit()) for phone in phones),
        frozenset(forms),
        frozenset(n.lower() for n in lawyers),
    )


def our_state(played: Played) -> dict[str, Any]:
    return {k: v for k, v in played.talk.state.items() if k != "messages"}


def stored_texts(played: Played) -> Iterator[str]:
    """Everything that reaches the model or is stored, except what was said by either side."""
    talk = played.talk
    yield from (str(m.content) for m in talk.messages if isinstance(m, ToolMessage))
    yield repr(our_state(played))
    yield from (json.dumps(data) for kind, data in talk.events if kind != "said")
    yield from (m.text for request in talk.model.requests for m in request if m.type == "system")
    yield json.dumps([convert_to_openai_tool(t) for t in build_tools(talk.firm)])


def leaked(played: Played, records: Records) -> dict[str, int]:
    said = " ".join(played.caller).lower()
    digits_said = "".join(c for c in said if c.isdigit())
    text = "\n".join(stored_texts(played)).lower()
    digits = "".join(c if c.isdigit() else "" if c in "-() " else "|" for c in text)
    return {
        "names": sum(
            name in text and name not in said and name.removesuffix(".") not in said
            for name in records.names - records.lawyers
        ),
        "phones": sum(p in digits and p not in digits_said for p in records.phones),
        "births": sum(b.lower() in text and b.lower() not in said for b in records.births),
    }


NOTHING = {"names": 0, "phones": 0, "births": 0}


async def no_records(name: str, engine: Engine, records: Records) -> None:
    played = await play(engine, CALLS[name](engine))
    assert leaked(played, records) == NOTHING


@pytest.mark.parametrize("name", CALLS)
async def test_no_record_reaches_the_model_or_is_stored(
    name: str, engine: Engine, records: Records
) -> None:
    await no_records(name, engine, records)


def test_the_records_are_there_to_be_found(records: Records) -> None:
    """Or the checks above would pass on nothing."""
    counts = (len(records.phones), len(records.births), len(records.lawyers))
    assert len(records.names) > 600
    assert counts > (100, 100, 99)


@pytest.mark.parametrize("name", [*REFUSED, "unchecked", "16"])
async def test_no_lawyer_is_named_to_a_caller_who_may_not_hear_it(
    name: str, engine: Engine, records: Records
) -> None:
    """They failed to identify, are held, or have not been checked."""
    played = await play(engine, CALLS[name](engine))
    heard = "\n".join([*played.replies, *map(str, played.talk.results)]).lower()
    assert sum(lawyer in heard for lawyer in records.lawyers) == 0
    assert played.talk.state.get("returned", []) == []


def not_plain(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for key, item in value.items():
            yield from not_plain(key)
            yield from not_plain(item)
    elif isinstance(value, list):
        for item in value:
            yield from not_plain(item)
    elif type(value) not in PLAIN:
        yield type(value).__name__


async def plain_state(name: str, engine: Engine) -> None:
    played = await play(engine, CALLS[name](engine))
    ours = {k: v for k, v in our_state(played).items() if not k.startswith(("jump_to", "run_"))}
    assert list(not_plain(ours)) == []


@pytest.mark.parametrize("name", CALLS)
async def test_state_holds_only_plain_types(name: str, engine: Engine) -> None:
    await plain_state(name, engine)


@pytest.mark.parametrize("name", CALLS)
async def test_tool_results_are_under_1_kb(name: str, engine: Engine) -> None:
    played = await play(engine, CALLS[name](engine))
    sizes: Sequence[int] = [len(str(result).encode()) for result in played.talk.results]
    assert sizes
    assert max(sizes) < 1024


# Mutants.


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: a name in the result")
async def test_mutant_a_name_in_the_result_of_identify_caller(
    engine: Engine, records: Records, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = tools.Desk.answer

    def named(self: tools.Desk, result: dict[str, Any], **update: Any) -> Any:
        if client_id := update.get("client_id"):
            m, p = schema.matters.c, schema.parties.c
            theirs = select(p.name).join(schema.matters).where(m.client_id == client_id)
            with engine.connect() as connection:
                result = {**result, "parties": list(connection.scalars(theirs))}
        return real(self, result, **update)

    monkeypatch.setattr(tools.Desk, "answer", named)
    await no_records("24", engine, records)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: our own type in state")
async def test_mutant_a_stored_name_in_state(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = tools.Desk.answer

    def typed(self: tools.Desk, result: dict[str, Any], **update: Any) -> Any:
        if "name" in update:
            update["name"] = stored(update["name"], PartyKind.PERSON)
        return real(self, result, **update)

    monkeypatch.setattr(tools.Desk, "answer", typed)
    await plain_state("10", engine)
