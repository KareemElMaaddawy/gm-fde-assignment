"""A8: each tool, called too early, at the right time, and when a rule decides for it."""

import json
from datetime import datetime
from typing import Any

import pytest
from langchain_core.messages import AIMessage
from sqlalchemy import Engine

from receptionist.agent import tools
from receptionist.agent.lines import HANDOVER_LINE, REDIRECT_LINE, TECHNICAL_LINE
from receptionist.agent.tools import Desk, build_tools
from receptionist.data import schema
from receptionist.domain.model import Area, Side, Topic
from tests.agent.firm import (
    EMPLOYEE,
    Talk,
    acme,
    check,
    find,
    find_family,
    find_fired,
    find_will,
    new_caller,
    use,
    wrong_zoe,
    zoe,
)

GO_ON = "And what is it about?"
HELLO = "Hello, I'm Quillon Xavierby"


def last(talk: Talk) -> dict[str, Any]:
    return dict(json.loads(talk.results[-1]))


async def new(talk: Talk, *script: AIMessage | str) -> str:
    """A new caller who is clear."""
    return await talk.say(HELLO, new_caller(), check(), *script)


# Called too early: what is missing, and the run goes on.

EARLY: dict[str, AIMessage] = {
    "check_conflict": check(),
    "find_option": find_will(),
    "connect": use("connect", option_id="opt-1"),
    "book": use("book", option_id="opt-1"),
}


@pytest.mark.parametrize("name", EARLY)
async def test_before_they_are_identified(name: str, talk: Talk) -> None:
    assert await talk.say("Hello", EARLY[name], GO_ON) == GO_ON
    assert last(talk)["missing"].startswith("identify_caller")
    assert talk.outcome is None


@pytest.mark.parametrize("name", ["find_option", "connect", "book"])
async def test_before_the_check(name: str, talk: Talk) -> None:
    assert await talk.say(HELLO, new_caller(), EARLY[name], GO_ON) == GO_ON
    assert last(talk)["missing"].startswith("check_conflict")
    assert talk.outcome is None


@pytest.mark.parametrize("name", ["connect", "book"])
async def test_before_an_option_was_found(name: str, talk: Talk) -> None:
    assert await new(talk, EARLY[name], GO_ON) == GO_ON
    assert last(talk)["missing"].startswith("option_id")
    assert talk.outcome is None


@pytest.mark.parametrize("name", ["check_conflict", "find_option"])
async def test_after_one_failed_try_nothing_happens(name: str, talk: Talk) -> None:
    assert await talk.say("I'm Zoe Marlowe", wrong_zoe(), EARLY[name], GO_ON) == GO_ON
    assert last(talk)["missing"].startswith("identify_caller")
    assert not [e for e in talk.events if e[0] in ("conflict", "decision")]


async def test_a_refused_book_gets_a_model_reply(talk: Talk) -> None:
    await new(talk, find_will(), "One moment.")
    reply = await talk.say("Yes", use("book", option_id="opt-1"), GO_ON)
    assert reply == GO_ON
    assert reply != TECHNICAL_LINE


async def test_connect_refuses_a_slot_and_book_a_connection(talk: Talk) -> None:
    await new(talk, find_will(), "I have one o'clock today.")
    await talk.say("Yes", use("connect", option_id="opt-1"), GO_ON)
    assert last(talk)["missing"].startswith("option_id")
    await talk.say("Fired", find_fired(), GO_ON)
    (connect,) = talk.state["options"]
    await talk.say("Yes", use("book", option_id=connect), GO_ON)
    assert last(talk)["missing"].startswith("option_id")
    assert talk.outcome is None


# identify_caller


async def test_matched(talk: Talk) -> None:
    await talk.say("I'm Zoe Marlowe, April 17 1980", zoe(), GO_ON)
    assert last(talk) == {"result": "matched"}
    assert talk.state["client_id"] == "C001"


