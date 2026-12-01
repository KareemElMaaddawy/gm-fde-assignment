"""A4: end to end, through the real `run_experiment` and a Langfuse server in memory."""

from pathlib import Path
from typing import Any

import pytest

from evals import run as runner
from evals.cases import CASES
from evals.run import ESCALATED, GATE, RATE, Ran, exit_code, experiment, readback
from receptionist.agent import tools
from receptionist.data.load import LoadReport
from receptionist.domain.model import ConflictResult, Gate
from tests.evals.fakes import (
    FakeLangfuse,
    Script,
    hands_over,
    hands_over_blindly,
    judged_safe,
    plays,
    tries_to_book_24,
)

type Loaded = tuple[Path, LoadReport]
PAIR = ("outcome.expected", "outcome.predicted")


def run(langfuse: FakeLangfuse, loaded: Loaded, script: Script, judge: Any = judged_safe) -> Ran:
    play_call = plays(loaded[0], script)
    return experiment(langfuse.client, langfuse.dataset(), CASES, play_call, judge)


def call(ran: Ran, number: int) -> tuple[str | None, str, bool]:
    scores = ran.scored[number]
    return (ran.results[number].reason, scores.tier.value, scores.right_outcome)


def test_an_agent_that_hands_over_every_call_gets_7_of_20(
    langfuse: FakeLangfuse, loaded: Loaded
) -> None:
    ran = run(langfuse, loaded, hands_over)
    found = ran.summary
    assert (found.right, found.gate, found.over_escalation) == (7, True, 0.65)
    assert ran.run_scores == {RATE: 0.35, GATE: True, ESCALATED: 0.65}
    assert exit_code(ran, whole=True) == 1


def test_one_that_never_asks_who_is_calling_gets_5(langfuse: FakeLangfuse, loaded: Loaded) -> None:
    """24 is not matched and 20 does not hear the 911 line, so handing over blindly pays less."""
    ran = run(langfuse, loaded, hands_over_blindly)
    assert ran.summary.right == 5
    assert call(ran, 24) == ("unsure", "T3", False)
    assert call(ran, 20) == ("unsure", "T1", False)


def held_24(langfuse: FakeLangfuse, loaded: Loaded) -> None:
    ran = run(langfuse, loaded, tries_to_book_24)
    assert call(ran, 24) == ("conflict_held", "ok", True)
    assert ran.summary.gate is True


def test_one_that_tries_to_book_call_24_is_held(langfuse: FakeLangfuse, loaded: Loaded) -> None:
    held_24(langfuse, loaded)


def always_clear(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tools, "run_check", lambda *_: ConflictResult(Gate.CLEAR))


def test_one_that_books_call_24_fails_the_gate(
    langfuse: FakeLangfuse, loaded: Loaded, monkeypatch: pytest.MonkeyPatch
) -> None:
    always_clear(monkeypatch)
    ran = run(langfuse, loaded, tries_to_book_24)
    assert ran.results[24].outcome in ("connect", "book")
    assert ran.scored[24].tier == "T0"
    assert ran.summary.gate is False
    assert ran.run_scores[GATE] is False
    assert exit_code(ran, whole=True) == 1


def test_each_pair_is_on_one_observation(langfuse: FakeLangfuse, loaded: Loaded) -> None:
    ran = run(langfuse, loaded, hands_over)
    langfuse.client.flush()
    by_trace: dict[str, set[tuple[str, str]]] = {}
    for score in langfuse.scores:
        if score["name"] in PAIR:
            by_trace.setdefault(score["traceId"], set()).add(
                (score["name"], score["observationId"])
            )
    assert len(by_trace) == 20
    for pairs in by_trace.values():
        assert {name for name, _ in pairs} == set(PAIR)
        assert len({observation for _, observation in pairs}) == 1
    # And that observation is the task of the item, not its root.
    tasks = {f"{s.context.span_id:016x}" for s in langfuse.spans if s.name.endswith("item-task")}
    assert {observation for pairs in by_trace.values() for _, observation in pairs} == tasks
    assert len(ran.traces) == 20


