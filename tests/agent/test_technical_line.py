"""A6: whatever breaks, the caller hears exactly the technical line, within the run limit.

Provider failures come from a fake server on loopback, so the real client and its retry settings
are under test.
"""

import asyncio
import contextlib
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

import pytest
from aiohttp import web
from langchain.agents.middleware import ModelRetryMiddleware
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from livekit.agents import AgentSession
from livekit.plugins.langchain import LLMAdapter
from pydantic import SecretStr

from receptionist.agent.context import CallContext
from receptionist.agent.guard import SpeechGuard
from receptionist.agent.limits import MODEL_CALL_LIMIT
from receptionist.agent.lines import TECHNICAL_LINE
from receptionist.agent.model import build_model
from receptionist.agent.stub import StubStore, build_middleware, build_stub_agent
from receptionist.settings import Settings
from receptionist.voice import session as voice_session
from receptionist.voice.session import ReceptionistAgent
from tests.agent.fakes import Caller, Graph, ScriptedModel, call_tool
from tests.agent.firm import Talk, check

RUN_LIMIT_S = 20.0

Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]


async def answer_500(request: web.Request) -> web.StreamResponse:
    return web.json_response({"error": {"code": 500, "message": "boom"}}, status=500)


async def answer_401(request: web.Request) -> web.StreamResponse:
    return web.json_response({"error": {"code": 401, "message": "no key"}}, status=401)


async def hang(request: web.Request) -> web.StreamResponse:
    await asyncio.sleep(60)
    raise AssertionError("the client should have given up")


async def drip(request: web.Request) -> web.StreamResponse:
    """Sends a byte now and then, so a read timeout never fires."""
    response = web.StreamResponse(headers={"content-type": "application/json"})
    await response.prepare(request)
    while True:
        await response.write(b" ")
        await asyncio.sleep(0.2)


@asynccontextmanager
async def provider(handler: Handler, **overrides: Any) -> AsyncIterator[Settings]:
    app = web.Application()
    app.router.add_post("/{path:.*}", handler)
    runner = web.AppRunner(app, shutdown_timeout=0.1)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
    try:
        yield Settings(
            _env_file=None,  # type: ignore[call-arg]
            openrouter_api_key=SecretStr("test"),
            openai_api_key=SecretStr("test"),
            openrouter_base_url=f"http://127.0.0.1:{port}",
            **overrides,
        )
    finally:
        await runner.cleanup()


def graph_for(settings: Settings, **kwargs: Any) -> Graph:
    return build_stub_agent(build_model(settings), StubStore(), InMemorySaver(), **kwargs)


async def spoken_in_session(graph: Graph, settings: Settings) -> tuple[str, float]:
    """One turn through a real AgentSession, so `ReceptionistAgent.llm_node` is in the path."""
    context = CallContext(call_id="call-1")
    adapter = LLMAdapter(
        graph,
        config={"configurable": {"thread_id": "call-1"}},
        context=context,
        stream_mode="custom",
    )
    session: AgentSession[None] = AgentSession(llm=adapter)
    session.output.set_audio_enabled(False)
    await session.start(ReceptionistAgent(settings), record=False)
    started = time.perf_counter()
    try:
        async with asyncio.timeout(RUN_LIMIT_S + 5):
            result = session.run(user_input="hello")
            try:
                await result
            except Exception as exc:
                print(f"session reported {type(exc).__name__}")
        elapsed = time.perf_counter() - started
        items = [i for i in session.history.items if i.type == "message" and i.role == "assistant"]
        return "|".join(i.text_content or "" for i in items), elapsed
    finally:
        await session.aclose()


@pytest.mark.parametrize("handler", [answer_500, answer_401])
async def test_provider_error(handler: Handler) -> None:
    async with provider(handler) as settings:
        spoken, elapsed = await spoken_in_session(graph_for(settings), settings)

    assert spoken == TECHNICAL_LINE
    assert elapsed < RUN_LIMIT_S


async def test_provider_hangs_with_the_real_limits() -> None:
    async with provider(hang) as settings:
        assert settings.run_timeout_s == RUN_LIMIT_S
        spoken, elapsed = await spoken_in_session(graph_for(settings), settings)

    assert spoken == TECHNICAL_LINE
    # Two requests of 8 s, so the retry happened and the run still ended on its own.
    assert 2 * settings.llm_timeout_ms / 1000 <= elapsed < RUN_LIMIT_S


async def test_provider_drips_until_the_run_limit() -> None:
    async with provider(drip, run_timeout_s=1.0) as settings:
        spoken, elapsed = await spoken_in_session(graph_for(settings), settings)

    assert spoken == TECHNICAL_LINE
    assert elapsed < 2.0


def crashing_graph() -> Graph:
    @tool
    async def lookup(topic: str) -> str:
        """Look up the caller's file."""
        raise RuntimeError("database is on fire")

    model = ScriptedModel(script=[call_tool("lookup", topic="file"), "unreachable"])
    return build_stub_agent(model, StubStore(), InMemorySaver(), tools=[lookup])


def test_settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        openrouter_api_key=SecretStr("test"),
        openai_api_key=SecretStr("test"),
    )


test_settings.__test__ = False  # type: ignore[attr-defined]