async def test_a_company_is_matched(talk: Talk) -> None:
    await talk.say("I'm Nina Osgood", acme(), GO_ON)
    assert last(talk) == {"result": "matched"}
    assert talk.state["client_id"] == "C002"


async def test_ambiguous_is_a_failed_try(talk: Talk) -> None:
    claim = use("identify_caller", kind="individual", name="Jane Holt", dob="1975-01-02")
    await talk.say("I'm Jane Holt", claim, GO_ON)
    assert last(talk) == {"result": "ambiguous"}
    assert talk.state["client_id"] is None
    await talk.say("Jane Holt", use("identify_caller", **claim.tool_calls[0]["args"]))
    assert talk.outcome == ("handover", "identity_failed")


async def test_none_is_a_failed_try(talk: Talk) -> None:
    await talk.say("I'm Zoe Marlowe", wrong_zoe(), GO_ON)
    assert last(talk) == {"result": "none"}
    assert talk.state["failed_tries"] == 1
    assert talk.outcome is None


async def test_new_is_none_and_not_a_failed_try(talk: Talk) -> None:
    for _ in range(3):
        await talk.say(HELLO, new_caller(), GO_ON)
    assert last(talk) == {"result": "none"}
    assert talk.state.get("failed_tries", 0) == 0
    assert talk.outcome is None


async def test_two_failed_tries_hand_over(talk: Talk) -> None:
    await talk.say("I'm Zoe Marlowe", wrong_zoe(), GO_ON)
    reply = await talk.say("Zoe Marlowe", wrong_zoe(), "unreachable")
    assert talk.outcome == ("handover", "identity_failed")
    assert reply == HANDOVER_LINE
    assert talk.unused == 1


async def test_failed_tries_count_after_a_switch_to_new(talk: Talk) -> None:
    await talk.say("I'm Zoe Marlowe", wrong_zoe(), GO_ON)
    await talk.say("I'm new", new_caller(), check(), GO_ON)
    assert talk.state["gate"] == "clear"
    await talk.say("No, a client", wrong_zoe())
    assert talk.outcome == ("handover", "identity_failed")


async def test_a_match_after_a_failed_try(talk: Talk) -> None:
    await talk.say("I'm Zoe Marlowe", wrong_zoe(), GO_ON)
    await talk.say("Sorry, April 17", zoe(), check("Ivor Marlowe"), GO_ON)
    assert talk.state["gate"] == "clear"


@pytest.mark.parametrize("name", ["Quillon", "Mr. Xavierby", "Q. Xavierby", "Quillon X.", ""])
async def test_not_a_full_name_is_name_unclear(name: str, talk: Talk) -> None:
    await talk.say("Hello", new_caller(name), GO_ON)
    assert last(talk) == {"result": "name_unclear"}
    assert talk.state.get("kind") is None
    assert talk.outcome is None


async def test_name_unclear_twice_hands_over(talk: Talk) -> None:
    await talk.say("Hello", new_caller("Quillon"), GO_ON)
    reply = await talk.say("Hello", new_caller("Quillon"), "unreachable")
    assert talk.outcome == ("handover", "name_unclear")
    assert (reply, talk.unused) == (HANDOVER_LINE, 1)


async def test_name_unclear_once_and_then_clear(talk: Talk) -> None:
    await talk.say("Hello", new_caller("Quillon"), GO_ON)
    await talk.say("Quillon Xavierby", new_caller(), GO_ON)
    assert talk.state["kind"] == "new"
    assert talk.outcome is None


async def test_name_unclear_for_a_client_too(talk: Talk) -> None:
    claim = {"kind": "individual", "name": "Zoe", "dob": "1980-04-17"}
    await talk.say("Zoe", use("identify_caller", **claim), GO_ON)
    await talk.say("Zoe", use("identify_caller", **claim))
    assert talk.outcome == ("handover", "name_unclear")


async def test_a_companys_contact_needs_a_full_name(talk: Talk) -> None:
    await talk.say("Acme", acme(contact="Nina"), GO_ON)
    assert last(talk) == {"result": "name_unclear"}


