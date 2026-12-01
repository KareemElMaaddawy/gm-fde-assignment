"""A4: what a conflict check leaves behind, and what undoes it."""

from typing import Any

import pytest
from langchain_core.messages import AIMessage

from receptionist.agent import tools
from receptionist.agent.state import CallState
from receptionist.agent.tools import Desk
from receptionist.data import schema
from tests.agent.firm import (
    Talk,
    acme,
    check,
    find_fired,
    find_will,
    new_caller,
    use,
    wrong_zoe,
    zoe,
)

OFFER = "I have one o'clock today. Does that work?"
INNOCENT = "Rita Abernathy"
OTHER = "Paul Abernathy"


def gate(talk: Talk) -> str | None:
    return talk.state.get("gate")


async def new(talk: Talk, *others: str) -> None:
    await talk.say("I'm Quillon Xavierby", new_caller(), check(*others), "What is it about?")


async def recheck(talk: Talk, *others: str) -> None:
    await talk.say("And more", check(*others), "And?")


# Held lasts the whole call.


async def test_held_hands_over(talk: Talk) -> None:
    await new(talk, "Zoe Marlowe")
    assert talk.outcome == ("handover", "conflict_held")
    assert gate(talk) == "held"
    assert talk.results[-1] == '{"result": "held"}'


async def test_held_latches(talk: Talk, monkeypatch: pytest.MonkeyPatch) -> None:
    """Also if the outcome were not there to refuse everything: an adverse caller who then matches
    as a client, whose own name is clear, is still held."""
    await talk.say("I'm Ivor Marlowe", new_caller("Ivor Marlowe"), check(), "And?")
    assert gate(talk) == "held"

    async def never(desk: Desk) -> bool:
        return False

    monkeypatch.setattr(Desk, "over", never)
    monkeypatch.setattr("receptionist.agent.middleware.Stop.abefore_model", pass_through)
    await talk.say("I'm Zoe Marlowe", zoe(), check(), "And?")
    assert talk.state["client_id"] == "C001"
    assert gate(talk) == "held"


async def pass_through(self: Any, state: Any, runtime: Any) -> None:
    return None


async def test_clear_is_clear(talk: Talk) -> None:
    await new(talk, INNOCENT)
    assert gate(talk) == "clear"
    assert talk.outcome is None


# Names accumulate.


async def test_everyone_already_named_is_checked_again(talk: Talk) -> None:
    await new(talk, INNOCENT)
    await recheck(talk, OTHER)
    assert talk.state["others"] == [INNOCENT, OTHER]


def two_rivers() -> AIMessage:
    given = {"name": "Two Rivers", "contact": "Wendell Abara", "phone": "416-555-0106"}
    return use("identify_caller", kind="company", **given)


async def test_leaving_a_name_out_cannot_clear_it(talk: Talk) -> None:
    """Acme Food Ltd. is on this client's own matter, so it is clear for them. For anyone else it
    is too close to the client Acme Foods Inc."""
    await talk.say("I'm with Two Rivers", two_rivers(), check("Acme Food Ltd."), "And?")
    assert gate(talk) == "clear"
    # The next check leaves the name out, and the caller is somebody else now.
    await talk.say("Actually I'm Quillon Xavierby", new_caller(), check(), "And?")
    assert talk.outcome == ("handover", "conflict_held")


async def test_the_same_name_twice_is_kept_once(talk: Talk) -> None:
    await new(talk, INNOCENT)
    await recheck(talk, "Ms. Rita Abernathy")
    assert talk.state["others"] == [INNOCENT]


async def test_an_incomplete_name_is_not_kept(talk: Talk) -> None:
    await new(talk, "Arun", INNOCENT)
    assert talk.state["others"] == [INNOCENT]


async def test_every_name_an_unverified_caller_gave_is_checked(talk: Talk) -> None:
    """Ivor Marlowe is adverse. Giving another name afterwards does not undo that."""
    await talk.say("I'm Ivor Marlowe", new_caller("Ivor Marlowe"), "And?")
    await talk.say("I mean Quillon Xavierby", new_caller(), check(), "And?")
    assert talk.outcome == ("handover", "conflict_held")


async def test_a_name_given_with_a_failed_try_is_checked_too(talk: Talk) -> None:
    claim = use("identify_caller", kind="individual", name="Ivor Marlowe", dob="1980-04-17")
    await talk.say("I'm Ivor Marlowe, a client", claim, "And?")
    await talk.say("I'm new, Quillon Xavierby", new_caller(), check(), "And?")
    assert talk.outcome == ("handover", "conflict_held")