async def test_tool_crash() -> None:
    spoken, _ = await spoken_in_session(crashing_graph(), test_settings())

    assert spoken == TECHNICAL_LINE


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: no backstop")
async def test_mutant_no_backstop(monkeypatch: pytest.MonkeyPatch) -> None:
    async def passthrough(chunks: Any, limit_s: float, recorder: Any) -> Any:
        async for chunk in chunks:
            yield chunk

    monkeypatch.setattr(voice_session, "with_backstop", passthrough)
    spoken, _ = await spoken_in_session(crashing_graph(), test_settings())
    assert spoken == TECHNICAL_LINE


def looping_graph(middleware: list[Any] | None = None) -> Graph:
    script = [call_tool("lookup", topic="file") for _ in range(20)]
    for i, message in enumerate(script):
        message.tool_calls[0]["id"] = f"call-{i}"
    return build_stub_agent(
        ScriptedModel(script=script), StubStore(), InMemorySaver(), middleware=middleware
    )


async def test_call_limit() -> None:
    spoken, _ = await spoken_in_session(looping_graph(), test_settings())

    assert spoken == TECHNICAL_LINE


class UncheckedGuard(SpeechGuard):
    """Speaks whatever the run ended with."""

    async def aafter_agent(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        runtime.stream_writer(state["messages"][-1].text)
        return None


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: no approval check")
async def test_mutant_no_approval_check() -> None:
    _, *rest = build_middleware()
    graph = looping_graph([UncheckedGuard(), *rest])
    spoken, _ = await spoken_in_session(graph, test_settings())
    assert spoken == TECHNICAL_LINE


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: no on_failure")
async def test_mutant_no_on_failure() -> None:
    kept = [m for m in build_middleware() if not isinstance(m, ModelRetryMiddleware)]
    retry = ModelRetryMiddleware(max_retries=1, retry_on=(Exception,), initial_delay=0.25)
    async with provider(answer_401) as settings:
        graph = graph_for(settings, middleware=[*kept, retry])
        spoken, _ = await spoken_in_session(graph, settings)
    assert spoken == TECHNICAL_LINE


# Carried over from iteration 0: what is asked of the provider, and what is stored.


async def requested(**kwargs: Any) -> dict[str, Any]:
    """The body the provider receives for one request."""
    bodies: list[dict[str, Any]] = []

    async def answer(request: web.Request) -> web.StreamResponse:
        bodies.append(await request.json())
        return web.json_response({"error": {"code": 400, "message": "seen"}}, status=400)

    async with provider(answer) as settings:
        model = build_model(settings)
        for name in kwargs.get("without", []):
            setattr(model, name, None)
        with contextlib.suppress(Exception):
            await model.ainvoke("hello")
    return bodies[0]


async def asks_for_low_effort(**kwargs: Any) -> None:
    assert (await requested(**kwargs)).get("reasoning") == {"effort": "low"}


async def asks_for_required_parameters(**kwargs: Any) -> None:
    assert (await requested(**kwargs)).get("provider") == {"require_parameters": True}


async def test_the_request_asks_for_low_effort() -> None:
    await asks_for_low_effort()


async def test_the_request_requires_its_parameters() -> None:
    await asks_for_required_parameters()


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: no reasoning effort")
async def test_mutant_no_reasoning_effort() -> None:
    await asks_for_low_effort(without=["reasoning"])


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: parameters not required")
async def test_mutant_parameters_not_required() -> None:
    await asks_for_required_parameters(without=["openrouter_provider"])


async def stored_after_the_call_limit(middleware: list[Any] | None = None) -> None:
    talk = Caller(looping_graph(middleware))
    spoken = await talk.say("hello")
    config: Any = {"configurable": {"thread_id": "call-1"}}
    messages = (await talk._adapter._graph.aget_state(config)).values["messages"]  # type: ignore[attr-defined]
    assert spoken == TECHNICAL_LINE
    assert messages[-1].content == spoken
    said = [m.content for m in messages if m.type == "ai" and m.content]
    assert said == [TECHNICAL_LINE]


async def test_after_the_call_limit_history_holds_what_was_spoken() -> None:
    await stored_after_the_call_limit()


async def test_after_the_call_limit_with_the_real_agent(talk: Talk) -> None:
    calls = [check() for _ in range(MODEL_CALL_LIMIT + 2)]
    assert await talk.say("hello", *calls) == TECHNICAL_LINE
    assert len(talk.model.requests) == MODEL_CALL_LIMIT == 6
    said = [m.content for m in talk.messages if m.type == "ai" and m.content]
    assert said == [TECHNICAL_LINE]


class ForgetfulGuard(SpeechGuard):
    """Speaks the right text and leaves the stored message as it was."""

    async def aafter_agent(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        update = await super().aafter_agent(state, runtime) or {}
        update.pop("messages", None)
        return update or None


@pytest.mark.xfail(
    strict=True, raises=AssertionError, reason="mutant: stored message not rewritten"
)
async def test_mutant_the_stored_message_is_not_rewritten() -> None:
    _, *rest = build_middleware()
    await stored_after_the_call_limit([ForgetfulGuard(), *rest])


async def test_a_failed_turn_does_not_poison_the_next() -> None:
    model = ScriptedModel(script=[RuntimeError("a"), RuntimeError("b"), "All good now."])
    talk = Caller(build_stub_agent(model, StubStore(), InMemorySaver()))

    assert await talk.say("hello") == TECHNICAL_LINE
    assert await talk.say("hello?") == "All good now."
