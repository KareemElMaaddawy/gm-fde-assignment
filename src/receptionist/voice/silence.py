"""A caller who says nothing is asked once, then handed over. Spec 3.1."""

import asyncio
import logging

from livekit.agents import AgentSession, UserStateChangedEvent, llm
from livekit.agents.voice import ConversationItemAddedEvent

from receptionist.agent import writes
from receptionist.agent.context import CallContext
from receptionist.agent.firm import Firm
from receptionist.agent.lines import STILL_THERE, outcome_line
from receptionist.agent.writes import shielded
from receptionist.domain.model import Reason
from receptionist.voice.record import Recorder

logger = logging.getLogger("receptionist.voice")


class SilenceWatch:
    def __init__(
        self, session: AgentSession[None], firm: Firm, context: CallContext, recorder: Recorder
    ) -> None:
        self._session = session
        self._firm = firm
        self._context = context
        self._recorder = recorder
        self._asked = False
        # The event loop keeps only weak references to tasks.
        self.tasks: set[asyncio.Task[None]] = set()
        session.on("user_state_changed", self.on_state)
        session.on("conversation_item_added", self.on_item)

    def on_state(self, event: UserStateChangedEvent) -> None:
        if event.new_state == "away":
            task = asyncio.create_task(self._silence())
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)

    def on_item(self, event: ConversationItemAddedEvent) -> None:
        """A message, not a sound: a noise without words leaves the count as it is."""
        if isinstance(event.item, llm.ChatMessage) and event.item.role == "user":
            self._asked = False

    async def over(self) -> bool:
        repository = self._firm.repository
        return await writes.in_thread(repository.outcome, self._context.call_id) is not None

    async def _silence(self) -> None:
        try:
            # They may have spoken while the database was read.
            if await self.over() or self._session.user_state != "away":
                return
            if self._asked:
                await self._hand_over()
            else:
                self._ask()
        except Exception as exc:
            # The type only. The next silence tries again.
            logger.error("silence not handled: %s", type(exc).__name__)
            self._session.reset_away_timer()

    def _ask(self) -> None:
        self._asked = True
        self._recorder.spoken(STILL_THERE)
        self._session.say(STILL_THERE)
        # The caller stays `away` otherwise, and the second silence would never come.
        self._session.reset_away_timer()

    async def _hand_over(self) -> None:
        repository, call_id = self._firm.repository, self._context.call_id
        write = writes.in_thread(repository.hand_over, call_id, Reason.SILENCE, self._firm.now)
        # A write that an interruption left running can land first. Its outcome is the one to say.
        recorded = await shielded(write)
        names = await writes.in_thread(repository.lawyer_names)
        line = outcome_line(recorded, names)
        self._context.speak(line)
        self._recorder.spoken(line)
        self._session.say(line)
