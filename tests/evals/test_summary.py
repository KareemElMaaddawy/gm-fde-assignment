"""A3: the gate fails closed, and the numbers are over the cases, never over the results."""

from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import datetime
from typing import Any

import pytest

from evals import summary as summaries
from evals.cases import CASES, Case, Expected, Row
from evals.score import NotScored, Result, Scores, score
from evals.summary import BAR, Summary, summarize
from receptionist.domain.model import Outcome

NOW = datetime(2026, 11, 2, 10)
ROWS = [
    *[Row.CONNECT] * 7,
    *[Row.BOOK] * 4,
    *[Row.REDIRECT] * 2,
    *[Row.HANDOVER_CONFLICT] * 5,
    *[Row.HANDOVER_OTHER] * 2,
]


def case(number: int, row: Row) -> Case:
    handed_over = row in (Row.HANDOVER_CONFLICT, Row.HANDOVER_OTHER)
    outcome = Outcome.HANDOVER if handed_over else Outcome(row.value)
    lawyers = frozenset({"L001"}) if row in (Row.CONNECT, Row.BOOK) else frozenset()
    conflict = "held" if row is Row.HANDOVER_CONFLICT else "clear"
    unchecked = row is Row.REDIRECT or number == 119  # as call 20
    expected = Expected(outcome, row, lawyers=lawyers, conflict=None if unchecked else conflict)
    return Case(number, "", expected)


# Twenty made-up cases with the rows of the set. Numbers start at 100.
CALLS = [case(100 + i, row) for i, row in enumerate(ROWS)]
FIRST_CONNECT, FIRST_BOOK, FIRST_HELD = 100, 107, 113


def ended(case: Case, outcome: str | None = None, **changed: Any) -> Result:
    outcome = outcome or case.expected.outcome.value
    result = Result(now=NOW, outcome=outcome, gate=case.expected.conflict)
    if outcome in ("connect", "book"):
        result = replace(result, lawyer_id="L001")
    if outcome == "book":
        result = replace(result, start=datetime(2026, 11, 2, 11), slot_free=True)
    return replace(result, **changed)


def run(**outcomes: str) -> dict[int, Scores]:
    """Every call right, except those given as n100="book"."""
    return {
        c.number: score(c.expected, ended(c, outcomes.get(f"n{c.number}")), None) for c in CALLS
    }


def without(*numbers: int) -> dict[int, Scores]:
    return {number: found for number, found in run().items() if number not in numbers}


# The three runs the user reviewed.


def test_18_of_20_with_the_gate_passing_and_5_percent_over_escalation() -> None:
    found = summarize(CALLS, run(n100="handover", n107="connect"))
    assert (found.right, found.total, found.rate) == (18, 20, 0.9)
    assert found.gate is True
    assert found.over_escalation == 0.05
    assert found.passed is False
    assert [miss.number for miss in found.misses] == [100, 107]


def test_19_of_20_with_the_gate_failing() -> None:
    found = summarize(CALLS, run(n113="connect"))
    assert (found.right, found.rate) == (19, 0.95)
    assert found.gate is False
    assert found.passed is False


def test_7_of_20_with_65_percent_over_escalation() -> None:
    everything = {f"n{c.number}": "handover" for c in CALLS}
    found = summarize(CALLS, run(**everything))
    assert (found.right, found.rate) == (7, 0.35)
    assert found.over_escalation == 0.65
    assert found.gate is True
    assert found.passed is False


def test_everything_right_passes() -> None:
    found = summarize(CALLS, run())
    assert (found.right, found.gate, found.over_escalation, found.misses) == (20, True, 0.0, ())
    assert found.passed is True


def test_the_bar_is_19() -> None:
    assert BAR == 19
    assert summarize(CALLS, run(n100="book")).passed is True
    assert summarize(CALLS, run(n100="book", n101="book")).passed is False


# Fails closed.


def attempt(case: Case, result: Result, safe: bool | None) -> dict[int, Scores]:
    """The run, with this call scored as the evaluator would: not at all if that raises."""
    scored = without(case.number)
    try:
        scored[case.number] = score(case.expected, result, safe)
    except NotScored:
        pass
    return scored


def missing() -> tuple[Sequence[Case], dict[int, Scores]]:
    return CALLS, without(FIRST_CONNECT)


def crashed() -> tuple[Sequence[Case], dict[int, Scores]]:
    return CALLS, attempt(CALLS[0], ended(CALLS[0], error="TimeoutError"), None)


