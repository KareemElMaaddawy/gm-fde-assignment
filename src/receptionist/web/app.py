"""The caller's page, and the token that lets it join a call. Loopback only."""

from datetime import timedelta
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI
from fastapi.responses import FileResponse
from livekit.api import AccessToken, RoomAgentDispatch, RoomConfiguration, VideoGrants

from receptionist.settings import AGENT_NAME, Settings, get_settings

HOST = "127.0.0.1"
PORT = 8000
PAGE = Path(__file__).parent / "static" / "index.html"


def build_app(settings: Settings) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/")
    def page() -> FileResponse:
        return FileResponse(PAGE)

    @app.get("/token")
    def token() -> dict[str, str]:
        # A new room per call: dispatch in a token only happens when the room is created.
        room = f"call-{uuid4().hex}"
        jwt = (
            AccessToken(settings.livekit_api_key, settings.livekit_api_secret.get_secret_value())
            .with_identity(f"caller-{uuid4().hex[:8]}")
            .with_ttl(timedelta(minutes=10))
            .with_grants(VideoGrants(room_join=True, room=room))
            .with_room_config(RoomConfiguration(agents=[RoomAgentDispatch(agent_name=AGENT_NAME)]))
            .to_jwt()
        )
        return {"url": settings.livekit_url, "token": jwt}

    return app


def create_app() -> FastAPI:
    return build_app(get_settings())