@pytest.mark.parametrize(
    "call",
    [
        use("identify_caller", kind="individual", name="Zoe Marlowe"),
        acme(contact=None),
        acme(contact=" "),
        acme(phone=None),
        acme(phone=""),
        acme(name=""),
    ],
)
async def test_something_missing_is_not_a_try(call: AIMessage, talk: Talk) -> None:
    args = call.tool_calls[0]["args"]
    for _ in range(3):
        await talk.say("Hello", use("identify_caller", **args), GO_ON)
    assert "missing" in last(talk)
    assert talk.state.get("failed_tries", 0) == 0
    assert talk.outcome is None


@pytest.mark.parametrize("name", ["", "Quillon Xavierby", "Acme Foods"])
async def test_a_new_company_hands_over(name: str, talk: Talk) -> None:
    call = use("identify_caller", kind="new_company", name=name)
    assert await talk.say("I'm calling for Bolt", call, "unreachable") == HANDOVER_LINE
    assert (talk.outcome, talk.unused) == (("handover", "new_company"), 1)


async def test_an_invalid_date_is_refused_and_the_run_goes_on(talk: Talk) -> None:
    call = use("identify_caller", kind="individual", name="Zoe Marlowe", dob="April 17th")
    assert await talk.say("Zoe Marlowe", call, GO_ON) == GO_ON
    assert talk.state.get("failed_tries", 0) == 0


# find_option


async def test_connect_is_found_for_a_new_caller(talk: Talk) -> None:
    await new(talk, find_fired(), GO_ON)
    expected = [{"option_id": "opt-1", "lawyer": "Tobias Vanterpool"}]
    assert last(talk) == {"result": "connect", "options": expected}


async def test_slots_are_found(talk: Talk) -> None:
    await new(talk, find_will(), GO_ON)
    found = last(talk)
    assert found["result"] == "slots"
    assert found["options"][0] == {
        "option_id": "opt-1",
        "lawyer": "Bruno Castellane",
        "day": "Monday, November 2",
        "time": "1:00 PM",
    }
    assert [o["time"] for o in found["options"]] == ["1:00 PM", "1:30 PM", "2:00 PM"]


async def test_the_own_lawyer_for_the_own_matter(talk: Talk) -> None:
    # Not taking new clients, and busy until noon, but their own.
    await talk.say("I'm Zoe Marlowe", zoe(), check("Ivor Marlowe"), find_family(), GO_ON)
    assert {o["lawyer"] for o in last(talk)["options"]} == {"Rosalind Ferreira"}
    assert talk.events[-2][1]["reason"] == "own_lawyer"


async def test_the_file_decides_the_area_of_an_own_matter(talk: Talk) -> None:
    wrong = find(Area.WILLS, Topic.PROBATE)
    await talk.say("I'm Zoe Marlowe", zoe(), check("Ivor Marlowe"), wrong, GO_ON)
    assert {o["lawyer"] for o in last(talk)["options"]} == {"Rosalind Ferreira"}


async def test_another_opponent_is_a_new_problem(talk: Talk) -> None:
    await talk.say("I'm Zoe Marlowe", zoe(), check("Rita Abernathy"), find_fired(), GO_ON)
    assert talk.events[-2][1]["relation"] == "new"
    assert {o["lawyer"] for o in last(talk)["options"]} == {"Tobias Vanterpool"}


async def test_a_past_client_gets_the_former_lawyer(talk: Talk) -> None:
    petra = use("identify_caller", kind="individual", name="Petra Quill", dob="1991-09-30")
    await talk.say("I'm Petra Quill", petra, check(), find_fired(), GO_ON)
    assert talk.events[-2][1]["reason"] == "former_lawyer"
    assert {o["lawyer"] for o in last(talk)["options"]} == {"Grace Holloway"}


