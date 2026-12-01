"""A chat model that follows a script and records every request it receives."""

import asyncio
from collections.abc import AsyncIterator, Sequence
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable
from langgraph.graph.state import CompiledStateGraph
from livekit.agents import llm
from livekit.plugins.langchain import LLMAdapter

from receptionist.agent.context import CallContext


def call_tool(name: str, **args: Any) -> AIMessage:
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": f"call-{name}"}])


class ScriptedModel(BaseChatModel):
    script: list[Any]
    requests: list[list[BaseMessage]] = []
    delay: float = 0.0

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> Runnable[Any, AIMessage]:
        return self

    def _generate(self, *args: Any, **kwargs: Any) -> ChatResult:
        raise NotImplementedError

    async def _agenerate(
        self, messages: list[BaseMessage], *args: Any, **kwargs: Any
    ) -> ChatResult:
        # A fresh list per instance: pydantic copies the default.
        self.requests.append(list(messages))
        await asyncio.sleep(self.delay)
        reply = self.script.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, str):
            reply = AIMessage(reply)
        return ChatResult(generations=[ChatGeneration(message=reply.model_copy())])


Graph = CompiledStateGraph[Any, Any, Any, Any]


class Caller:
    """Drives a graph through the LiveKit adapter, keeping the chat context as LiveKit does."""

    def __init__(self, graph: Graph, stream_mode: Any = "custom") -> None:
        self.context = CallContext(call_id="call-1")
        self.chat_ctx = llm.ChatContext.empty()
        self._adapter = LLMAdapter(
            graph,
            config={"configurable": {"thread_id": "call-1"}},
            context=self.context,
            stream_mode=stream_mode,
        )

    async def chunks(self, text: str) -> AsyncIterator[str]:
        self.chat_ctx.add_message(role="user", content=text)
        async with self._adapter.chat(chat_ctx=self.chat_ctx) as stream:
            async for chunk in stream:
                if chunk.delta and chunk.delta.content:
                    yield chunk.delta.content

    async def say(self, text: str) -> str:
        spoken = "".join([chunk async for chunk in self.chunks(text)])
        if spoken:
            self.chat_ctx.add_message(role="assistant", content=spoken)
        return spoken

    async def say_then_interrupt(self, text: str, started: asyncio.Event) -> None:
        """Cancel the run once `started` is set, as an interruption would."""
        task = asyncio.create_task(self.say(text))
        async with asyncio.timeout(5):
            await started.wait()
        await asyncio.sleep(0.05)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def history_errors(messages: Sequence[BaseMessage]) -> list[str]:
    """What a provider would reject: a call without its result directly after it, or the
    reverse."""
    errors, waiting = [], list[str]()
    for message in messages:
        if isinstance(message, ToolMessage):
            if message.tool_call_id in waiting:
                waiting.remove(message.tool_call_id)
            else:
                errors.append(f"result without a call: {message.tool_call_id}")
            continue
        errors += [f"call without a result: {w}" for w in waiting]
        waiting = [c["id"] or "" for c in getattr(message, "tool_calls", [])]
    return errors + [f"call without a result: {w}" for w in waiting]
