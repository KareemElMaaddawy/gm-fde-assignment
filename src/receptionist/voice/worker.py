"""The LiveKit worker: one job per call."""

from langgraph.checkpoint.memory import InMemorySaver
from livekit.agents import AgentServer, JobContext, inference

from receptionist.agent.context import CallContext
from receptionist.agent.lines import GREETING
from receptionist.agent.model import build_model
from receptionist.agent.stub import StubStore, build_stub_agent
from receptionist.settings import AGENT_NAME, get_settings
from receptionist.voice.providers import build_stt, build_tts
from receptionist.voice.session import ReceptionistAgent, build_session


async def answer_call(ctx: JobContext) -> None:
    settings = get_settings()
    context = CallContext(call_id=ctx.room.name)
    graph = build_stub_agent(build_model(settings), StubStore(), InMemorySaver())
    session = build_session(
        graph,
        context,
        stt=build_stt(settings),
        tts=build_tts(settings),
        vad=inference.VAD(model="silero"),
    )
    # Nothing about a call is uploaded to LiveKit.
    await session.start(ReceptionistAgent(settings), room=ctx.room, record=False)
    # Through `say`, not the agent: a scripted line needs no model and no guard.
    session.say(GREETING)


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
