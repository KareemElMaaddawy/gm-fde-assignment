"""The only place that puts agent text on the line.

Without a checker (the stub agent) it proves only that approved text is spoken. With one, a reply is
checked for what it may not say, and a call that has an outcome hears scripted lines only.
"""

import logging
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime
from typing import Annotated, Any, NotRequired

from langchain.agents.middleware import (
    AgentMiddleware,
    ModelRequest,
    ModelResponse,
    hook_config,
)
from langchain.agents.middleware.types import PrivateStateAttr
from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage, SystemMessage
from langgraph.runtime import Runtime

from receptionist.agent import lines, writes
from receptionist.agent.context import CallContext
from receptionist.agent.facts import day_keys
from receptionist.agent.firm import Firm
from receptionist.agent.lines import TECHNICAL_LINE
from receptionist.agent.speech import Known, Leak, allowed_facts, leaks, said
from receptionist.agent.state import CallState, Option
from receptionist.agent.writes import shielded
from receptionist.domain.model import CallerKind, Reason

logger = logging.getLogger("receptionist.agent")

NOTE = (
    "Your last reply was not spoken, because it held {kinds} that no tool gave you and the caller "
    "did not say. Answer again without it."
)
CLAIM_NOTE = (
    "Your last reply was not spoken, because it said something was booked, connected or "
    "transferred. Only a tool does that. Answer again without saying so."
)


class GuardState(CallState):
    approved_id: NotRequired[Annotated[str, PrivateStateAttr]]


class SpeechChecker:
    """What the guard needs to know about the firm and the call."""

    def __init__(self, firm: Firm) -> None:
        self._firm = firm
        self._names = firm.repository.lawyer_names()

    def leaks(self, state: GuardState, text: str) -> list[Leak]:
        caller = said_by_caller(state)
        returned = [(str(name), start) for name, start in state.get("returned", [])]
        known = Known(
            lawyers=tuple(self._names.values()),
            returned=tuple(name for name, _ in returned),
            confirm=_may_confirm(state),
            given=(*state.get("names", []), *state.get("others", [])),
        )
        allowed = allowed_facts(caller, returned, self._firm.now)
        return leaks(text, allowed, known, self._firm.now)

    async def hand_over(self, call_id: str) -> None:
        repository, now = self._firm.repository, self._firm.now
        await shielded(writes.in_thread(repository.hand_over, call_id, Reason.BLOCKED_REPLY, now))

    async def line(self, state: GuardState, call_id: str) -> tuple[str, dict[str, Any]] | None:
        """The scripted line, if the call has an outcome. Read from the database: a write can
        survive a run whose state was lost."""
        repository = self._firm.repository
        recorded = await writes.in_thread(repository.outcome, call_id)
        if recorded is None:
            return None
        dangers = await writes.in_thread(repository.count_events, call_id, "danger")
        if dangers > state.get("dangers_heard", 0):
            return lines.DANGER_LINE, {"dangers": dangers}
        if state.get("line"):
            return lines.HANDOVER_LINE, {}
        if not state.get("outcome_heard"):
            return lines.outcome_line(recorded, self._names), {}
        return lines.GOODBYE, {}

    def offered(self, state: GuardState, text: str) -> list[str]:
        return offered_by(text, state.get("options", {}), self._firm.now)

    async def log(self, call_id: str, text: str) -> None:
        log = self._firm.repository.log
        await shielded(writes.in_thread(log, call_id, "spoken", {"text": text}, self._firm.now))


def said_by_caller(state: GuardState) -> list[str]:
    """Only the caller's own messages. Never a tool message, an earlier reply or a tool call: an
    error in a tool message repeats the model's own arguments."""
    return [m.text for m in state["messages"] if isinstance(m, HumanMessage)]


