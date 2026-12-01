import base64
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from receptionist.data.calls import CallLog
from receptionist.data.schema import create_all, open_engine
from receptionist.settings import AGENT_NAME, Settings
from receptionist.web.app import DIST, HOST, build_app

ROOT = Path(__file__).parents[2]


def settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        openrouter_api_key="test",  # type: ignore[arg-type]
        openai_api_key="test",  # type: ignore[arg-type]
        livekit_api_secret="a-secret-for-tests-that-is-long-enough",  # type: ignore[arg-type]
    )


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    return tmp_path / "dist"


@pytest.fixture
def client(tmp_path: Path, dist: Path) -> TestClient:
    engine = open_engine(tmp_path / "firm.db")
    create_all(engine)
    return TestClient(build_app(settings(), CallLog(engine), dist))


def claims(body: dict[str, str]) -> dict[str, object]:
    payload = body["token"].split(".")[1]
    decoded: dict[str, object] = json.loads(base64.urlsafe_b64decode(payload + "=="))
    return decoded


def build_into(dist: Path) -> None:
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<p>the built page</p>")
    (dist / "assets" / "page.js").write_text("run()")


def test_token_dispatches_the_agent_to_a_new_room(client: TestClient) -> None:
    first, second = (claims(client.get("/token").json()) for _ in range(2))

    assert first["roomConfig"] == {"agents": [{"agentName": AGENT_NAME}]}
    assert first["video"] != second["video"]


def test_the_call_id_is_the_room_in_the_token(client: TestClient) -> None:
    """The worker keys the record on the room's name, so the page must know it."""
    bodies = [client.get("/token").json() for _ in range(2)]
    for body in bodies:
        video = claims(body)["video"]
        assert isinstance(video, dict)
        assert (video["room"], video["roomJoin"]) == (body["call_id"], True)
    assert bodies[0]["call_id"] != bodies[1]["call_id"]


def test_the_page_is_served_from_the_build(client: TestClient, dist: Path) -> None:
    build_into(dist)
    assert "the built page" in client.get("/").text
    assert client.get("/assets/page.js").text == "run()"


def test_a_new_build_is_not_hidden_by_the_cache(client: TestClient, dist: Path) -> None:
    build_into(dist)
    assert client.get("/").headers["cache-control"] == "no-cache"


def test_without_a_build_it_names_the_command(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 503
    assert "npm --prefix frontend run build" in response.text


def test_the_page_is_looked_for_in_the_frontend_folder() -> None:
    assert DIST == ROOT / "frontend" / "dist"


def test_nothing_outside_the_build_is_served(client: TestClient, dist: Path) -> None:
    build_into(dist)
    for path in ("/assets/../../firm.db", "/assets/%2e%2e/%2e%2e/firm.db", "/firm.db"):
        assert client.get(path).status_code == 404


def test_package_json_holds_exact_versions() -> None:
    package = json.loads((ROOT / "frontend" / "package.json").read_text())
    versions = {**package["dependencies"], **package["devDependencies"]}
    assert "livekit-client" in versions
    assert all(version[0].isdigit() for version in versions.values()), versions


def test_only_loopback() -> None:
    assert HOST == "127.0.0.1"
