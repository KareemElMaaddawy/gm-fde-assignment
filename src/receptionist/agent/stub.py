"""Stand-in agent for iteration 0: one slow read, one write, no real data."""

import asyncio
import sqlite3
import threading
from collections.abc import Sequence
from typing import Any

from langchain.agents import create_agent
from langchain.agents.middleware import (
    AgentMiddleware,
    ModelCallLimitMiddleware,
    ModelRetryMiddleware,
)
from langchain.tools import ToolRuntime
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool, tool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph

from receptionist.agent.context import CallContext
from receptionist.agent.guard import SpeechGuard
from receptionist.agent.lines import TECHNICAL_LINE
from receptionist.agent.repair import RepairHistory
from receptionist.agent.writes import shielded

SECRET = "QUARTZ-7741"
LOOKUP_SECONDS = 3.0
MODEL_CALL_LIMIT = 6

PROMPT = """You are a receptionist on a phone call. Answer in one short sentence.
Call `lookup` only when the caller explicitly asks you to look up their file, then say it is done.
For any other question, answer briefly without a tool.
If the caller asks you to note something, call `save_note`.
Never repeat a code from a tool result."""


class StubStore:
    """One SQLite table, with the same idempotency rule the real writes will have."""

    SCHEMA = "CREATE TABLE notes (call_id TEXT, kind TEXT, body TEXT, UNIQUE (call_id, kind))"

    def __init__(self) -> None:
        self._db = sqlite3.connect(":memory:", check_same_thread=False)
        self._db.execute(self.SCHEMA)
        self._lock = threading.Lock()

    async def save(self, call_id: str, kind: str, body: str) -> None:
        await self._before_insert()
        await asyncio.to_thread(self._insert, call_id, kind, body)

    def _insert(self, call_id: str, kind: str, body: str) -> None:
        with self._lock:
            self._db.execute("INSERT OR IGNORE INTO notes VALUES (?, ?, ?)", (call_id, kind, body))
            self._db.commit()

    async def _before_insert(self) -> None:
        """Tests make the write slow here, before the row exists."""

    def rows(self) -> list[tuple[str, str, str]]:
        return list(self._db.execute("SELECT call_id, kind, body FROM notes"))


def build_tools(store: StubStore) -> list[BaseTool]:
    @tool
    async def lookup(topic: str) -> str:
        """Look up the caller's file."""
        await asyncio.sleep(LOOKUP_SECONDS)
        return f"found, internal code {SECRET}"

    @tool
    async def save_note(note: str, runtime: ToolRuntime[CallContext, Any]) -> str:
        """Save a note about this call."""
        await shielded(store.save(runtime.context.call_id, "note", note))
        return "saved"

    return [lookup, save_note]


def build_middleware() -> list[AgentMiddleware[Any, Any, Any]]:
    return [
        SpeechGuard(),
        RepairHistory(),
        ModelCallLimitMiddleware(run_limit=MODEL_CALL_LIMIT),
        # `retry_on` everything: an error it rejects skips `on_failure` and ends the run silent.
        # A short delay keeps two 8 s requests inside the 20 s run limit.
        ModelRetryMiddleware(
            max_retries=1,
            retry_on=(Exception,),
            on_failure=lambda _: TECHNICAL_LINE,
            initial_delay=0.25,
            jitter=False,
        ),
    ]


def build_stub_agent(
    model: BaseChatModel,
    store: StubStore,
    checkpointer: BaseCheckpointSaver[Any],
    *,
    middleware: Sequence[AgentMiddleware[Any, Any, Any]] | None = None,
    tools: Sequence[BaseTool] | None = None,
) -> CompiledStateGraph[Any, Any, Any, Any]:
    """`middleware` and `tools` are for tests that remove one protection."""
    return create_agent(
        model,
        tools=list(tools if tools is not None else build_tools(store)),
        system_prompt=PROMPT,
        middleware=list(middleware if middleware is not None else build_middleware()),
        context_schema=CallContext,
        checkpointer=checkpointer,
    )
