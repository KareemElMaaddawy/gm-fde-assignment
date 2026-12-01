"""The worker answers with the real agent, greets, and keeps the job open until writes land."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from livekit.agents import AgentSession
from sqlalchemy import select

from receptionist.agent.context import CallContext
from receptionist.agent.lines import GREETING
from receptionist.data import schema
from receptionist.voice import worker
from tests.agent.fakes import ScriptedModel
from tests.agent.firm import open_firm
from tests.voice.fakes import FakeSTT, FakeTTS, FakeVAD, Microphone, Speaker


async def test_a_call_is_answered_by_the_real_agent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = open_firm(tmp_path / "firm.db")
    monkeypatch.setenv("RECEPTIONIST_DATABASE", str(tmp_path / "firm.db"))
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    built: list[str] = []
    real_agent, real_start = worker.build_agent, AgentSession.start

    def build_agent(*args: Any, **kwargs: Any) -> Any:
        built.append("real")
        return real_agent(*args, **kwargs)

    async def start(self: Any, agent: Any, *, room: Any, record: bool) -> None:
        assert record is False
        self.input.audio, self.output.audio = Microphone(), Speaker()
        await real_start(self, agent, record=False)
        started.append(self)

    started: list[Any] = []
    monkeypatch.setattr(worker, "build_agent", build_agent)
    monkeypatch.setattr(worker, "build_model", lambda settings: ScriptedModel(script=[]))
    monkeypatch.setattr(worker, "build_stt", lambda settings: FakeSTT())
    monkeypatch.setattr(worker, "build_tts", lambda settings: FakeTTS(0.1))
    monkeypatch.setattr(worker.inference, "VAD", lambda **kwargs: FakeVAD())
    monkeypatch.setattr(AgentSession, "start", start)
    callbacks: list[Any] = []
    contexts: list[CallContext] = []
    ended: list[str] = []

    def new_context(call_id: str) -> CallContext:
        contexts.append(CallContext(call_id))
        return contexts[-1]

    async def delete_room() -> None:
        ended.append("room deleted")

    monkeypatch.setattr(worker, "CallContext", new_context)
    context: Any = SimpleNamespace(
        room=SimpleNamespace(name="call-9"),
        add_shutdown_callback=callbacks.append,
        shutdown=lambda reason: ended.append("shutdown"),
        delete_room=delete_room,
    )
    await worker.answer_call(context)
    try:
        assert built == ["real"]
        assert started[0].options.user_away_timeout == 15.0
        (done,) = callbacks
        await done()
        with engine.connect() as connection:
            rows = connection.execute(select(schema.events)).all()
        assert [(row.call_id, row.kind, row.data) for row in rows][:2] == [
            ("call-9", "stage", {"from": None, "to": "greeting"}),
            ("call-9", "spoken", {"text": GREETING}),
        ]
        # A call that ends in any other way leaves the room alone.
        started[0].emit("close", None)
        assert (len(callbacks), ended) == (1, [])
        # The agent hung up: the room is deleted, which ends the call on the page.
        contexts[0].hang_up = True
        started[0].emit("close", None)
        assert ended == ["shutdown"]
        await callbacks[-1]()
        assert ended == ["shutdown", "room deleted"]
    finally:
        await started[0].aclose()
        engine.dispose()