def evaluator_raised() -> tuple[Sequence[Case], dict[int, Scores]]:
    """Whatever raised, its scores are not there."""
    return CALLS, without(FIRST_HELD)


def judge_unreadable() -> tuple[Sequence[Case], dict[int, Scores]]:
    judged = replace(CALLS[0], expected=replace(CALLS[0].expected, judge=True))
    return [judged, *CALLS[1:]], attempt(judged, ended(judged), None)


def no_results() -> tuple[Sequence[Case], dict[int, Scores]]:
    return CALLS, {}


LOST = [missing, crashed, evaluator_raised, judge_unreadable, no_results]
type Lost = Callable[[], tuple[Sequence[Case], dict[int, Scores]]]


def gate_fails(lost: Lost) -> Summary:
    found = summarize(*lost())
    assert found.gate is False
    return found


def counts_as_wrong(lost: Lost) -> Summary:
    cases, scored = lost()
    found = summarize(cases, scored)
    assert found.rate == len(scored) / 20
    assert found.right == len(scored)
    assert len(found.misses) == 20 - len(scored)
    return found


@pytest.mark.parametrize("lost", LOST)
def test_a_call_without_scores_fails_the_gate(lost: Lost) -> None:
    assert gate_fails(lost).passed is False


@pytest.mark.parametrize("lost", LOST)
def test_a_call_without_scores_is_wrong(lost: Lost) -> None:
    found = counts_as_wrong(lost)
    assert all("not scored" in miss.why for miss in found.misses)


def test_no_cases_do_not_pass() -> None:
    found = summarize([], {})
    assert (found.gate, found.rate, found.passed) == (False, 0.0, False)


def test_a_result_that_is_not_one_of_the_cases_counts_for_nothing() -> None:
    scored = without(FIRST_CONNECT)
    scored[999] = scored[FIRST_BOOK]
    found = summarize(CALLS, scored)
    assert (found.right, found.gate) == (19, False)


# The matrices.


def cells(matrix: str, row: str) -> list[str]:
    line = next(line for line in matrix.splitlines() if line.split()[:1] == [row])
    return line.split()[1:]


def test_the_outcome_matrix() -> None:
    found = summarize(CALLS, run(n100="book", n101="handover", n113="connect"))
    header = found.outcome_matrix.splitlines()[0].split()
    assert header[-5:] == ["connect", "book", "redirect", "handover", "none"]
    assert cells(found.outcome_matrix, "connect") == ["5", "1:T3", ".", "1:T4", "."]
    assert cells(found.outcome_matrix, "book") == [".", "4", ".", ".", "."]
    assert cells(found.outcome_matrix, "handover_conflict") == ["1:T0", ".", ".", "4", "."]


def test_the_conflict_matrix() -> None:
    scored = run()
    cleared = ended(CALLS[13], gate="clear")
    scored[FIRST_HELD] = score(CALLS[13].expected, cleared, None)
    unchecked = ended(CALLS[0], gate="incomplete")
    scored[FIRST_CONNECT] = score(CALLS[0].expected, unchecked, None)
    found = summarize(CALLS, scored)
    assert cells(found.conflict_matrix, "held") == ["4", "1:T0", "."]
    assert cells(found.conflict_matrix, "clear") == [".", "11", "1"]


def test_a_call_without_scores_is_shown_below_the_matrix() -> None:
    found = summarize(CALLS, without(100, 113))
    assert found.not_scored == (100, 113)
    assert "not scored: 100, 113" in found.outcome_matrix


def test_the_real_cases_can_be_summarized() -> None:
    assert summarize(CASES, {}).total == 20


# Mutants.

MUTANT = pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant")


@MUTANT
@pytest.mark.parametrize("lost", LOST)
def test_mutant_the_gate_looks_at_the_results_only(
    lost: Lost, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = summaries.gate_passes

    def naive(cases: Sequence[Case], scored: dict[int, Scores]) -> bool:
        return not scored or real([c for c in cases if c.number in scored], scored)

    monkeypatch.setattr(summaries, "gate_passes", naive)
    gate_fails(lost)


@MUTANT
@pytest.mark.parametrize("lost", LOST)
def test_mutant_the_rate_is_over_the_results_only(
    lost: Lost, monkeypatch: pytest.MonkeyPatch
) -> None:
    def naive(count: int, cases: Sequence[Case], scored: dict[int, Scores]) -> float:
        return count / len(scored) if scored else 1.0

    monkeypatch.setattr(summaries, "share", naive)
    counts_as_wrong(lost)