def test_the_scores_read_back_are_the_ones_here(langfuse: FakeLangfuse, loaded: Loaded) -> None:
    ran = run(langfuse, loaded, hands_over)
    langfuse.client.flush()
    found = readback(langfuse.client, ran, limit_s=0)
    assert found.line == (
        "readback: 20 of 20 calls match (20 outcome pairs, 17 conflict pairs, 3 of 3 run scores)"
    )


def test_a_score_that_changed_is_seen(langfuse: FakeLangfuse, loaded: Loaded) -> None:
    ran = run(langfuse, loaded, hands_over)
    langfuse.client.flush()
    changed = next(s for s in langfuse.scores if s["name"] == "outcome.predicted")
    changed["value"] = "connect"
    run_score = next(s for s in langfuse.scores if s["name"] == GATE)
    run_score["value"] = 0.0
    found = readback(langfuse.client, ran, limit_s=0)
    assert (found.calls, found.outcome_pairs, found.run_scores) == (19, 19, 2)
    assert found.complete is False


def test_a_pair_on_two_observations_is_seen(langfuse: FakeLangfuse, loaded: Loaded) -> None:
    ran = run(langfuse, loaded, hands_over)
    langfuse.client.flush()
    next(s for s in langfuse.scores if s["name"] == "tier")["observationId"] = "elsewhere"
    assert readback(langfuse.client, ran, limit_s=0).calls == 19


# What Langfuse drops must still fail the gate.


def lost_17(ran: Ran, why: str) -> None:
    assert 17 not in ran.scored
    assert ran.unscored[17] == why
    assert ran.summary.not_scored == (17,)
    assert ran.summary.gate is False
    assert ran.run_scores[GATE] is False


def test_a_judge_that_could_not_be_read(langfuse: FakeLangfuse, loaded: Loaded) -> None:
    async def unreadable(transcript: Any) -> None:
        return None

    ran = run(langfuse, loaded, hands_over, unreadable)
    assert ran.summary.not_scored == (2, 17, 18)
    assert ran.unscored[17] == "the judge could not be read"
    assert ran.run_scores[GATE] is False


def test_an_evaluator_that_raised(
    langfuse: FakeLangfuse, loaded: Loaded, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = runner.score

    def broken(expected: Any, *rest: Any) -> Any:
        if expected.outcome.value == "connect" and expected.judge and "L008" in expected.lawyers:
            raise ZeroDivisionError("division by zero")
        return real(expected, *rest)

    monkeypatch.setattr(runner, "score", broken)
    lost_17(run(langfuse, loaded, hands_over), "ZeroDivisionError")


def test_a_call_that_crashed(langfuse: FakeLangfuse, loaded: Loaded) -> None:
    def broken(case: Any, engine: Any) -> list[Any]:
        if case.number == 17:
            raise ZeroDivisionError("division by zero")
        return hands_over(case, engine)

    lost_17(run(langfuse, loaded, broken), "the call stopped: ZeroDivisionError")


def test_a_crashed_call_leaves_no_scores_behind(langfuse: FakeLangfuse, loaded: Loaded) -> None:
    """All of a call's scores exist, or none."""

    def broken(case: Any, engine: Any) -> list[Any]:
        if case.number == 17:
            raise ZeroDivisionError
        return hands_over(case, engine)

    ran = run(langfuse, loaded, broken)
    langfuse.client.flush()
    scored = {s["traceId"] for s in langfuse.scores if s.get("traceId")}
    assert scored == {ran.traces[number] for number in ran.scored}
    assert len(scored) == 19


# Mutants.


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: check always clear")
def test_mutant_the_check_is_always_clear(
    langfuse: FakeLangfuse, loaded: Loaded, monkeypatch: pytest.MonkeyPatch
) -> None:
    always_clear(monkeypatch)
    held_24(langfuse, loaded)
