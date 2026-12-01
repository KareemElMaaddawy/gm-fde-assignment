"""The stages of a call: what the model sees in each, and which moves between them are allowed.

The model runs the conversation. What it may not decide is checked here and again in each tool.
"""

from collections.abc import Awaitable, Callable
from enum import StrEnum
from typing import Any

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import SystemMessage
from langgraph.runtime import Runtime

from receptionist.agent import writes
from receptionist.agent.context import CallContext
from receptionist.agent.firm import Firm
from receptionist.agent.prompt import system_prompt
from receptionist.agent.state import CallState
from receptionist.agent.writes import shielded
from receptionist.domain.model import CallerKind, Gate


class Stage(StrEnum):
    GREETING = "greeting"
    IDENTIFY_CALLER = "identify_caller"
    IDENTIFY_MATTER = "identify_matter"
    EMERGENCY_RESOURCES = "emergency_resources"
    CONFLICT_CHECK = "conflict_check"
    REFER_OUT = "refer_out"
    ROUTE = "route"
    WRAP_UP = "wrap_up"
    END = "end"


TOOLS_BY_STAGE: dict[Stage, tuple[str, ...]] = {
    Stage.GREETING: (),  # scripted, the model does not run
    Stage.IDENTIFY_CALLER: ("identify_caller", "go_to", "handover"),
    Stage.IDENTIFY_MATTER: ("go_to", "handover"),
    Stage.EMERGENCY_RESOURCES: ("handover",),
    Stage.CONFLICT_CHECK: ("check_conflict", "go_to", "handover"),
    Stage.REFER_OUT: ("redirect", "handover"),
    Stage.ROUTE: ("find_option", "connect", "book", "go_to", "handover"),
    Stage.WRAP_UP: ("go_to", "handover"),
    Stage.END: ("end_call",),
}


def current(state: Any) -> Stage:
    return Stage(state.get("stage") or Stage.GREETING)


def allowed(state: Any, outcome_recorded: bool, to: Stage) -> str | None:
    """Why the model may not move there, or None if it may."""
    identified = bool(state.get("client_id")) or state.get("kind") == CallerKind.NEW
    match to:
        case Stage.GREETING:
            return "the greeting is over"
        case Stage.IDENTIFY_MATTER | Stage.CONFLICT_CHECK if not identified:
            return "identify_caller: the caller has not matched, and has not said they are new"
        case Stage.ROUTE if state.get("gate") != Gate.CLEAR:
            return "check_conflict: it is not clear"
        case Stage.WRAP_UP if not outcome_recorded:
            return "the call has no outcome yet"
        case Stage.REFER_OUT if outcome_recorded:
            return "the call has its outcome already"
        case _:
            return None


async def move(firm: Firm, call_id: str, state: Any, to: Stage) -> dict[str, Any]:
    """The state update that moves the call, after writing it down. Plain values only."""
    before = current(state)
    if before is not to:
        data = {"from": before.value, "to": to.value}
        log = writes.in_thread(firm.repository.log, call_id, "stage", data, firm.now)
        await shielded(log)
    return {"stage": to.value}


class Stages(AgentMiddleware[CallState, CallContext, Any]):
    """Shows the model the prompt and the tools of the stage the call is in. Hiding a tool is only
    a hint: every tool also checks for itself."""

    state_schema = CallState

    def __init__(self, firm: Firm) -> None:
        super().__init__()
        self._firm = firm
        self._areas = firm.repository.practice_areas()

    async def abefore_agent(
        self, state: CallState, runtime: Runtime[CallContext]
    ) -> dict[str, Any] | None:
        if current(state) is not Stage.GREETING:
            return None
        return await move(self._firm, runtime.context.call_id, state, Stage.IDENTIFY_CALLER)

    async def awrap_model_call(
        self,
        request: ModelRequest[CallContext],
        handler: Callable[[ModelRequest[CallContext]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        stage = current(request.state)
        prompt = system_prompt(self._firm.now, self._areas, stage.value)
        names = TOOLS_BY_STAGE[stage]
        tools = [t for t in request.tools if getattr(t, "name", None) in names]
        request = request.override(system_message=SystemMessage(prompt), tools=tools)
        return await handler(request)
