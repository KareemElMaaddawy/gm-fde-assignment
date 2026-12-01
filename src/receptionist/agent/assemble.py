"""The agent: one `create_agent`, its tools and the middleware around the model."""

from collections.abc import Sequence
from typing import Any

from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph

from receptionist.agent.context import CallContext
from receptionist.agent.firm import Firm
from receptionist.agent.guard import SpeechChecker, SpeechGuard
from receptionist.agent.limits import call_limit, retry
from receptionist.agent.middleware import OfferedTools, OneToolPerReply, StartOfRun, Stop
from receptionist.agent.prompt import system_prompt
from receptionist.agent.repair import RepairHistory
from receptionist.agent.state import CallState
from receptionist.agent.tools import build_tools


def build_middleware(firm: Firm) -> list[AgentMiddleware[Any, Any, Any]]:
    """Before the model runs, the first is first. After it, the last is first: the guard sees a
    reply once everything else is done with it."""
    return [
        SpeechGuard(SpeechChecker(firm)),
        StartOfRun(firm),
        RepairHistory(),
        OneToolPerReply(),
        Stop(firm),
        call_limit(),
        OfferedTools(),
        retry(),
    ]


def build_agent(
    model: BaseChatModel,
    firm: Firm,
    checkpointer: BaseCheckpointSaver[Any],
    *,
    middleware: Sequence[AgentMiddleware[Any, Any, Any]] | None = None,
    tools: Sequence[BaseTool] | None = None,
) -> CompiledStateGraph[Any, Any, Any, Any]:
    """`middleware` and `tools` are for tests that remove one protection."""
    return create_agent(
        model,
        tools=list(tools if tools is not None else build_tools(firm)),
        system_prompt=system_prompt(firm.now, firm.repository.practice_areas()),
        middleware=list(middleware if middleware is not None else build_middleware(firm)),
        state_schema=CallState,
        context_schema=CallContext,
        checkpointer=checkpointer,
    )
