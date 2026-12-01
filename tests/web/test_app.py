import base64
import json

from fastapi.testclient import TestClient

from receptionist.settings import AGENT_NAME, Settings
from receptionist.web.app import HOST, build_app


def client() -> TestClient:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        openrouter_api_key="test",  # type: ignore[arg-type]
        openai_api_key="test",  # type: ignore[arg-type]
        livekit_api_secret="a-secret-for-tests-that-is-long-enough",  # type: ignore[arg-type]
    )
    return TestClient(build_app(settings))


def claims(body: dict[str, str]) -> dict[str, object]:
    payload = body["token"].split(".")[1]
    decoded: dict[str, object] = json.loads(base64.urlsafe_b64decode(payload + "=="))
    return decoded


def test_token_dispatches_the_agent_to_a_new_room() -> None:
    c = client()
    first, second = (claims(c.get("/token").json()) for _ in range(2))

    assert first["roomConfig"] == {"agents": [{"agentName": AGENT_NAME}]}
    assert first["video"] != second["video"]


def test_page_pins_the_client_library() -> None:
    page = client().get("/").text

    assert "livekit-client@2.25.0" in page
    assert "integrity=" in page


def test_only_loopback() -> None:
    assert HOST == "127.0.0.1"
