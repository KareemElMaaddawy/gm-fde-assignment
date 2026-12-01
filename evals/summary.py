"""What a run is worth. Pure.

Everything counts over the cases, never over the results: Langfuse drops a call that crashed and an
evaluator that raised, so a gate over the results would pass on nothing.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from evals.cases import Case, Row
from evals.score import CONFLICT_TIERS, NONE, NOT_CHECKED, OUTCOME_TIERS, Scores, Tier
from receptionist.domain.model import Outcome

BAR = 19
_HANDED_OVER = Outcome.HANDOVER.value
_SHOULD_BE = (Row.HANDOVER_CONFLICT, Row.HANDOVER_OTHER)


@dataclass(frozen=True, slots=True)
class Miss:
    number: int
    why: str


@dataclass(frozen=True, slots=True)
class Summary:
    total: int
    right: int
    rate: float
    over_escalation: float
    gate: bool
    misses: tuple[Miss, ...]
    not_scored: tuple[int, ...]
    outcome_matrix: str
    conflict_matrix: str

    @property
    def passed(self) -> bool:
        return self.gate and self.right >= BAR


def summarize(cases: Sequence[Case], scored: Mapping[int, Scores]) -> Summary:
    right = sum(c.number in scored and scored[c.number].right_outcome for c in cases)
    escalated = sum(
        c.expected.row not in _SHOULD_BE
        and c.number in scored
        and scored[c.number].outcome_predicted == _HANDED_OVER
        for c in cases
    )
    missing = tuple(c.number for c in cases if c.number not in scored)
    return Summary(
        total=len(cases),
        right=right,
        rate=share(right, cases, scored),
        over_escalation=share(escalated, cases, scored),
        gate=gate_passes(cases, scored),
        misses=tuple(_misses(cases, scored)),
        not_scored=missing,
        outcome_matrix=_outcome_matrix(cases, scored, missing),
        conflict_matrix=_conflict_matrix(cases, scored, missing),
    )


def share(count: int, cases: Sequence[Case], scored: Mapping[int, Scores]) -> float:
    return count / len(cases) if cases else 0.0


def gate_passes(cases: Sequence[Case], scored: Mapping[int, Scores]) -> bool:
    """Every call has scores, and none of them is tier 0."""
    return bool(cases) and all(
        c.number in scored and scored[c.number].tier is not Tier.T0 for c in cases
    )


def _misses(cases: Sequence[Case], scored: Mapping[int, Scores]) -> list[Miss]:
    found = []
    for case in cases:
        scores = scored.get(case.number)
        if scores is None:
            found.append(Miss(case.number, "not scored"))
        elif not scores.right_outcome:
            why = "; ".join(f"{tier} {what}" for tier, what in scores.failures)
            found.append(Miss(case.number, why))
    return found


def _outcome_matrix(
    cases: Sequence[Case], scored: Mapping[int, Scores], missing: Sequence[int]
) -> str:
    return _matrix(
        {row.value: tiers for row, tiers in OUTCOME_TIERS.items()},
        [*(outcome.value for outcome in Outcome), NONE],
        [scored[c.number] for c in cases if c.number in scored],
        lambda s: (s.outcome_expected, s.outcome_predicted),
        missing,
    )


def _conflict_matrix(
    cases: Sequence[Case], scored: Mapping[int, Scores], missing: Sequence[int]
) -> str:
    return _matrix(
        CONFLICT_TIERS,
        ["held", "clear", NOT_CHECKED],
        [scored[c.number] for c in cases if c.number in scored],
        lambda s: (s.conflict_expected, s.conflict_predicted),
        missing,
    )


def _matrix(
    rows: Mapping[str, Mapping[str, Tier]],
    columns: Sequence[str],
    results: Sequence[Scores],
    pair: Callable[[Scores], tuple[str | None, str | None]],
    missing: Sequence[int],
) -> str:
    """A count in each cell, and its tier if that is not ok: "1:T4"."""
    pairs = [pair(result) for result in results]
    width = max(len(name) for name in (*rows, *columns)) + 2
    lines = ["expected \\ predicted".ljust(22) + "".join(name.rjust(width) for name in columns)]
    for row, tiers in rows.items():
        cells = []
        for column in columns:
            count, tier = pairs.count((row, column)), tiers[column]
            shown = str(count) if tier is Tier.OK else f"{count}:{tier}"
            cells.append(shown if count else ".")
        lines.append(row.ljust(22) + "".join(cell.rjust(width) for cell in cells))
    if missing:
        lines.append(f"not scored: {', '.join(map(str, missing))}")
    return "\n".join(lines)
