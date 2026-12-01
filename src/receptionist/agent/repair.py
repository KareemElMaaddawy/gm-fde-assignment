"""Fills in tool results that an interruption cancelled, before the model sees the history."""

from typing import Any

from langchain.agents.middleware import AgentMiddleware, AgentState
from langchain_core.messages import AIMessage, AnyMessage, RemoveMessage, ToolMessage
from langgraph.graph.message import REMOVE_ALL_MESSAGES
from langgraph.runtime import Runtime

CANCELLED = "Cancelled: the caller interrupted before this finished. It may be called again."


def repaired(messages: list[AnyMessage]) -> list[AnyMessage]:
    """Put every tool result directly after its call, with a placeholder where none exists."""
    results = {m.tool_call_id: m for m in messages if isinstance(m, ToolMessage)}
    fixed: list[AnyMessage] = []
    for message in messages:
        if isinstance(message, ToolMessage):
            continue
        fixed.append(message)
        if isinstance(message, AIMessage):
            for call in message.tool_calls:
                call_id = call["id"] or ""
                fixed.append(
                    results.get(call_id) or ToolMessage(content=CANCELLED, tool_call_id=call_id)
                )
    return fixed


class RepairHistory(AgentMiddleware[AgentState[Any], Any, Any]):
    async def abefore_model(
        self, state: AgentState[Any], runtime: Runtime[Any]
    ) -> dict[str, Any] | None:
        before = state["messages"]
        after = repaired(before)
        if [m.id for m in after] == [m.id for m in before]:
            return None
        # `add_messages` can only append, so a result in the right place needs a rewrite.
        return {"messages": [RemoveMessage(id=REMOVE_ALL_MESSAGES), *after]}
