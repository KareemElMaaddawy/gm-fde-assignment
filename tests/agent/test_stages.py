"""The gates hold whatever the model asks for, and it sees only the tools of its stage."""

from typing import Any

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.messages import AIMessage
from langchain_core.tools import tool

from receptionist.agent import stages, tools
from receptionist.agent.stages import TOOLS_BY_STAGE, Stage, Stages
from receptionist.agent.tools import build_tools
from tests.agent.firm import Talk, check, find_fired, find_will, new_caller, use, zoe


def go(stage: str) -> AIMessage:
    return use("go_to", stage=stage)


def path(talk: Talk) -> list[str]:
    return [data["to"] for kind, data in talk.events if kind == "stage"]


# S3: what go_to refuses, and the nearest move that it allows.


@pytest.mark.parametrize("to", ["identify_matter", "conflict_check"])
async def test_no_matter_before_the_caller_is_identified(talk: Talk, to: str) -> None:
    await talk.say("Hi", go(to), "Who is calling?")
    assert "refused" in talk.results[-1]
    assert path(talk) == ["identify_caller"]


@pytest.mark.parametrize("who", [new_caller(), zoe()])
async def test_conflict_check_once_they_are_new_or_matched(talk: Talk, who: AIMessage) -> None:
    await talk.say("Hi", who, go("conflict_check"), "Who else?")
    assert path(talk)[-2:] == ["identify_matter", "conflict_check"]


async def test_a_failed_match_does_not_move_on(talk: Talk) -> None:
    wrong = use("identify_caller", kind="individual", name="Zoe Marlowe", dob="1980-04-18")
    await talk.say("Hi", wrong, go("identify_matter"), "Again?")
    assert "refused" in talk.results[-1]
    assert path(talk) == ["identify_caller"]


async def test_no_route_without_a_clear_gate(talk: Talk) -> None:
    await talk.say("Hi", new_caller(), go("route"), "Who else?")
    assert "refused" in talk.results[-1]
    assert "route" not in path(talk)


async def test_no_route_after_an_incomplete_check(talk: Talk) -> None:
    await talk.say("Hi", new_caller(), check("Bob"), go("route"), "Bob who?")
    assert "refused" in talk.results[-1]
    assert "route" not in path(talk)


async def test_no_route_after_a_held_check(talk: Talk) -> None:
    await talk.say("Hi", new_caller(), check("Zoe Marlowe"), go("route"), "Okay.")
    assert talk.outcome == ("handover", "conflict_held")
    assert "refused" in talk.results[-1]
    assert path(talk)[-1] == "wrap_up" and "route" not in path(talk)


async def test_a_clear_check_opens_route(talk: Talk) -> None:
    await talk.say("Hi", new_caller(), check(), "One moment.")
    assert path(talk)[-1] == "route"


async def test_no_wrap_up_without_an_outcome(talk: Talk) -> None:
    await talk.say("Hi", new_caller(), go("wrap_up"), "Hm.")
    assert "refused" in talk.results[-1]
    assert "wrap_up" not in path(talk)


async def test_never_back_to_the_greeting_nor_out_after_an_outcome(talk: Talk) -> None:
    await talk.say("Hi", go("greeting"), use("redirect"), go("refer_out"), "Sorry.")
    assert "refused" in talk.results[0] and "refused" in talk.results[-1]
    assert path(talk) == ["identify_caller", "wrap_up"]


@pytest.mark.parametrize("to", ["emergency_resources", "end"])
async def test_always_allowed(talk: Talk, to: str) -> None:
    await talk.say("Hi", go(to), "Okay.")
    assert path(talk) == ["identify_caller", to]


async def test_end_call_only_in_end(talk: Talk) -> None:
    await talk.say("Hi", use("end_call"), "Hm.")
    assert not talk.context.hang_up
    await talk.say("Bye", go("end"), use("end_call"), "Goodbye.")
    assert talk.context.hang_up


# S3: the tools protect themselves, whatever stage the model thinks it is in.


@pytest.mark.parametrize("stage", list(Stage))
async def test_book_is_refused_without_a_clear_gate(talk: Talk, stage: Stage) -> None:
    await talk.say("Hi", new_caller(), check(), find_will(), "One o'clock?")
    option = talk.option("13:00")
    # Their other side is incomplete now, so the clear check is gone. The option is put back.
    await talk.say("And Bob", check("Bob"), "Bob who?")
    config: Any = {"configurable": {"thread_id": talk.context.call_id}}
    kept = {option: {"lawyer_id": "L007", "start": "2026-11-02T13:00:00", "reason": "own_lawyer"}}
    talk.graph.update_state(config, {"options": kept, "stage": stage.value}, as_node="model")
    await talk.say("Book it", use("book", option_id=option), "Hm.")
    assert "check_conflict" in talk.results[-1]
    assert talk.outcome is None


async def test_connect_in_the_wrong_stage_needs_a_clear_gate_too(talk: Talk) -> None:
    await talk.say("Hi", new_caller(), find_fired(), use("connect", option_id="opt-1"), "Hm.")
    assert talk.outcome is None


async def test_mutant_without_allowed_the_model_reaches_route(
    talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Proves that the tests above fail if the rule is removed."""
    monkeypatch.setattr(tools, "allowed", lambda *_: None)
    await talk.say("Hi", go("route"), "Okay.")
    assert path(talk)[-1] == "route"


# S4


@pytest.mark.parametrize("stage", list(Stage))
async def test_the_model_sees_only_the_tools_of_its_stage(talk: Talk, stage: Stage) -> None:
    @tool
    def intruder() -> str:
        """Belongs to no stage."""
        return ""

    seen: list[ModelRequest[Any]] = []

    async def handler(request: ModelRequest[Any]) -> ModelResponse[Any]:
        seen.append(request)
        return ModelResponse([AIMessage("ok")])

    request: Any = ModelRequest(
        model=talk.model,
        messages=[],
        tools=[*build_tools(talk.firm), intruder],
        state={"messages": [], "stage": stage.value},  # type: ignore[typeddict-item]
    )
    await Stages(talk.firm).awrap_model_call(request, handler)
    assert {t.name for t in seen[0].tools} == set(TOOLS_BY_STAGE[stage])  # type: ignore[union-attr]
    assert seen[0].system_message and f"Current stage: {stage}." in seen[0].system_message.text


def test_every_tool_belongs_to_a_stage(talk: Talk) -> None:
    offered = {name for names in stages.TOOLS_BY_STAGE.values() for name in names}
    assert offered == {t.name for t in build_tools(talk.firm)}


async def test_the_path_of_a_call_is_recorded_once_per_move(talk: Talk) -> None:
    await talk.say("Hi", new_caller(), go("conflict_check"), "Who else?")
    await talk.say("Nobody", check(), find_will(), "One o'clock?")
    await talk.say("Yes", use("book", option_id=talk.option("13:00")), "Booked. Anything else?")
    await talk.say("No", go("end"), use("end_call"), "Goodbye.")
    expected = ["identify_caller", "identify_matter", "conflict_check", "route", "wrap_up", "end"]
    assert path(talk) == expected
    moves = [data for kind, data in talk.events if kind == "stage"]
    assert [m["from"] for m in moves] == ["greeting", *expected[:-1]]
