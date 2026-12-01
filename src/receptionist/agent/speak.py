"""The only place that puts agent text on the line.

The voice adapter and the terminal read the custom stream, so nothing is heard unless it is written
here. The transcript on the page is made of the `spoken` events.
"""

from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.runtime import Runtime

from receptionist.agent import writes
from receptionist.agent.context import CallContext
from receptionist.agent.firm import Firm
from receptionist.agent.lines import DANGER_LINE, GOODBYE, TECHNICAL_LINE, outcome_line
from receptionist.agent.state import CallState
from receptionist.agent.writes import shielded
from receptionist.domain.model import HandoverReason


class Speak(AgentMiddleware[CallState, CallContext, Any]):
    state_schema = CallState

    def __init__(self, firm: Firm | None = None) -> None:
        """Without a firm (the stub agent) nothing is logged."""
        super().__init__()
        self._firm = firm

    async def aafter_agent(
        self, state: CallState, runtime: Runtime[CallContext]
    ) -> dict[str, Any] | None:
        last = state["messages"][-1]
        # A reply that was cut short can leave text that reads like an answer.
        whole = isinstance(last, AIMessage) and not last.tool_calls and not last.invalid_tool_calls
        text = last.text.strip() if whole else ""
        # The technical line is what a failed model or the call limit leaves as the reply.
        if text in ("", TECHNICAL_LINE):
            text = await self._instead(state, runtime.context)

        runtime.context.speak(text)
        runtime.stream_writer(text)
        if self._firm:
            log, call_id = self._firm.repository.log, runtime.context.call_id
            spoken = writes.in_thread(log, call_id, "spoken", {"text": text}, self._firm.now)
            await shielded(spoken)
        if last.content == text:
            return None
        # The stored message must equal what was spoken, or the adapter sends the spoken copy back
        # next turn as a second message. Same id, so it replaces the one it was made from.
        message_id = last.id if isinstance(last, AIMessage) else None
        return {"messages": [AIMessage(content=text, id=message_id)]}

    async def _instead(self, state: CallState, context: CallContext) -> str:
        """The model often says nothing once a tool has settled the call. A scripted line of what
        is recorded is true, and 911 must be said."""
        if context.hang_up:
            return GOODBYE
        if _danger(state):
            return DANGER_LINE
        if self._firm:
            repository = self._firm.repository
            if recorded := await writes.in_thread(repository.outcome, context.call_id):
                return outcome_line(recorded, await writes.in_thread(repository.lawyer_names))
        return TECHNICAL_LINE


def _danger(state: CallState) -> bool:
    """The model handed over for danger in this run."""
    for message in reversed(state["messages"]):
        if isinstance(message, HumanMessage):
            return False
        for call in message.tool_calls if isinstance(message, AIMessage) else []:
            if call["name"] == "handover" and call["args"].get("reason") == HandoverReason.DANGER:
                return True
    return False