async def test_a_matter_that_is_not_clear_hands_over(talk: Talk) -> None:
    """A client who names nobody and whose two open matters have the same area and topic."""
    with talk.engine.begin() as connection:
        connection.execute(schema.matters.insert(), another_matter())
    reply = await talk.say("I'm Zoe Marlowe", zoe(), check(), find_family(), "unreachable")
    assert talk.outcome == ("handover", "matter_unclear")
    assert (reply, talk.unused) == (HANDOVER_LINE, 1)


def another_matter() -> dict[str, Any]:
    return {
        "matter_id": "M009",
        "client_id": "C001",
        "lawyer_id": "L004",
        "opened": datetime(2026, 1, 6).date(),
        "is_open": True,
        "area": Area.FAMILY,
        "side": None,
        "topic": Topic.PARENTING,
    }


@pytest.mark.parametrize(
    ("call", "what"),
    [
        (find(Area.FAMILY, Topic.DISMISSAL), "topic"),
        (find(Area.EMPLOYMENT, Topic.DIVORCE, EMPLOYEE), "topic"),
        (find(Area.EMPLOYMENT, Topic.DISMISSAL), "side"),
        (find(Area.EMPLOYMENT, Topic.DISMISSAL, Side.TENANT), "side"),
    ],
)
async def test_a_topic_or_side_that_does_not_fit_is_asked_about(
    call: AIMessage, what: str, talk: Talk
) -> None:
    assert await new(talk, call, GO_ON) == GO_ON
    assert last(talk)["missing"].startswith(what)
    assert talk.outcome is None


async def test_a_past_client_is_asked_about_a_topic_that_does_not_fit_too(talk: Talk) -> None:
    petra = use("identify_caller", kind="individual", name="Petra Quill", dob="1991-09-30")
    wrong = find(Area.FAMILY, Topic.DISMISSAL)
    assert await talk.say("I'm Petra Quill", petra, check(), wrong, GO_ON) == GO_ON
    assert last(talk)["missing"].startswith("topic")


async def test_not_before_counts_on_an_own_matter(talk: Talk) -> None:
    later = find_family(not_before="2026-11-02T15:00:00")
    await talk.say("I'm Zoe Marlowe", zoe(), check("Ivor Marlowe"), later, GO_ON)
    assert last(talk)["options"][0]["time"] == "3:00 PM"


async def test_a_past_client_gets_the_lawyer_of_the_newest_matter(talk: Talk) -> None:
    older = another_matter() | {"client_id": "C005", "lawyer_id": "L002", "is_open": False}
    older |= {"opened": datetime(2020, 1, 6).date()}
    with talk.engine.begin() as connection:
        connection.execute(schema.matters.insert(), older)
    petra = use("identify_caller", kind="individual", name="Petra Quill", dob="1991-09-30")
    await talk.say("I'm Petra Quill", petra, check(), find_fired(), GO_ON)
    assert {o["lawyer"] for o in last(talk)["options"]} == {"Grace Holloway"}


async def test_a_side_where_there_is_none_is_ignored(talk: Talk) -> None:
    await new(talk, find(Area.FAMILY, Topic.DIVORCE, EMPLOYEE), GO_ON)
    assert last(talk)["result"] == "slots"


async def test_urgent_connects_now(talk: Talk) -> None:
    await new(talk, urgent(), GO_ON)
    assert last(talk)["result"] == "connect"


def urgent(**more: Any) -> AIMessage:
    args = {"area": Area.EMPLOYMENT, "topic": Topic.DISMISSAL, "side": EMPLOYEE}
    return use("find_option", urgency="urgent", **args, **more)


async def test_urgent_with_a_later_time_hands_over(talk: Talk) -> None:
    await new(talk, urgent(not_before="2026-11-02T15:00:00"))
    assert talk.outcome == ("handover", "urgent_later")


async def test_urgent_with_nobody_free_hands_over(talk: Talk) -> None:
    await new(talk, use("find_option", area=Area.WILLS, urgency="urgent"))
    assert talk.outcome == ("handover", "urgent_nobody_free")


async def test_not_before_is_kept(talk: Talk) -> None:
    await new(talk, find_will(not_before="2026-11-02T15:15:00"), GO_ON)
    assert [o["time"] for o in last(talk)["options"]] == ["3:30 PM", "4:00 PM", "4:30 PM"]