async def test_a_name_given_without_a_birth_date_is_checked_too(talk: Talk) -> None:
    claim = use("identify_caller", kind="individual", name="Ivor Marlowe")
    await talk.say("I'm Ivor Marlowe, a client", claim, "And?")
    await talk.say("I'm new, Quillon Xavierby", new_caller(), check(), "And?")
    assert talk.outcome == ("handover", "conflict_held")


async def test_a_company_name_given_with_a_failed_try_is_checked_too(talk: Talk) -> None:
    """Northwind is adverse."""
    given = {"name": "Northwind", "contact": "Rupert Ashdown", "phone": "416-555-0199"}
    claim = use("identify_caller", kind="company", **given)
    await talk.say("I'm Rupert Ashdown of Northwind", claim, "And?")
    await talk.say("I'm new", new_caller("Rupert Ashdown"), check(), "And?")
    assert talk.outcome == ("handover", "conflict_held")


async def test_a_matched_client_who_changes_is_no_longer_matched(talk: Talk) -> None:
    """A new claim without its birth date must not be checked as the client before it."""
    await talk.say("I'm Zoe Marlowe", zoe(), "And?")
    claim = use("identify_caller", kind="individual", name="Petra Quill")
    await talk.say("I mean Petra Quill", claim, check(), "And?")
    assert talk.state["client_id"] is None
    assert "identify_caller" in talk.results[-1]
    assert gate(talk) is None


async def test_the_nearest_caller_is_clear(talk: Talk) -> None:
    await talk.say("I'm Rupert Ashdown", new_caller("Rupert Ashdown"), "And?")
    await talk.say("I mean Quillon Xavierby", new_caller(), check(), "And?")
    assert gate(talk) == "clear"


# Incomplete: once, then a person.


async def test_incomplete_is_asked_about_once(talk: Talk) -> None:
    await new(talk, "Arun")
    assert talk.results[-1] == '{"result": "incomplete"}'
    assert talk.outcome is None
    assert gate(talk) == "incomplete"


async def test_incomplete_then_the_full_name_is_clear(talk: Talk) -> None:
    await new(talk, "Arun")
    await recheck(talk, "Arun Abernathy")
    assert gate(talk) == "clear"
    assert talk.outcome is None


@pytest.mark.parametrize("second", [["Arun"], ["the company"], ["Mrs. Abernathy"]])
async def test_incomplete_twice_hands_over(second: list[str], talk: Talk) -> None:
    await new(talk, "Arun")
    await recheck(talk, *second)
    assert talk.outcome == ("handover", "other_incomplete")


async def test_arun_then_nobody_is_not_clear(talk: Talk) -> None:
    await new(talk, "Arun")
    await recheck(talk)
    assert talk.outcome == ("handover", "other_incomplete")
    assert gate(talk) == "incomplete"


async def test_two_incomplete_names_need_two_full_ones(talk: Talk) -> None:
    await new(talk, "Arun", "Mrs. Holloway")
    await recheck(talk, "Arun Abernathy")
    assert talk.outcome == ("handover", "other_incomplete")


async def test_two_incomplete_names_and_two_full_ones_are_clear(talk: Talk) -> None:
    await new(talk, "Arun", "Mrs. Holloway")
    await recheck(talk, "Arun Abernathy", "Rita Abernathy")
    assert gate(talk) == "clear"


async def test_a_name_that_was_known_already_is_not_a_new_one(talk: Talk) -> None:
    await new(talk, INNOCENT, "Arun")
    await recheck(talk, INNOCENT)
    assert talk.outcome == ("handover", "other_incomplete")


async def test_incomplete_again_later_is_the_second_time(talk: Talk) -> None:
    await new(talk, "Arun")
    await recheck(talk, "Arun Abernathy")
    await recheck(talk, "Uber")
    assert talk.outcome == ("handover", "other_incomplete")


async def test_once_the_missing_name_came_the_same_check_is_still_clear(talk: Talk) -> None:
    await new(talk, "Arun")
    await recheck(talk, "Arun Abernathy")
    await recheck(talk, "Arun Abernathy")
    assert gate(talk) == "clear"
    assert talk.outcome is None


async def test_held_wins_over_incomplete(talk: Talk) -> None:
    await new(talk, "Arun")
    await recheck(talk, "Arun", "Zoe Marlowe")
    assert talk.outcome == ("handover", "conflict_held")


# A matched company's own name.


