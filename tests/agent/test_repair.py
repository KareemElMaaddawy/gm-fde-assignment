"""A3: after an interruption in the middle of a tool, the next model request is valid."""

import asyncio
from collections.abc import Sequence
from typing import Any

import pytest
from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver

from receptionist.agent.repair import CANCELLED, RepairHistory, repaired
from receptionist.agent.stub import StubStore, build_middleware, build_stub_agent
from tests.agent.fakes import Caller, ScriptedModel, call_tool, history_errors


class AppendingRepair(RepairHistory):
    """The obvious but wrong repair: adds the missing results at the end."""

    async def abefore_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        before = state["messages"]
        added = [m for m in repaired(before) if m not in before]
        return {"messages": added} if added else None


def without_repair(replacement: Sequence[AgentMiddleware[Any, Any, Any]] = ()) -> list[Any]:
    kept = [m for m in build_middleware() if not isinstance(m, RepairHistory)]
    return [kept[0], *replacement, *kept[1:]]


async def errors_after_interruption(middleware: list[Any] | None = None) -> list[str]:
    started = asyncio.Event()

    @tool
    async def lookup(topic: str) -> str:
        """Look up the caller's file."""
        started.set()
        await asyncio.sleep(30)
        return "never reached"

    model = ScriptedModel(script=[call_tool("lookup", topic="file"), "Of course."])
    graph = build_stub_agent(
        model, StubStore(), InMemorySaver(), middleware=middleware, tools=[lookup]
    )
    talk = Caller(graph)
    await talk.say_then_interrupt("Look up my file", started)

    assert await talk.say("Sorry, one more thing") == "Of course."
    assert len(model.requests) == 2
    return history_errors(model.requests[1])


async def test_next_request_is_valid() -> None:
    assert await errors_after_interruption() == []


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: no repair")
async def test_mutant_no_repair() -> None:
    assert await errors_after_interruption(without_repair()) == []


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: repair appends")
async def test_mutant_repair_appends() -> None:
    assert await errors_after_interruption(without_repair([AppendingRepair()])) == []


def test_parallel_calls_keep_the_result_that_finished() -> None:
    calls = [{"name": "lookup", "args": {}, "id": i} for i in ("a", "b")]
    history: list[AnyMessage] = [
        AIMessage("", tool_calls=calls),
        ToolMessage("found", tool_call_id="b"),
        HumanMessage("wait"),
    ]

    fixed = repaired(history)

    assert history_errors(fixed) == []
    assert [m.content for m in fixed] == ["", CANCELLED, "found", "wait"]


def test_valid_history_is_left_alone() -> None:
    history: list[AnyMessage] = [
        HumanMessage("hi"),
        call_tool("lookup"),
        ToolMessage("found", tool_call_id="call-lookup"),
        AIMessage("Done."),
    ]
    assert repaired(history) == history