def _may_confirm(state: GuardState) -> bool:
    """Reading a lawyer's name back confirms it to someone who says they are a client and has not
    matched. A new caller who never claimed to be one may hear it."""
    if state.get("client_id"):
        return True
    return state.get("kind") == CallerKind.NEW and not state.get("claimed", False)


def offered_by(text: str, options: Mapping[str, Option], now: datetime) -> list[str]:
    """Options whose time the text says, and their day too if two share a time."""
    facts = said(text, now)
    times = {minutes for mention in facts.times for minutes in mention.times}
    readings = [reading for mention in facts.dates for reading in mention.dates]
    starts = {
        option_id: datetime.fromisoformat(option["start"])
        for option_id, option in options.items()
        if option["start"]
    }
    found = []
    for option_id, start in starts.items():
        if start.hour * 60 + start.minute not in times:
            continue
        shared = sum(other.time() == start.time() for other in starts.values()) > 1
        keys = day_keys(start.date(), now)
        if not shared or any(reading <= keys for reading in readings):
            found.append(option_id)
    return found


class SpeechGuard(AgentMiddleware[GuardState, CallContext, Any]):
    state_schema = GuardState

    def __init__(self, checker: SpeechChecker | None = None) -> None:
        super().__init__()
        self._checker = checker

    async def awrap_model_call(
        self,
        request: ModelRequest[CallContext],
        handler: Callable[[ModelRequest[CallContext]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        blocked: list[str] = request.state.get("blocked") or []  # type: ignore[assignment]
        if blocked and request.system_message:
            # The kind only: the value would be repeated back.
            text = f"{request.system_message.text}\n\n{_note(blocked)}"
            request = request.override(system_message=SystemMessage(text))
        return await handler(request)

    @hook_config(can_jump_to=["model", "end"])
    async def aafter_model(
        self, state: GuardState, runtime: Runtime[CallContext]
    ) -> dict[str, Any] | None:
        last = state["messages"][-1]
        if not isinstance(last, AIMessage) or last.tool_calls or not last.text.strip():
            return None
        if self._checker is None:
            return {"approved_id": last.id}
        # A call that was cut short can leave text that reads like an answer. After an outcome only
        # scripted lines are spoken, so there is nothing to check.
        if last.invalid_tool_calls or state.get("at_start"):
            return None
        found = self._checker.leaks(state, last.text)
        if not found:
            return {"approved_id": last.id}
        logger.info("reply blocked: %s", ", ".join(found))
        removed = [RemoveMessage(id=last.id or "")]
        if not state.get("blocked"):
            return {
                "blocked": [kind.value for kind in found],
                "messages": removed,
                "jump_to": "model",
            }
        await self._checker.hand_over(runtime.context.call_id)
        return {"messages": removed, "jump_to": "end"}

    async def aafter_agent(
        self, state: GuardState, runtime: Runtime[CallContext]
    ) -> dict[str, Any] | None:
        last = state["messages"][-1]
        approved = isinstance(last, AIMessage) and last.id == state.get("approved_id")
        text, update = last.text if approved else TECHNICAL_LINE, dict[str, Any]()
        if self._checker:
            call_id = runtime.context.call_id
            if line := await self._checker.line(state, call_id):
                text, update = line
            update["offered"] = self._checker.offered(state, text)

        runtime.context.speak(text)
        runtime.stream_writer(text)
        if self._checker:
            await self._checker.log(runtime.context.call_id, text)
        if last.content != text:
            # The stored message must equal what was spoken, or the adapter sends the spoken copy
            # back next turn as a second message. Same id, so it replaces the unapproved one.
            message_id = last.id if isinstance(last, AIMessage) else None
            update["messages"] = [AIMessage(content=text, id=message_id)]
        return update or None


def _note(blocked: list[str]) -> str:
    facts = [kind for kind in blocked if kind != Leak.CLAIM]
    notes = [NOTE.format(kinds=" and ".join(facts))] if facts else []
    return " ".join([*notes, *([CLAIM_NOTE] if Leak.CLAIM in blocked else [])])
