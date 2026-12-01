"""A2: what a tool returns is never spoken, and only approved text is."""

from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from receptionist.agent.lines import TECHNICAL_LINE
from receptionist.agent.stub import SECRET, StubStore, build_stub_agent
from tests.agent.fakes import Caller, ScriptedModel, call_tool


def caller(script: list[Any], stream_mode: Any = "custom") -> Caller:
    model = ScriptedModel(script=script)
    return Caller(build_stub_agent(model, StubStore(), InMemorySaver()), stream_mode)


async def lookup_spoken(stream_mode: Any) -> str:
    script = [call_tool("lookup", topic="file"), "Done, I have your file."]
    return await caller(script, stream_mode).say("Look up my file")


async def test_tool_output_is_never_spoken() -> None:
    spoken = await lookup_spoken("custom")

    assert SECRET not in spoken
    assert spoken == "Done, I have your file."


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: adapter's default mode")
async def test_mutant_messages_mode_speaks_tool_output() -> None:
    assert SECRET not in await lookup_spoken("messages")


async def test_text_beside_a_tool_call_is_not_spoken() -> None:
    draft = call_tool("lookup", topic="file")
    draft.content = "Let me say something unapproved."

    assert await caller([draft, "Done."]).say("Look up my file") == "Done."


async def test_spoken_text_equals_the_stored_message() -> None:
    model = ScriptedModel(script=["First.", "Second."])
    talk = Caller(build_stub_agent(model, StubStore(), InMemorySaver()))
    await talk.say("one")
    await talk.say("two")

    stored = [m.content for m in model.requests[1] if m.type == "ai"]
    assert stored == ["First."]


async def test_an_empty_reply_becomes_the_technical_line() -> None:
    assert await caller([""]).say("hello") == TECHNICAL_LINE
