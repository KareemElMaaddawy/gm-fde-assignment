"""The only place that puts agent text on the line.

Iteration 0 checks nothing about the content yet: it proves that only approved text is spoken.
"""

from typing import Annotated, Any, NotRequired

from langchain.agents.middleware import AgentMiddleware, AgentState
from langchain.agents.middleware.types import PrivateStateAttr
from langchain_core.messages import AIMessage
from langgraph.runtime import Runtime

from receptionist.agent.context import CallContext
from receptionist.agent.lines import TECHNICAL_LINE


class GuardState(AgentState[Any]):
    approved_id: NotRequired[Annotated[str, PrivateStateAttr]]


class SpeechGuard(AgentMiddleware[GuardState, CallContext, Any]):
    state_schema = GuardState

    async def aafter_model(
        self, state: GuardState, runtime: Runtime[CallContext]
    ) -> dict[str, Any] | None:
        last = state["messages"][-1]
        if isinstance(last, AIMessage) and not last.tool_calls and last.text.strip():
            return {"approved_id": last.id}
        return None

    async def aafter_agent(
        self, state: GuardState, runtime: Runtime[CallContext]
    ) -> dict[str, Any] | None:
        last = state["messages"][-1]
        approved = isinstance(last, AIMessage) and last.id == state.get("approved_id")
        text = last.text if approved else TECHNICAL_LINE

        runtime.context.speak(text)
        runtime.stream_writer(text)
        if last.content == text:
            return None
        # The stored message must equal what was spoken, or the adapter sends the spoken copy
        # back next turn as a second message. Same id, so it replaces the unapproved one.
        message_id = last.id if isinstance(last, AIMessage) else None
        return {"messages": [AIMessage(content=text, id=message_id)]}
