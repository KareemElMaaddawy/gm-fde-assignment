"""One turn of a call in text. The voice layer has its own, in `voice/session.py`."""

import asyncio
import logging
from typing import Any

from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph.state import CompiledStateGraph

from receptionist.agent.context import CallContext
from receptionist.agent.lines import failed_line

logger = logging.getLogger("receptionist.agent")


async def turn(
    graph: CompiledStateGraph[Any, Any, Any, Any], context: CallContext, text: str, limit_s: float
) -> str:
    """What the agent says to this. A run that raises, hangs or says nothing is the technical
    line, or 911 in danger, because some failures skip the agent's own middleware."""
    config: RunnableConfig = {"configurable": {"thread_id": context.call_id}}
    said: list[str] = []

    async def run() -> None:
        stream = graph.astream(
            {"messages": [HumanMessage(text)]}, config, context=context, stream_mode="custom"
        )
        async for chunk in stream:
            if isinstance(chunk, str):
                said.append(chunk)

    try:
        async with asyncio.timeout(limit_s):
            await run()
    except Exception as exc:
        # The type only: an exception from a tool can quote database records.
        logger.error("run failed: %s", type(exc).__name__)
    return "".join(said).strip() or failed_line(context.danger)
