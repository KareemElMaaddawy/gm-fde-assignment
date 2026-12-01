"""Talk to the agent in text: `python -m receptionist.cli`.

The database must have been loaded with `python -m receptionist.ingest`.
"""

import asyncio
import sys
import uuid
from collections.abc import Callable
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph.state import CompiledStateGraph

from receptionist.agent.assemble import build_agent
from receptionist.agent.context import CallContext
from receptionist.agent.firm import NotLoaded, open_firm
from receptionist.agent.lines import GREETING
from receptionist.agent.model import build_model
from receptionist.agent.turn import turn
from receptionist.settings import get_rule_settings, get_settings

type Graph = CompiledStateGraph[Any, Any, Any, Any]
PROMPT = "> "


async def talk(
    graph: Graph,
    context: CallContext,
    limit_s: float,
    read: Callable[[str], str],
    write: Callable[[str], None],
) -> None:
    """One call, until the end of the input."""
    write(GREETING)
    while True:
        try:
            text = await asyncio.to_thread(read, PROMPT)
        except EOFError:
            return
        if not text.strip():
            continue
        reply = await turn(graph, context, text, limit_s)
        write(reply)
        # Text has no audio to interrupt: what was printed was heard.
        context.played_in_full(reply)


def main() -> int:
    rules = get_rule_settings()
    try:
        firm = open_firm(rules)
    except NotLoaded as error:
        print(error, file=sys.stderr)
        return 1
    settings = get_settings()
    graph = build_agent(build_model(settings), firm, InMemorySaver())
    context = CallContext(call_id=f"text-{uuid.uuid4().hex[:8]}")
    try:
        asyncio.run(talk(graph, context, settings.run_timeout_s, input, print))
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
