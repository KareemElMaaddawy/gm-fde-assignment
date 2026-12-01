"""What the voice layer adds to the record of a call: lines spoken outside a run, and whether each
reply was heard. The agent logs everything else."""

import asyncio
import logging
from collections.abc import Mapping
from typing import Any

from receptionist.agent import writes
from receptionist.agent.context import CallContext
from receptionist.agent.firm import Firm
from receptionist.agent.lines import failed_line
from receptionist.agent.stages import Stage
from receptionist.agent.writes import shielded

logger = logging.getLogger("receptionist.voice")


class Recorder:
    """Called from LiveKit's event handlers, which are not async. Writes land in the order they
    were asked for: `played` belongs to the last `spoken` before it."""

    def __init__(self, firm: Firm, context: CallContext) -> None:
        self._firm = firm
        self._context = context
        self._tasks: set[asyncio.Task[None]] = set()
        self._last: asyncio.Task[None] | None = None

    def greeted(self) -> None:
        """The first stage. The agent records every later move."""
        self._write("stage", {"from": None, "to": Stage.GREETING.value})

    def spoken(self, text: str) -> None:
        self._write("spoken", {"text": text})

    def failed(self) -> str:
        """The line for a run that gave no reply, written down."""
        line = failed_line(self._context.danger)
        self.spoken(line)
        return line

    def played(self, in_full: bool, latency: float | None) -> None:
        seconds = None if latency is None else round(latency, 3)
        self._write("played", {"in_full": in_full, "latency": seconds})

    async def done(self) -> None:
        """Every write so far has landed. A job must not end before that."""
        while self._tasks:
            await asyncio.wait(self._tasks)

    def _write(self, kind: str, data: Mapping[str, Any]) -> None:
        task = asyncio.create_task(self._after(self._last, kind, data))
        self._last = task
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _after(
        self, previous: asyncio.Task[None] | None, kind: str, data: Mapping[str, Any]
    ) -> None:
        if previous is not None and not previous.done():
            await asyncio.wait([previous])
        firm = self._firm
        log = writes.in_thread(firm.repository.log, self._context.call_id, kind, data, firm.now)
        try:
            await shielded(log)
        except Exception as exc:
            # The type only: a database error can quote what it was writing.
            logger.error("could not record %s: %s", kind, type(exc).__name__)
