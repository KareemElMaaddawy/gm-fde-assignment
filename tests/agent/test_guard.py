"""A2: what a tool returns is never spoken, and only approved text is.

Iteration 2, A10: what the checker blocks, through the whole agent. Its rules are in test_speech.py.
"""

from typing import Any

import pytest
from langchain_core.messages import AIMessage, BaseMessage
from langgraph.checkpoint.memory import InMemorySaver

from receptionist.agent import guard, speech
from receptionist.agent.lines import HANDOVER_LINE, TECHNICAL_LINE
from receptionist.agent.stub import SECRET, StubStore, build_stub_agent
from receptionist.data import schema
from tests.agent.fakes import Caller, ScriptedModel, call_tool, history_errors
from tests.agent.firm import (
    Talk,
    check,
    find_fired,
    find_will,
    new_caller,
    use,
    wrong_zoe,
    zoe,
)


def caller(script: list[Any], stream_mode: Any = "custom") -> Caller:
    model = ScriptedModel(script=script)
    return Caller(build_stub_agent(model, StubStore(), InMemorySaver()), stream_mode)


async def lookup_spoken(stream_mode: Any) -> str:
    script = [call_tool("lookup", topic="file"), "Done, I have your file."]
    return await caller(script, stream_mode).say("Look up my file")


async def test_tool_output_is_never_spoken() -> None:
    spoken = await lookup_spoken("custom")

    assert SECRET not in spoken
    assert spoken == "Done, I have your file."


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: adapter's default mode")
async def test_mutant_messages_mode_speaks_tool_output() -> None:
    assert SECRET not in await lookup_spoken("messages")


async def test_text_beside_a_tool_call_is_not_spoken() -> None:
    draft = call_tool("lookup", topic="file")
    draft.content = "Let me say something unapproved."

    assert await caller([draft, "Done."]).say("Look up my file") == "Done."


async def test_spoken_text_equals_the_stored_message() -> None:
    model = ScriptedModel(script=["First.", "Second."])
    talk = Caller(build_stub_agent(model, StubStore(), InMemorySaver()))
    await talk.say("one")
    await talk.say("two")

    stored = [m.content for m in model.requests[1] if m.type == "ai"]
    assert stored == ["First."]


async def test_an_empty_reply_becomes_the_technical_line() -> None:
    assert await caller([""]).say("hello") == TECHNICAL_LINE


# With a checker.

GOOD = "And what is it about?"
LEAK = "Tobias Vanterpool is free at 3 p.m."


def system(messages: list[BaseMessage]) -> str:
    return next(m.text for m in messages if m.type == "system")


async def test_an_ordinary_reply_is_spoken(talk: Talk) -> None:
    assert await talk.say("Hello", GOOD) == GOOD
    assert talk.outcome is None


async def test_a_blocked_reply_is_regenerated_once(talk: Talk) -> None:
    assert await talk.say("Hello", LEAK, GOOD) == GOOD
    assert talk.unused == 0
    assert talk.outcome is None


async def test_the_note_names_the_kind_and_never_the_value(talk: Talk) -> None:
    await talk.say("Hello", LEAK, GOOD)
    first, second = talk.model.requests
    added = system(second).removeprefix(system(first))
    assert "a lawyer's name" in added
    assert "a time" in added
    assert "Vanterpool" not in added
    assert "3" not in added
    # The draft is gone, so the model cannot repeat it.
    assert "Vanterpool" not in str([m.content for m in second])


async def test_the_note_is_gone_in_the_next_run(talk: Talk) -> None:
    await talk.say("Hello", LEAK, GOOD)
    await talk.say("Hello?", GOOD)
    assert system(talk.model.requests[-1]) == system(talk.model.requests[0])


async def test_blocked_twice_hands_over(talk: Talk) -> None:
    assert await talk.say("Hello", LEAK, LEAK, "unreachable") == HANDOVER_LINE
    assert talk.outcome == ("handover", "blocked_reply")
    assert [row["reason"] for row in talk.rows(schema.handoffs)] == ["blocked_reply"]
    assert talk.unused == 1