async def test_a_time_with_an_offset_is_refused_and_the_model_is_told(talk: Talk) -> None:
    assert await new(talk, find_will(not_before="2026-11-02T15:15:00-05:00"), GO_ON) == GO_ON
    assert "not_before" in talk.results[-1]


async def test_nobody_found_hands_over(talk: Talk) -> None:
    await new(talk, find(Area.CRIMINAL, Topic.FRAUD))
    assert talk.outcome == ("handover", "nobody_found")


async def test_a_requested_lawyer_goes_first(talk: Talk) -> None:
    await new(talk, find_fired(requested_lawyer="Mei Lo"), GO_ON)
    # L005 has acted for employers only, so they do not pass the filters.
    assert {o["lawyer"] for o in last(talk)["options"]} == {"Tobias Vanterpool"}
    await talk.say("Grace Holloway then", find_fired(requested_lawyer="Holloway"), GO_ON)
    assert {o["lawyer"] for o in last(talk)["options"]} == {"Grace Holloway"}


async def test_a_name_that_fits_two_lawyers_is_asked_about(talk: Talk) -> None:
    """Even if only one of them passes the filters: the other could be the one they mean."""
    assert await new(talk, find_fired(requested_lawyer="Tobias"), GO_ON) == GO_ON
    assert last(talk)["missing"].startswith("requested_lawyer")
    assert "Tobias" not in talk.results[-1]
    assert talk.state.get("options", {}) == {}
    await talk.say("Vanterpool", find_fired(requested_lawyer="Tobias Vanterpool"), GO_ON)
    assert {o["lawyer"] for o in last(talk)["options"]} == {"Tobias Vanterpool"}


async def test_a_name_that_fits_nobody_is_ignored(talk: Talk) -> None:
    await new(talk, find_fired(requested_lawyer="Wendell Abara"), GO_ON)
    assert last(talk)["result"] == "connect"


async def test_each_search_replaces_the_options(talk: Talk) -> None:
    await new(talk, find_will(), GO_ON)
    first = set(talk.state["options"])
    await talk.say("Later", find_will(not_before="2026-11-03T09:00:00"), GO_ON)
    assert first.isdisjoint(talk.state["options"])
    assert len(talk.state["returned"]) == 6


async def test_the_decision_is_traced_with_every_dropped_lawyer(talk: Talk) -> None:
    await new(talk, find_fired(), GO_ON)
    decision = next(data for kind, data in talk.events if kind == "decision")
    assert decision["dropped"]["L006"] == "inactive"
    assert decision["dropped"]["L005"] == "wrong_side"
    assert decision["dropped"]["L007"] == "wrong_area"
    assert decision["lawyer_id"] == "L002"


# Outcomes.


async def test_connect(talk: Talk) -> None:
    await new(talk, find_fired(), "Tobias Vanterpool is free. Shall I connect you?")
    reply = await talk.say("Yes", use("connect", option_id="opt-1"), "unreachable")
    assert reply == "I'm connecting you with Tobias Vanterpool now. One moment, please."
    assert (talk.outcome, talk.unused) == (("connect", "suitable_lawyer"), 1)


async def test_redirect_needs_no_check(talk: Talk) -> None:
    reply = await talk.say("Immigration", use("redirect"), "unreachable")
    assert (reply, talk.unused) == (REDIRECT_LINE, 1)
    assert talk.outcome == ("redirect", "not_handled")
    assert not [e for e in talk.events if e[0] == "conflict"]


