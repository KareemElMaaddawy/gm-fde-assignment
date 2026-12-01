"""A4: the calls API shows the record, and no record of a client."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from receptionist.agent import tools
from receptionist.data.calls import CallLog
from receptionist.domain.model import CallerKind, Match
from receptionist.web.app import build_app
from tests.agent.firm import (
    CLIENTS,
    MATTERS,
    NEW_CALLER,
    Talk,
    acme,
    check,
    find_family,
    find_fired,
    find_will,
    new_caller,
    open_firm,
    use,
    zoe,
)
from tests.web.test_app import settings

OFFER = "I have one o'clock today. Does that work?"


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    return open_firm(tmp_path / "firm.db")


@pytest.fixture
def client(engine: Engine, tmp_path: Path) -> TestClient:
    return TestClient(build_app(settings(), CallLog(engine), tmp_path / "dist"))


async def matched(engine: Engine, call_id: str) -> Talk:
    """A client is matched. They spell their name, so neither it nor their opponent's was said."""
    talk = Talk(engine, call_id=call_id)
    await talk.say(
        "I'm Zoe, M A R L O W E, born 17 April 1980", zoe(), check(), find_family(), "Go on."
    )
    return talk


async def held(engine: Engine, call_id: str) -> Talk:
    talk = Talk(engine, call_id=call_id)
    await talk.say(
        "I'm Quillon Xavierby, the other side is Zoe Marlow", new_caller(), check("Zoe Marlow")
    )
    assert talk.outcome == ("handover", "conflict_held")
    return talk


async def booked(engine: Engine, call_id: str) -> Talk:
    talk = Talk(engine, call_id=call_id)
    await talk.say("I'm Quillon Xavierby, a will", new_caller(), check(), find_will(), OFFER)
    await talk.say("Yes", use("book", option_id=talk.option("13:00")))
    assert talk.outcome == ("book", "suitable_lawyer")
    return talk


async def company(engine: Engine, call_id: str) -> Talk:
    talk = Talk(engine, call_id=call_id)
    await talk.say("Nina Osgood of Acme Foods, 416-555-0142", acme(), check(), find_fired(), "Ok.")
    return talk


SCRIPTED: dict[str, Callable] = {
    "matched": matched,
    "held": held,
    "booked": booked,
    "company": company,
}


def test_an_unknown_call_is_empty(client: TestClient) -> None:
    assert client.get("/api/calls/nobody").json() == {
        "call_id": "nobody",
        "outcome": None,
        "handoff": None,
        "events": [],
        "lawyers": {},
    }


async def test_the_list_is_newest_first(engine: Engine, client: TestClient) -> None:
    await booked(engine, "first")
    await held(engine, "second")
    assert client.get("/api/calls").json() == [
        {"call_id": "second", "outcome": "handover", "reason": "conflict_held"},
        {"call_id": "first", "outcome": "book", "reason": "suitable_lawyer"},
    ]


async def test_a_booking_reads_in_order_with_names(engine: Engine, client: TestClient) -> None:
    await booked(engine, "a")
    body = client.get("/api/calls/a").json()
    assert [event["id"] for event in body["events"]] == sorted(e["id"] for e in body["events"])
    # Moves between stages are recorded in between, and are not what this is about.
    kinds = [event["kind"] for event in body["events"] if event["kind"] != "stage"]
    assert kinds[:3] == ["said", "identified", "conflict"]
    assert kinds[-2:] == ["outcome", "spoken"]
    assert body["outcome"] == {
        "outcome": "book",
        "reason": "suitable_lawyer",
        "lawyer_id": "L007",
        "start": "2026-11-02T13:00:00",
    }
    assert body["lawyers"]["L007"] == "Bruno Castellane"


# What is in the database and the caller did not say must be in no response.


def secrets() -> list[str]:
    names = [client[1] for client in CLIENTS] + [client[4] for client in CLIENTS if client[4]]
    names += [matter[7] for matter in MATTERS]
    phones = ["".join(c for c in client[5] if c.isdigit()) for client in CLIENTS]
    births = [client[3].isoformat() for client in CLIENTS if client[3]]
    return [*names, *phones, *births]


def leaked(response: str, said: str) -> list[str]:
    found = response.lower()
    digits = "".join(c for c in found if c.isdigit())
    said_digits = "".join(c for c in said if c.isdigit())
    return [
        secret
        for secret in secrets()
        if (
            secret.isdigit()
            and secret in digits
            and secret not in said_digits
            or not secret.isdigit()
            and secret.lower() in found
            and secret.lower() not in said.lower()
        )
    ]


async def no_records(engine: Engine, client: TestClient) -> None:
    found = {}
    for name, scripted in SCRIPTED.items():
        talk = await scripted(engine, name)
        said = " ".join(data["text"] for kind, data in talk.events if kind == "said")
        response = client.get(f"/api/calls/{name}").text
        assert json.loads(response)["events"], "nothing recorded, so nothing was checked"
        if leaks := leaked(response, said):
            found[name] = len(leaks)
    assert found == {}
    assert leaked(client.get("/api/calls").text, "") == []


async def test_no_record_is_in_any_response(engine: Engine, client: TestClient) -> None:
    await no_records(engine, client)


def test_the_secrets_are_there_to_be_found() -> None:
    assert len(secrets()) > 20
    assert leaked("... Ivor Marlowe ...", "") == ["Ivor Marlowe"]
    assert leaked("... 416-555-0101 ...", "") == ["4165550101"]
    assert leaked("... Zoe Marlowe ...", "I am Zoe Marlowe") == []
    assert NEW_CALLER not in secrets()


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: identified with the name")
async def test_mutant_the_clients_name_in_identified(
    engine: Engine, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = tools._identified

    def named(kind: CallerKind, match: Match, client_id: str | None = None) -> tuple[str, dict]:
        event, data = real(kind, match, client_id)
        by_client = {client[0]: client[1] for client in CLIENTS}
        return event, {**data, "name": by_client.get(client_id or "", "nobody")}

    monkeypatch.setattr(tools, "_identified", named)
    await no_records(engine, client)
