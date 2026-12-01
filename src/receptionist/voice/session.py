"""The voice pipeline around the agent: session settings, the silence backstop, per-turn logs."""

import asyncio
import json
import logging
from collections.abc import AsyncGenerator, AsyncIterable, Callable
from typing import Any

from langgraph.graph.state import CompiledStateGraph
from livekit.agents import (
    Agent,
    AgentSession,
    ModelSettings,
    inference,
    llm,
    stt,
    tts,
    vad,
)
from livekit.agents.types import APIConnectOptions
from livekit.agents.voice import ConversationItemAddedEvent
from livekit.agents.voice.agent_session import SessionConnectOptions
from livekit.agents.voice.turn import TurnHandlingOptions
from livekit.plugins.langchain import LLMAdapter

from receptionist.agent.context import CallContext
from receptionist.agent.lines import TECHNICAL_LINE
from receptionist.settings import Settings
from receptionist.voice.record import Recorder

logger = logging.getLogger("receptionist.voice")

AWAY_S = 15.0


def turn_handling() -> TurnHandlingOptions:
    """Spec 3.1. Every value here is pinned because the default is wrong for this call."""
    return {
        "turn_detection": inference.TurnDetector(version="v1-mini"),
        "endpointing": {"min_delay": 0.7, "max_delay": 3.0},
        "interruption": {"enabled": True, "mode": "vad", "min_duration": 0.6, "min_words": 0},
        "preemptive_generation": {"enabled": False},
    }


def build_session(
    graph: CompiledStateGraph[Any, Any, Any, Any],
    context: CallContext,
    *,
    stt: stt.STT,
    tts: tts.TTS,
    vad: vad.VAD,
    away_s: float = AWAY_S,
    recorder: Recorder | None = None,
) -> AgentSession[None]:
    adapter = LLMAdapter(
        graph,
        config={"configurable": {"thread_id": context.call_id}},
        context=context,
        stream_mode="custom",
    )
    session: AgentSession[None] = AgentSession(
        stt=stt,
        tts=tts,
        vad=vad,
        llm=adapter,
        turn_handling=turn_handling(),
        aec_warmup_duration=None,
        user_away_timeout=away_s,
        # The agent already retries the model. Retrying here would run the whole graph again.
        conn_options=SessionConnectOptions(llm_conn_options=APIConnectOptions(max_retry=0)),
    )
    session.on("conversation_item_added", TurnRecorder(context, recorder, session.shutdown).on_item)
    return session


class ReceptionistAgent(Agent):
    def __init__(self, settings: Settings, recorder: Recorder | None = None) -> None:
        # The prompt lives in `create_agent`.
        super().__init__(instructions="")
        self._recorder = recorder
        self._run_timeout_s = settings.run_timeout_s

    async def llm_node(
        self, chat_ctx: llm.ChatContext, tools: list[llm.Tool], model_settings: ModelSettings
    ) -> AsyncGenerator[llm.ChatChunk | str]:
        chunks = Agent.default.llm_node(self, chat_ctx, tools, model_settings)
        async for chunk in with_backstop(chunks, self._run_timeout_s, self._recorder):
            yield chunk


async def with_backstop(
    chunks: AsyncIterable[Any], limit_s: float, recorder: Recorder | None = None
) -> AsyncGenerator[Any]:
    """Speak the technical line, or 911 in danger, if a run raises, hangs or ends without a word.

    Some failures skip the agent's own middleware entirely, and silence is the one answer a
    caller cannot act on. An interruption raises CancelledError, which passes straight through.
    """
    loop = asyncio.get_running_loop()
    deadline = loop.time() + limit_s
    source = aiter(chunks)
    spoke = False
    try:
        while True:
            chunk = await asyncio.wait_for(anext(source), deadline - loop.time())
            spoke = spoke or _has_text(chunk)
            yield chunk
    except StopAsyncIteration:
        pass
    except Exception as exc:
        # The type only: an exception from a tool can quote database records.
        logger.error("run failed: %s", type(exc).__name__)
    finally:
        # On an interruption the generator is closed while suspended at `yield`.
        if isinstance(source, AsyncGenerator):
            await source.aclose()
    if not spoke:
        yield recorder.failed() if recorder else TECHNICAL_LINE


def _has_text(chunk: Any) -> bool:
    text = chunk if isinstance(chunk, str) else getattr(chunk.delta, "content", None)
    return bool(text and text.strip())


class TurnRecorder:
    """Marks replies heard, records how each was played, and logs one line of timings per turn."""

    def __init__(
        self,
        context: CallContext,
        recorder: Recorder | None = None,
        hang_up: Callable[[], None] = lambda: None,
    ) -> None:
        self._context = context
        self._recorder = recorder
        self._hang_up = hang_up
        self._user: dict[str, Any] = {}

    def on_item(self, event: ConversationItemAddedEvent) -> None:
        item = event.item
        # Handoffs arrive here too, and LiveKit swallows whatever this handler raises.
        if not isinstance(item, llm.ChatMessage):
            return
        if item.role == "user":
            self._user = dict(item.metrics)
            return
        if item.role != "assistant":
            return
        if not item.interrupted:
            self._context.played_in_full(item.text_content or "")
        if self._recorder:
            self._recorder.played(not item.interrupted, item.metrics.get("e2e_latency"))
        timings = {**self._user, **item.metrics}
        self._user = {}
        line = {key: round(timings[key], 3) for key in TIMINGS if key in timings}
        logger.info(json.dumps({"event": "turn", "interrupted": item.interrupted, **line}))
        # An item is added once it has played, so the goodbye is never cut off. A goodbye that was
        # talked over does not hang up, and nobody in danger is hung up on.
        if self._context.hang_up and self._context.heard and not self._context.danger:
            self._hang_up()


TIMINGS = (
    "transcription_delay",
    "end_of_turn_delay",
    "llm_node_ttft",
    "tts_node_ttfb",
    "e2e_latency",
)