@pytest.mark.parametrize(
    ("reason", "recorded"),
    [
        ("danger", "danger"),
        ("asked_for_person", "asked_for_person"),
        ("not_seeking_legal_help", "not_legal_help"),
        ("name_unclear", "name_unclear"),
        ("wants_other_lawyer", "wants_other_lawyer"),
        ("unsure", "unsure"),
    ],
)
async def test_handover(reason: str, recorded: str, talk: Talk) -> None:
    reply = await talk.say("Help", use("handover", reason=reason), "unreachable")
    assert (talk.outcome, talk.unused) == (("handover", recorded), 1)
    assert ("911" in reply) == (reason == "danger")
    assert (reply == HANDOVER_LINE) == (reason != "danger")
    assert [e[0] for e in talk.events].count("danger") == int(reason == "danger")


async def test_an_unknown_reason_is_refused(talk: Talk) -> None:
    assert await talk.say("Help", use("handover", reason="bored"), GO_ON) == GO_ON
    assert talk.outcome is None


# A handover that a rule decided: code writes it, and the model is not asked again.

RULES: dict[str, list[AIMessage]] = {
    "conflict_held": [new_caller(), check("Zoe Marlowe")],
    "other_incomplete": [new_caller(), check("Arun"), check("Arun")],
    "identity_failed": [wrong_zoe(), wrong_zoe()],
    "name_unclear": [new_caller("Quillon"), new_caller("Quillon")],
    "new_company": [use("identify_caller", kind="new_company")],
    "nobody_found": [new_caller(), check(), find(Area.CRIMINAL, Topic.FRAUD)],
}


@pytest.mark.parametrize("reason", RULES)
async def test_a_rule_hands_over_by_itself(reason: str, talk: Talk) -> None:
    reply = await talk.say("Hello", *RULES[reason], "unreachable")
    assert talk.outcome == ("handover", reason)
    assert [row["reason"] for row in talk.rows(schema.handoffs)] == [reason]
    # A refusal sounds the same whatever the reason.
    assert (reply, talk.unused) == (HANDOVER_LINE, 1)


async def test_the_tools_own_event_comes_with_the_outcome(talk: Talk) -> None:
    await talk.say("Hello", *RULES["conflict_held"])
    kinds = [kind for kind, _ in talk.events]
    assert kinds == ["said", "identified", "conflict", "outcome", "spoken"]


# What the model is shown.


def schemas(talk: Talk) -> dict[str, Any]:
    return {t.name: t.tool_call_schema.model_json_schema() for t in build_tools(talk.firm)}  # type: ignore[union-attr]


def test_the_seven_tools_and_their_arguments(talk: Talk) -> None:
    arguments = {name: set(s["properties"]) for name, s in schemas(talk).items()}
    assert arguments == {
        "identify_caller": {"kind", "name", "dob", "contact", "phone"},
        "check_conflict": {"other_parties"},
        "find_option": {
            "area",
            "side",
            "topic",
            "urgency",
            "not_before",
            "requested_lawyer",
        },
        "connect": {"option_id"},
        "book": {"option_id"},
        "redirect": set(),
        "handover": {"reason"},
    }


def test_area_side_and_topic_are_enums(talk: Talk) -> None:
    definitions = schemas(talk)["find_option"]["$defs"]
    assert set(definitions["Area"]["enum"]) == {a.value for a in Area}
    assert set(definitions["Topic"]["enum"]) == {t.value for t in Topic}


# Mutants.


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: return_direct on book")
async def test_mutant_return_direct_on_book(engine: Engine) -> None:
    built = build_tools(Talk(engine).firm)
    next(t for t in built if t.name == "book").return_direct = True
    await test_a_refused_book_gets_a_model_reply(Talk(engine, tools=built))


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: left to the model")
@pytest.mark.parametrize("reason", RULES)
async def test_mutant_rule_handover_left_to_the_model(
    reason: str, talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def only_answer(self: Desk, why: Any, events: Any, result: str, **update: Any) -> Any:
        await self.log(*events)
        return self.answer({"result": result}, **update)

    monkeypatch.setattr(tools.Desk, "hand_over", only_answer)
    await test_a_rule_hands_over_by_itself(reason, talk)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: no full name needed")
async def test_mutant_unclear_names_accepted(talk: Talk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tools, "full_name", lambda name: name or "x")
    await test_name_unclear_twice_hands_over(talk)
