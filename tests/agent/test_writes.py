"""A4: a write interrupted half way happens once, and a retry adds nothing."""

import asyncio
from collections.abc import Coroutine
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from receptionist.agent import stub
from receptionist.agent.stub import StubStore, build_stub_agent
from tests.agent.fakes import Caller, ScriptedModel, call_tool


class SlowStore(StubStore):
    """Waits *before* the row exists. A thread write would survive with no shield at all, so a
    write that has already reached its thread proves nothing."""

    def __init__(self) -> None:
        super().__init__()
        self.started = asyncio.Event()

    async def _before_insert(self) -> None:
        self.started.set()
        await asyncio.sleep(0.2)


class UnkeyedStore(SlowStore):
    SCHEMA = "CREATE TABLE notes (call_id TEXT, kind TEXT, body TEXT)"


async def rows_after_interruption(store: SlowStore) -> list[Any]:
    save = call_tool("save_note", note="call back")
    model = ScriptedModel(script=[save, "Saved.", save, "Saved."])
    talk = Caller(build_stub_agent(model, store, InMemorySaver()))
    await talk.say_then_interrupt("Note that I called", store.started)
    await asyncio.sleep(0.4)
    return store.rows()


async def rows_after_retry(store: SlowStore) -> list[Any]:
    await rows_after_interruption(store)
    model = ScriptedModel(script=[call_tool("save_note", note="call back"), "Saved."])
    await Caller(build_stub_agent(model, store, InMemorySaver())).say("Note that I called")
    return store.rows()


async def test_interrupted_write_happens_once() -> None:
    assert len(await rows_after_interruption(SlowStore())) == 1


async def test_retry_adds_no_row() -> None:
    assert len(await rows_after_retry(SlowStore())) == 1


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: no shield")
async def test_mutant_no_shield(monkeypatch: pytest.MonkeyPatch) -> None:
    async def unshielded(write: Coroutine[Any, Any, Any]) -> Any:
        return await write

    monkeypatch.setattr(stub, "shielded", unshielded)
    assert len(await rows_after_interruption(SlowStore())) == 1


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: no unique key")
async def test_mutant_no_unique_key() -> None:
    assert len(await rows_after_retry(UnkeyedStore())) == 1