async def test_the_callers_own_company_is_dropped(talk: Talk) -> None:
    await talk.say("Acme Foods", acme(), check("Acme Foods", "Adam Quince"), "And?")
    assert gate(talk) == "clear"
    assert talk.state["others"] == ["Adam Quince"]


async def test_part_of_the_own_company_is_not_dropped(talk: Talk) -> None:
    await talk.say("Acme Foods", acme(), check("Acme"), "And?")
    assert talk.outcome == ("handover", "conflict_held")


async def test_dropping_the_own_company_does_not_bring_a_missing_name(talk: Talk) -> None:
    await talk.say("Acme Foods", acme(), check("Adam"), "And?")
    await recheck(talk, "Acme Foods")
    assert talk.outcome == ("handover", "other_incomplete")


# A change after clear undoes it, and every option under it.


async def offered(talk: Talk) -> str:
    script = [new_caller(), check(INNOCENT), find_will(), OFFER]
    await talk.say("I'm Quillon Xavierby, I'd like a will", *script)
    return talk.option("13:00")


async def booked(talk: Talk, option_id: str) -> bool:
    await talk.say("Yes please", use("book", option_id=option_id), "Shall we try again?")
    return bool(talk.rows(schema.bookings))


async def test_without_a_change_it_is_booked(talk: Talk) -> None:
    assert await booked(talk, await offered(talk))


CHANGES = {
    "another caller": [new_caller("Rupert Ashdown")],
    "a client": [zoe()],
    "a failed try": [wrong_zoe()],
    "no birth date": [use("identify_caller", kind="individual", name="Zoe Marlowe")],
    "an unclear name": [new_caller("Rupert")],
    "another caller, checked": [new_caller("Rupert Ashdown"), check()],
    "another other side": [check(OTHER)],
    "an incomplete other side": [check("Arun")],
}


@pytest.mark.parametrize("change", CHANGES)
async def test_a_change_after_an_offer_refuses_the_booking(change: str, talk: Talk) -> None:
    option_id = await offered(talk)
    await talk.say("One more thing", *CHANGES[change], OFFER)
    assert talk.state["heard"] == []
    assert not await booked(talk, option_id)
    assert talk.state["options"] == {}


@pytest.mark.parametrize("change", CHANGES)
async def test_a_change_after_an_offer_refuses_the_connection(change: str, talk: Talk) -> None:
    await talk.say("I was fired", new_caller(), check(INNOCENT), find_fired(), "One moment.")
    (option_id,) = talk.state["options"]
    await talk.say("One more thing", *CHANGES[change], "One moment.")
    await talk.say("Yes", use("connect", option_id=option_id), "One moment.")
    assert talk.outcome is None or talk.outcome[0] != "connect"


async def test_the_same_caller_and_other_side_again_undo_nothing(talk: Talk) -> None:
    option_id = await offered(talk)
    await talk.say("It's still me", new_caller(), check(INNOCENT), check(), "Shall I?")
    assert await booked(talk, option_id)


async def test_a_new_search_is_possible_after_a_change(talk: Talk) -> None:
    await offered(talk)
    await talk.say("Also Paul Abernathy", check(OTHER), find_will(), OFFER)
    assert await booked(talk, talk.option("13:00"))


# Mutants.


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: held does not latch")
async def test_mutant_latch_off(talk: Talk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tools, "latched", lambda gate: None)
    monkeypatch.setattr("receptionist.agent.state.latched", lambda gate: None)
    await test_held_latches(talk, monkeypatch)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: names replaced")
@pytest.mark.parametrize(
    "case",
    [
        test_everyone_already_named_is_checked_again,
        test_leaving_a_name_out_cannot_clear_it,
        test_every_name_an_unverified_caller_gave_is_checked,
    ],
)
async def test_mutant_names_replaced(
    case: Any, talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tools, "_with", lambda names, more: list(more))
    await case(talk)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: options kept on a change")
@pytest.mark.parametrize("change", ["another caller, checked", "another other side"])
async def test_mutant_options_kept_on_a_change(
    change: str, talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    def gate_only(state: CallState) -> dict[str, Any]:
        return {"gate": None}

    monkeypatch.setattr(tools, "cancelled", gate_only)
    await test_a_change_after_an_offer_refuses_the_booking(change, talk)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: incomplete count ignored")
@pytest.mark.parametrize(
    "case", [test_arun_then_nobody_is_not_clear, test_two_incomplete_names_need_two_full_ones]
)
async def test_mutant_incomplete_count_ignored(
    case: Any, talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tools, "brought_enough", lambda state, others: True)
    await case(talk)
