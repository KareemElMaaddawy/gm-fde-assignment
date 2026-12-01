"""What surrounds the model: the start of a run, and one tool at a time."""

from collections.abc import Sequence
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolCall, ToolMessage
from langgraph.runtime import Runtime

from receptionist.agent import writes
from receptionist.agent.context import CallContext
from receptionist.agent.firm import Firm
from receptionist.agent.state import CallState, cancelled
from receptionist.agent.writes import shielded
from receptionist.domain.names import full_name, incomplete, words

NOT_RUN = "Not run: one tool at a time. Call it again if it is still needed."
# In one reply, what could make another call unsafe runs first.
_FIRST = [
    "handover",
    "identify_caller",
    "check_conflict",
    "find_option",
    "redirect",
    "connect",
    "book",
    "go_to",
    "end_call",
]


class OneToolPerReply(AgentMiddleware[CallState, CallContext, Any]):
    """Tools in one reply run at once and all see the state from before, so `book` would not see
    that `check_conflict` next to it is about to hold the call. Only one of them runs."""

    state_schema = CallState

    async def aafter_model(
        self, state: CallState, runtime: Runtime[CallContext]
    ) -> dict[str, Any] | None:
        last = state["messages"][-1]
        if not isinstance(last, AIMessage) or len(last.tool_calls) < 2:
            return None
        kept = min(last.tool_calls, key=_order)
        extra = [call for call in last.tool_calls if call is not kept]
        return {"messages": [ToolMessage(NOT_RUN, tool_call_id=call["id"]) for call in extra]}


def _order(call: ToolCall) -> int:
    return _FIRST.index(call["name"]) if call["name"] in _FIRST else len(_FIRST)


class StartOfRun(AgentMiddleware[CallState, CallContext, Any]):
    """What the caller said, and what an interruption left unfinished."""

    state_schema = CallState

    def __init__(self, firm: Firm) -> None:
        super().__init__()
        self._firm = firm

    async def abefore_agent(
        self, state: CallState, runtime: Runtime[CallContext]
    ) -> dict[str, Any] | None:
        context, repository = runtime.context, self._firm.repository
        update: dict[str, Any] = {}
        if unfinished := _unfinished(state["messages"]):
            # What it found was never written down, so nothing it could have undone still stands.
            update |= cut_off(state, unfinished)
        last = state["messages"][-1]
        if isinstance(last, HumanMessage):
            text = {"text": last.text}
            log = writes.in_thread(repository.log, context.call_id, "said", text, self._firm.now)
            await shielded(log)
        return update or None


def _unfinished(messages: Sequence[AnyMessage]) -> list[ToolCall]:
    """Tool calls without a result. `RepairHistory` fills them in later, before the model runs."""
    done = {m.tool_call_id for m in messages if isinstance(m, ToolMessage)}
    asked = [call for m in messages if isinstance(m, AIMessage) for call in m.tool_calls]
    return [call for call in asked if call["id"] not in done]


def cut_off(state: CallState, unfinished: Sequence[ToolCall]) -> dict[str, Any]:
    """An interrupted tool writes no facts: an old `clear` would survive the check that was about
    to hold the call. So the clear result goes, and the names it was given stay."""
    names, others = list(state.get("names", [])), list(state.get("others", []))
    for call in unfinished:
        args = call["args"]
        if call["name"] == "check_conflict":
            given = args.get("other_parties")
            for name in given if isinstance(given, list) else []:
                if isinstance(name, str) and not incomplete(name):
                    _add(others, name)
        if call["name"] == "identify_caller":
            for name in (args.get("name"), args.get("contact")):
                if isinstance(name, str) and full_name(name):
                    _add(names, name)
    update = {**cancelled(state), "names": names, "others": others}
    if missing := state.get("incomplete_names"):
        # They did bring these names: they are kept, so the next check compares them.
        brought = len(others) - len(state.get("others", []))
        update["incomplete_names"] = max(0, missing - brought)
    return update


def _add(names: list[str], name: str) -> None:
    if words(name) not in [words(known) for known in names]:
        names.append(name)
