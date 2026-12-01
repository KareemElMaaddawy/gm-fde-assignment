"""The session is built with the voice settings of spec 3.1."""

import asyncio
import json
import logging
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from livekit.agents import AgentHandoff, inference, llm
from livekit.agents.voice import ConversationItemAddedEvent
from livekit.plugins.langchain import LLMAdapter

from receptionist.agent.context import CallContext
from receptionist.agent.stub import SECRET, StubStore, build_stub_agent
from receptionist.settings import Settings
from receptionist.voice.session import ReceptionistAgent, TurnRecorder, build_session
from tests.agent.fakes import ScriptedModel, call_tool, history_errors
from tests.voice.fakes import FakeSTT, FakeTTS, FakeVAD, call


async def test_every_setting_in_spec_3_1() -> None:
    graph = build_stub_agent(ScriptedModel(script=[]), StubStore(), InMemorySaver())
    session = build_session(
        graph, CallContext(call_id="c"), stt=FakeSTT(), tts=FakeTTS(1), vad=FakeVAD()
    )
    options = session.options

    assert isinstance(session.llm, LLMAdapter)
    assert session.llm._stream_mode == "custom"
    assert session.llm._config == {"configurable": {"thread_id": "c"}}
    interruption = options.interruption
    assert interruption["enabled"] is True
    assert interruption["mode"] == "vad"
    assert interruption["min_duration"] == 0.6
    assert interruption["min_words"] == 0
    detector = session.turn_detection
    assert isinstance(detector, inference.TurnDetector)
    assert detector.model == "turn-detector-v1-mini"
    assert options.endpointing["min_delay"] == 0.7
    assert options.endpointing["max_delay"] == 3.0
    assert options.preemptive_generation["enabled"] is False
    assert options.aec_warmup_duration is None
    assert options.user_away_timeout == 15.0
    assert options.stt_context_options["keyterms"] == []
    assert options.stt_context_options["keyterm_detection"]["enabled"] is False
    assert session.conn_options.llm_conn_options.max_retry == 0


def test_agent_carries_no_instructions() -> None:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        openrouter_api_key="test",  # type: ignore[arg-type]
        openai_api_key="test",  # type: ignore[arg-type]
    )
    assert ReceptionistAgent(settings).instructions == ""


def message(text: str, **kwargs: Any) -> ConversationItemAddedEvent:
    item = llm.ChatMessage(role="assistant", content=[text], **kwargs)
    return ConversationItemAddedEvent(item=item)


def test_only_the_spoken_reply_can_be_marked_heard() -> None:
    context = CallContext(call_id="c")
    recorder = TurnRecorder(context)
    context.speak("An offer.")

    recorder.on_item(message("A scripted line."))
    assert not context.heard
    recorder.on_item(message("An offer.", interrupted=True))
    assert not context.heard
    recorder.on_item(message("An offer."))
    assert context.heard


def test_handoffs_are_ignored() -> None:
    recorder = TurnRecorder(CallContext(call_id="c"))
    recorder.on_item(ConversationItemAddedEvent(item=AgentHandoff(new_agent_id="a")))


def test_one_json_line_per_turn(caplog: pytest.LogCaptureFixture) -> None:
    recorder = TurnRecorder(CallContext(call_id="c"))
    with caplog.at_level(logging.INFO, logger="receptionist.voice"):
        recorder.on_item(message("Hi.", metrics={"e2e_latency": 1.23456, "llm_node_ttft": 0.5}))

    (record,) = caplog.records
    line = json.loads(record.message)
    assert line == {
        "event": "turn",
        "interrupted": False,
        "llm_node_ttft": 0.5,
        "e2e_latency": 1.235,
    }


async def test_interrupting_a_tool_by_voice_leaves_valid_history(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The same property as A3, with the interruption coming through a real session."""
    monkeypatch.setattr("receptionist.agent.stub.LOOKUP_SECONDS", 30)
    model = ScriptedModel(script=[call_tool("lookup", topic="file"), "Of course.", "Of course."])
    graph = build_stub_agent(model, StubStore(), InMemorySaver())
    async with call(graph) as c:
        await c.say("Look up my file")
        await c.until_state("thinking")
        await c.until(lambda: len(model.requests) == 1)
        await asyncio.sleep(0.2)
        await c.vad.speak(0.8, stop=False)
        c.stt.final("Actually, one more thing")
        await c.vad.stop_speaking()
        await c.until(lambda: len(model.requests) >= 2)
        await c.until(lambda: c.context.spoken == "Of course.")

    assert history_errors(model.requests[1]) == []
    assert all(SECRET not in (i.text_content or "") for i in c.session.history.messages())
