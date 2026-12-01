"""The firm's page, what it reads, and the token that lets it join a call. Loopback only."""

import sys
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from livekit.api import AccessToken, RoomAgentDispatch, RoomConfiguration, VideoGrants

from receptionist.agent.firm import NotLoaded, open_firm
from receptionist.data.calls import CallLog, CallRecord, CallRow
from receptionist.data.schema import open_engine
from receptionist.settings import AGENT_NAME, Settings, get_rule_settings, get_settings

HOST = "127.0.0.1"
PORT = 8000
DIST = Path(__file__).parents[3] / "frontend" / "dist"
NOT_BUILT = (
    "The page is not built. Run `npm --prefix frontend ci && npm --prefix frontend run build`."
)


def build_app(settings: Settings, log: CallLog, dist: Path = DIST) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/")
    def page() -> Response:
        index = dist / "index.html"
        if not index.is_file():
            return PlainTextResponse(NOT_BUILT, status_code=503)
        # The files it names change with every build.
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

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
        return {"url": settings.livekit_url, "token": jwt, "call_id": room}

    @app.get("/api/calls")
    def calls() -> list[CallRow]:
        return log.calls()

    @app.get("/api/calls/{call_id}")
    def call(call_id: str) -> CallRecord:
        return log.call(call_id)

    app.mount("/assets", StaticFiles(directory=dist / "assets", check_dir=False))
    return app


def create_app() -> FastAPI:
    rules = get_rule_settings()
    open_firm(rules)  # refuses a database that was never loaded
    return build_app(get_settings(), CallLog(open_engine(rules.database)))


def main() -> int:
    try:
        app = create_app()
    except NotLoaded as error:
        print(error, file=sys.stderr)
        return 1
    uvicorn.run(app, host=HOST, port=PORT)
    return 0
