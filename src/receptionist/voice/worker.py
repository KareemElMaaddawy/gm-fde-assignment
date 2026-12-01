"""The LiveKit worker: one job per call."""

import asyncio
import sys
from dataclasses import dataclass
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph.state import CompiledStateGraph
from livekit.agents import AgentServer, AgentSession, JobContext, cli, inference, stt, tts, vad

from receptionist.agent.assemble import build_agent
from receptionist.agent.context import CallContext
from receptionist.agent.firm import Firm, NotLoaded, open_firm
from receptionist.agent.lines import GREETING
from receptionist.agent.model import build_model
from receptionist.settings import AGENT_NAME, Settings, get_rule_settings, get_settings
from receptionist.voice.providers import build_stt, build_tts
from receptionist.voice.record import Recorder
from receptionist.voice.session import AWAY_S, ReceptionistAgent, build_session
from receptionist.voice.silence import SilenceWatch


@dataclass(frozen=True, slots=True)
class VoiceCall:
    session: AgentSession[None]
    agent: ReceptionistAgent
    recorder: Recorder
    watch: SilenceWatch

    def greet(self) -> None:
        # Through `say`, not the agent: a scripted line needs no model.
        self.recorder.greeted()
        self.recorder.spoken(GREETING)
        self.session.say(GREETING)


def build_call(
    graph: CompiledStateGraph[Any, Any, Any, Any],
    firm: Firm,
    context: CallContext,
    settings: Settings,
    *,
    stt: stt.STT,
    tts: tts.TTS,
    vad: vad.VAD,
    away_s: float = AWAY_S,
) -> VoiceCall:
    recorder = Recorder(firm, context)
    session = build_session(
        graph, context, stt=stt, tts=tts, vad=vad, away_s=away_s, recorder=recorder
    )
    watch = SilenceWatch(session, firm, context, recorder)
    return VoiceCall(session, ReceptionistAgent(settings, recorder), recorder, watch)


async def answer_call(ctx: JobContext) -> None:
    settings = get_settings()
    # The room's name is the call id, which the page also got with its token.
    context = CallContext(call_id=ctx.room.name)
    # In a thread: both read the database, and a call must not block the event loop.
    firm = await asyncio.to_thread(open_firm, get_rule_settings())
    graph = await asyncio.to_thread(build_agent, build_model(settings), firm, InMemorySaver())
    call = build_call(
        graph,
        firm,
        context,
        settings,
        stt=build_stt(settings),
        tts=build_tts(settings),
        vad=inference.VAD(model="silero"),
    )
    ctx.add_shutdown_callback(call.recorder.done)

    def on_close(_: object) -> None:
        # The agent hung up. Deleting the room is what ends the call on the page.
        if context.hang_up:
            ctx.add_shutdown_callback(delete_room)
            ctx.shutdown(reason="the agent hung up")

    async def delete_room() -> None:
        await ctx.delete_room()

    call.session.on("close", on_close)
    # Nothing about a call is uploaded to LiveKit.
    await call.session.start(call.agent, room=ctx.room, record=False)
    call.greet()


def build_server() -> AgentServer:
    settings = get_settings()
    server = AgentServer(
        # Passed explicitly: pydantic reads `.env` without putting it in the environment.
        ws_url=settings.livekit_url,
        api_key=settings.livekit_api_key,
        api_secret=settings.livekit_api_secret.get_secret_value(),
        host="127.0.0.1",
    )
    server.rtc_session(answer_call, agent_name=AGENT_NAME)
    return server


def main() -> int:
    try:
        open_firm(get_rule_settings())
    except NotLoaded as error:
        print(error, file=sys.stderr)
        return 1
    cli.run_app(build_server())
    return 0