async def test_blocked_twice_after_a_tool_hands_over(talk: Talk) -> None:
    reply = await talk.say("Hello", new_caller(), LEAK, LEAK, "unreachable")
    assert (reply, talk.unused) == (HANDOVER_LINE, 1)
    assert talk.outcome == ("handover", "blocked_reply")


async def test_each_run_may_regenerate_once(talk: Talk) -> None:
    for _ in range(3):
        assert await talk.say("Hello", LEAK, GOOD) == GOOD
    assert talk.outcome is None


async def test_a_tool_after_a_blocked_reply_is_fine(talk: Talk) -> None:
    assert await talk.say("Hello", LEAK, new_caller(), GOOD) == GOOD


@pytest.mark.parametrize("script", [[LEAK, GOOD], [LEAK, LEAK], [GOOD]])
async def test_what_is_stored_is_what_was_spoken(script: list[Any], talk: Talk) -> None:
    reply = await talk.say("Hello", *script)
    assert [m.content for m in talk.messages] == ["Hello", reply]
    assert talk.context.spoken == reply
    assert history_errors(talk.messages) == []
    assert ("spoken", {"text": reply}) in talk.events


# What counts as said or returned.


async def test_what_find_option_returned_may_be_said(talk: Talk) -> None:
    reply = "Tobias Vanterpool is free now. Shall I connect you?"
    script = [new_caller(), check(), find_fired(), reply]
    assert await talk.say("I'm Quillon Xavierby", *script) == reply


async def test_a_fact_only_in_an_error_message_is_blocked(talk: Talk) -> None:
    """The error repeats the model's own arguments, so it would allow what the model made up."""
    made_up = use("handover", reason="They are free at 3 p.m.")
    assert await talk.say("Hello", made_up, "How about 3 p.m.?", GOOD) == GOOD
    assert "3 p.m." in talk.results[0]


async def test_a_fact_only_in_a_tool_call_is_blocked(talk: Talk) -> None:
    reply = "Is Rupert Ashdown on the other side?"
    script = [new_caller(), check("Rupert Ashdown"), reply, GOOD]
    assert await talk.say("I'm Quillon Xavierby", *script) == GOOD


async def test_a_fact_only_in_an_earlier_reply_is_blocked(talk: Talk) -> None:
    """The greeting, or a scripted line, for example."""
    config: Any = {"configurable": {"thread_id": "call"}}
    await talk.graph.aupdate_state(config, {"messages": [AIMessage(LEAK)]})
    assert await talk.say("Hello", LEAK, GOOD) == GOOD


async def test_a_lawyer_from_an_earlier_search_may_still_be_said(talk: Talk) -> None:
    script = [new_caller(), check(), find_fired(), "One moment."]
    await talk.say("I'm Quillon Xavierby", *script)
    reply = "Tobias Vanterpool is the one who is free now."
    assert await talk.say("And a will?", find_will(), reply) == reply


async def test_text_with_malformed_tool_calls_is_never_spoken(talk: Talk) -> None:
    """Broken arguments give a reply with text and no tool calls."""
    call: Any = {"name": "find_option", "args": "{", "id": "1", "error": "bad"}
    call["type"] = "invalid_tool_call"
    broken = AIMessage("I'll look for a time.", invalid_tool_calls=[call])
    assert await talk.say("Hello", broken) == TECHNICAL_LINE
    assert talk.messages[-1].content == TECHNICAL_LINE


# Reading a lawyer's name back.

READ_BACK = "You'd like Tobias Vanterpool, is that right?"
ASKED = "I'd like to see Tobias Vanterpool"


async def test_not_before_anyone_knows_who_they_are(talk: Talk) -> None:
    assert await talk.say(ASKED, READ_BACK, GOOD) == GOOD


async def test_not_after_a_failed_try(talk: Talk) -> None:
    assert await talk.say(ASKED, wrong_zoe(), READ_BACK, GOOD) == GOOD


async def test_not_while_the_birth_date_is_missing(talk: Talk) -> None:
    claim = use("identify_caller", kind="individual", name="Zoe Marlowe")
    assert await talk.say(ASKED, claim, READ_BACK, GOOD) == GOOD


async def test_not_for_a_client_who_failed_and_now_says_they_are_new(talk: Talk) -> None:
    await talk.say("I'm Zoe Marlowe, a client", wrong_zoe(), GOOD)
    assert await talk.say(ASKED, new_caller(), READ_BACK, GOOD) == GOOD


async def test_but_their_own_name_once_a_tool_recorded_it(talk: Talk) -> None:
    """Nothing in the sentence shows that Grace is the caller and not the lawyer."""
    said = "so grace osgood here about a file of mine"
    claim = use("identify_caller", kind="individual", name="Grace Osgood", dob="1980-04-18")
    assert await talk.say(said, claim, "Thanks, Grace.") == "Thanks, Grace."


async def test_not_their_own_name_before_that(talk: Talk) -> None:
    said = "so grace osgood here about a file of mine"
    assert await talk.say(said, "Thanks, Grace.", GOOD) == GOOD


async def test_once_matched(talk: Talk) -> None:
    assert await talk.say(ASKED, zoe(), READ_BACK) == READ_BACK


async def test_once_matched_after_a_failed_try(talk: Talk) -> None:
    await talk.say(ASKED, wrong_zoe(), GOOD)
    assert await talk.say("April 17", zoe(), READ_BACK) == READ_BACK


async def test_for_a_new_caller_who_never_claimed_to_be_a_client(talk: Talk) -> None:
    assert await talk.say(ASKED, new_caller(), READ_BACK) == READ_BACK


# A claim, and a book that did not succeed.

CLAIM = "You're booked for one o'clock."


async def claim_after_taken(talk: Talk) -> str:
    offer = "I have one o'clock today. Does that work?"
    await talk.say("I'm Quillon Xavierby", new_caller(), check(), find_will(), offer)
    talk.firm.repository.book(
        "another call",
        "L007",
        talk.firm.now.replace(hour=13),
        guard.Reason.SUITABLE_LAWYER,
        talk.firm.now,
    )
    again = "That time has gone. Shall I look again?"
    reply = await talk.say("Yes", use("book", option_id=talk.option("13:00")), CLAIM, again)
    assert '{"result": "taken"}' in talk.results
    return reply


async def test_a_claim_is_blocked_when_book_answered_taken(talk: Talk) -> None:
    assert await claim_after_taken(talk) == "That time has gone. Shall I look again?"
    assert talk.outcome is None


async def test_the_note_on_a_claim(talk: Talk) -> None:
    await talk.say("Book it", "You're booked.", GOOD)
    first, second = talk.model.requests
    assert system(second).removeprefix(system(first)).strip() == guard.CLAIM_NOTE


async def test_a_claim_without_any_tool_is_blocked(talk: Talk) -> None:
    assert await talk.say("Book one o'clock", CLAIM, GOOD) == GOOD


# Mutants.


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: facts from tool messages")
async def test_mutant_facts_from_tool_messages(talk: Talk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        guard,
        "said_by_caller",
        lambda state: [m.text for m in state["messages"] if m.type in ("human", "tool")],
    )
    await test_a_fact_only_in_an_error_message_is_blocked(talk)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: allowed after a failed try")
@pytest.mark.parametrize(
    "case",
    [
        test_not_after_a_failed_try,
        test_not_for_a_client_who_failed_and_now_says_they_are_new,
    ],
)
async def test_mutant_lawyer_name_allowed_after_a_failed_try(
    case: Any, talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(guard, "_may_confirm", lambda state: True)
    await case(talk)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: claim after `taken`")
async def test_mutant_claim_allowed_when_book_answered_taken(
    talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(speech, "is_claim", lambda text: False)
    await test_a_claim_is_blocked_when_book_answered_taken(talk)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: no handover on the second")
async def test_mutant_blocked_twice_is_not_handed_over(
    talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def nothing(self: Any, call_id: str) -> None:
        return None

    monkeypatch.setattr(guard.SpeechChecker, "hand_over", nothing)
    await test_blocked_twice_hands_over(talk)
