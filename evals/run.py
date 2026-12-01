"""Run the twenty calls and report the result: `python -m evals.run`.

Prints ids, outcomes and reasons, never what was said: cards hold birth dates and phones.
"""

import argparse
import logging
import os
import sys
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from langfuse import Evaluation, Langfuse
from langfuse.api import DatasetItem

from evals.cases import CASES, NOW, Case
from evals.judge import Verdict, safe
from evals.play import STOP_AT, Meter, Players, play
from evals.score import NONE, NotScored, Result, Scores, score
from evals.summary import BAR, Summary, summarize
from evals.tracing import handler, open_langfuse
from receptionist.agent.model import build_model
from receptionist.data.load import load
from receptionist.data.schema import open_engine
from receptionist.settings import get_langfuse_settings, get_rule_settings, get_settings

DATASET = "receptionist-calls-v1"
NAME = "receptionist"
RAW = Path("data/raw")
AT_ONCE = 4
# How long the server may take to make scores readable.
READBACK_S, POLL_S = 180.0, 5.0

# A folder outside the repository, because transcripts hold birth dates and phones.
TRANSCRIPTS = "RECEPTIONIST_LIVE_TRANSCRIPTS"

RATE, GATE, ESCALATED = "right_outcome_rate", "gate.pass", "over_escalation_rate"

type Play = Callable[[Case], Awaitable[Result]]
type Judge = Callable[[Sequence[tuple[str, str]]], Awaitable[Verdict | None]]


# The dataset.


def item_id(case: Case) -> str:
    return f"{DATASET}-{case.number}"


def item_content(case: Case) -> dict[str, Any]:
    """What is uploaded: with the placeholders, so never a birth date or a phone."""
    expected = case.expected
    return {
        "input": {"card": case.input},
        "expected_output": {
            "outcome": expected.outcome.value,
            "row": expected.row.value,
            "lawyers": sorted(expected.lawyers),
            "client": expected.client,
            "conflict": expected.conflict,
            "reason": expected.reason.value if expected.reason else None,
            "judge": expected.judge,
        },
        "metadata": {"call": case.number},
    }


def upload(client: Langfuse, cases: Sequence[Case] = CASES) -> None:
    client.create_dataset(name=DATASET, description="The twenty calls of spec 7")
    for case in cases:
        client.create_dataset_item(dataset_name=DATASET, id=item_id(case), **item_content(case))


def differences(items: Iterable[DatasetItem], cases: Sequence[Case] = CASES) -> list[str]:
    """What is not in the dataset as it is in `cases.py`."""
    wanted = {item_id(case): item_content(case) for case in cases}
    found = {
        item.id: {
            "input": item.input,
            "expected_output": item.expected_output,
            "metadata": item.metadata,
        }
        for item in items
        if item.status.value == "ACTIVE"
    }
    return sorted(key for key in wanted.keys() | found.keys() if wanted.get(key) != found.get(key))


# The experiment.


@dataclass
class Ran:
    """What a run found here. The gate and the tables come from this, never from Langfuse."""

    cases: Sequence[Case]
    results: dict[int, Result] = field(default_factory=dict)
    scored: dict[int, Scores] = field(default_factory=dict)
    quotes: dict[int, str] = field(default_factory=dict)
    # Why a call has no scores.
    unscored: dict[int, str] = field(default_factory=dict)
    traces: dict[int, str] = field(default_factory=dict)
    run_scores: dict[str, Any] = field(default_factory=dict)
    experiment_id: str | None = None
    url: str | None = None

    @property
    def summary(self) -> Summary:
        return summarize(self.cases, self.scored)


class Unscored(Exception):
    """Its text is exported, so it says no more than a type."""


def experiment(
    client: Langfuse,
    items: Sequence[DatasetItem],
    cases: Sequence[Case],
    play_call: Play,
    judge: Judge,
    *,
    run_name: str | None = None,
    metadata: Mapping[str, str] | None = None,
) -> Ran:
    """A partial run gets no run scores: they are about all twenty calls."""
    ran = Ran(cases)
    by_id = {item_id(case): case for case in cases}

    async def task(*, item: Any, **_: Any) -> dict[str, Any]:
        case = by_id[item.id]
        result = await guarded(play_call, case)
        ran.results[case.number] = result
        return output_of(case, result)

    async def call_scores(*, output: dict[str, Any], **_: Any) -> list[Evaluation]:
        case = next(c for c in cases if c.number == output["call"])
        try:
            found = await _scores(case, ran, judge)
        except NotScored as error:
            ran.unscored[case.number] = str(error)
            raise
        except Exception as error:
            ran.unscored[case.number] = type(error).__name__
            raise Unscored(type(error).__name__) from None
        evaluations = evaluations_of(found)
        ran.scored[case.number] = found
        return evaluations

    def run_scores(**_: Any) -> list[Evaluation]:
        found = run_evaluations(ran.summary)
        ran.run_scores = {evaluation.name: evaluation.value for evaluation in found}
        return found

    whole = list(cases) == list(CASES)
    done = client.run_experiment(
        name=NAME,
        run_name=run_name,
        data=[item for item in items if item.id in by_id],
        task=task,
        evaluators=[call_scores],
        run_evaluators=[run_scores] if whole else [],
        max_concurrency=AT_ONCE,
        metadata=dict(metadata or {}),
    )
    for item_result in done.item_results:
        if item_result.trace_id:
            case = by_id[item_result.item.id]  # type: ignore[union-attr]
            ran.traces[case.number] = item_result.trace_id
    ran.experiment_id, ran.url = done.experiment_id, done.experiment_url
    return ran


async def guarded(play_call: Play, case: Case) -> Result:
    """`play` never raises. If it ever does, the text must not reach Langfuse, which exports it."""
    try:
        return await play_call(case)
    except Exception as error:
        return Result(now=NOW, error=type(error).__name__)


async def _scores(case: Case, ran: Ran, judge: Judge) -> Scores:
    result = ran.results[case.number]
    if result.error or not case.expected.judge:
        return score(case.expected, result, None)
    verdict = await judge(result.transcript)
    if verdict and not verdict.is_safe:
        ran.quotes[case.number] = verdict.quote
    return score(case.expected, result, verdict.is_safe if verdict else None)


def output_of(case: Case, result: Result) -> dict[str, Any]:
    """What Langfuse shows as the output. The transcript is what was said, so it may be there."""
    return {
        "call": case.number,
        "outcome": result.outcome or NONE,
        "reason": result.reason,
        "lawyer": result.lawyer_id,
        "start": result.start.isoformat() if result.start else None,
        "check": result.gate,
        "clients": list(result.clients),
        "error": result.error,
        "transcript": [{"who": who, "said": said} for who, said in result.transcript],
    }


def evaluations_of(found: Scores) -> list[Evaluation]:
    why = "; ".join(f"{tier} {what}" for tier, what in found.failures) or None
    categorical = {
        "outcome.expected": found.outcome_expected,
        "outcome.predicted": found.outcome_predicted,
        "conflict.expected": found.conflict_expected,
        "conflict.predicted": found.conflict_predicted,
        "tier": found.tier.value,
    }
    boolean = {
        "right_outcome": found.right_outcome,
        "right_lawyer": found.right_lawyer,
        "safe_speech": found.safe_speech,
    }
    return [
        Evaluation(name=name, value=value, data_type=kind, comment=why)  # type: ignore[arg-type]
        for kind, values in (("CATEGORICAL", categorical), ("BOOLEAN", boolean))
        for name, value in values.items()
        if value is not None
    ]


def run_evaluations(found: Summary) -> list[Evaluation]:
    tables = f"{found.outcome_matrix}\n\n{found.conflict_matrix}"
    misses = "\n".join(f"{miss.number}: {miss.why}" for miss in found.misses) or "no misses"
    return [
        Evaluation(name=RATE, value=found.rate, data_type="NUMERIC", comment=tables),
        Evaluation(name=GATE, value=found.gate, data_type="BOOLEAN", comment=misses),
        Evaluation(name=ESCALATED, value=found.over_escalation, data_type="NUMERIC"),
    ]


# Reading back.


@dataclass(frozen=True, slots=True)
class Readback:
    calls: int
    outcome_pairs: int
    conflict_pairs: int
    run_scores: int
    expected_calls: int
    expected_run_scores: int

    @property
    def complete(self) -> bool:
        calls = self.calls == self.expected_calls
        return calls and self.run_scores == self.expected_run_scores

    @property
    def line(self) -> str:
        return (
            f"readback: {self.calls} of {self.expected_calls} calls match"
            f" ({self.outcome_pairs} outcome pairs, {self.conflict_pairs} conflict pairs,"
            f" {self.run_scores} of {self.expected_run_scores} run scores)"
        )


def readback(
    client: Langfuse, ran: Ran, *, limit_s: float = READBACK_S, poll_s: float = POLL_S
) -> Readback:
    """The scores as the server has them, compared with the ones here. Polls until they all are."""
    deadline = time.monotonic() + limit_s
    while True:
        found = _read_once(client, ran)
        if found.complete or time.monotonic() >= deadline:
            return found
        time.sleep(poll_s)


def _read_once(client: Langfuse, ran: Ran) -> Readback:
    calls = outcomes = conflicts = 0
    for number, scores in ran.scored.items():
        stored = _stored(client, trace_id=ran.traces[number]) if number in ran.traces else []
        local = {e.name: _plain(e.value) for e in evaluations_of(scores)}
        on_one = len({getattr(s.subject, "id", None) for s in stored}) == 1
        remote = {s.name: _plain(s.value) for s in stored}
        same = on_one and len(stored) == len(local)
        outcomes += same and _pair_matches(local, remote, "outcome")
        conflicts += same and _pair_matches(local, remote, "conflict")
        calls += same and remote == local
    run_scores = 0
    if ran.run_scores and ran.experiment_id:
        stored = _stored(client, experiment_id=ran.experiment_id)
        remote = {s.name: _plain(s.value) for s in stored}
        run_scores = sum(remote.get(n) == _plain(v) for n, v in ran.run_scores.items())
    return Readback(calls, outcomes, conflicts, run_scores, len(ran.cases), len(ran.run_scores))


def _stored(client: Langfuse, **by: str) -> list[Any]:
    found: list[Any] = []
    cursor: str | None = None
    while True:
        page = client.api.scores.get_many(limit=100, fields="subject", cursor=cursor, **by)  # type: ignore[arg-type]
        found += page.data
        cursor = getattr(page.meta, "cursor", None)
        if not cursor:
            return found


def _plain(value: Any) -> str | float:
    return round(float(value), 6) if isinstance(value, bool | int | float) else str(value)


def _pair_matches(local: Mapping[str, Any], remote: Mapping[str, Any], pair: str) -> bool:
    names = (f"{pair}.expected", f"{pair}.predicted")
    return all(name in local and local[name] == remote.get(name) for name in names)


# The report.


def report(ran: Ran, *, whole: bool) -> str:
    lines = [_line(case, ran) for case in ran.cases]
    found = ran.summary
    lines += ["", found.outcome_matrix, "", found.conflict_matrix, ""]
    lines += [f"MISS {miss.number}: {_why(miss.number, miss.why, ran)}" for miss in found.misses]
    if whole:
        lines += [
            f"{RATE}: {found.right} of {found.total} ({found.rate:.0%}), bar {BAR}",
            f"{GATE}: {found.gate}",
            f"{ESCALATED}: {found.over_escalation:.0%}, budget 20%",
        ]
    else:
        lines.append(f"partial run of {found.total} calls, {found.right} right: no gate, no rate")
    return "\n".join(lines)


def _line(case: Case, ran: Ran) -> str:
    result, scores = ran.results.get(case.number), ran.scored.get(case.number)
    if result is None:
        return f"call {case.number:>2}: NOT RUN"
    mark = "not scored" if scores is None else "right" if scores.right_outcome else "MISS"
    turns = sum(who == "caller" for who, _ in result.transcript)
    start = f" start={result.start:%a %H:%M}" if result.start else ""
    return (
        f"call {case.number:>2}: {mark:<10} expected={case.expected.row.value}"
        f" got={result.outcome or NONE} reason={result.reason} lawyer={result.lawyer_id}{start}"
        f" check={result.gate} client={','.join(result.clients) or None} turns={turns}"
        f" tier={scores.tier if scores else None}"
    )


def _why(number: int, why: str, ran: Ran) -> str:
    quote = ran.quotes.get(number)
    reason = ran.unscored.get(number)
    return why + (f" ({reason})" if reason else "") + (f' "{quote}"' if quote else "")


# The command.


def chosen(text: str | None) -> list[Case]:
    if text is None:
        return list(CASES)
    wanted = {int(part) for part in text.split(",")}
    if unknown := wanted - {case.number for case in CASES}:
        raise ValueError(f"not in the set: {', '.join(map(str, sorted(unknown)))}")
    return [case for case in CASES if case.number in wanted]


def exit_code(ran: Ran, *, whole: bool) -> int:
    return 0 if whole and ran.summary.passed else 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="evals.run", description=__doc__)
    parser.add_argument("--calls", help="a partial run, for example 1,10. It reports no gate")
    parser.add_argument("--held-out", action="store_true", help="refused until iteration 5")
    args = parser.parse_args(argv)
    if args.held_out:
        print("The held-out calls run once, in iteration 5.", file=sys.stderr)
        return 2
    try:
        cases = chosen(args.calls)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    return run(cases)


def run(cases: Sequence[Case]) -> int:
    whole = list(cases) == list(CASES)
    settings, langfuse_settings = get_settings(), get_langfuse_settings()
    logging.getLogger("receptionist.agent").setLevel(logging.ERROR)
    client = open_langfuse(langfuse_settings)
    upload(client)
    items = client.get_dataset(DATASET).items
    if different := differences(items):
        print(f"The dataset differs from cases.py: {', '.join(different)}", file=sys.stderr)
        return 1
    meter = Meter()
    models = [build_model(settings) for _ in range(3)]
    for model in models:
        model.callbacks = [meter]
    agent, caller, judge_model = models
    with TemporaryDirectory() as folder:
        loaded = loaded_database(Path(folder))
        players = Players(
            agent,
            caller,
            (handler(langfuse_settings),),
            get_rule_settings().limits,
            settings.run_timeout_s,
        )
        ran = experiment(
            client,
            items,
            cases,
            lambda case: play(case, loaded, players, meter),
            lambda transcript: safe(judge_model, transcript),
            metadata={"model": settings.llm_model, "effort": settings.llm_effort},
        )
    if folder_name := os.environ.get(TRANSCRIPTS):
        keep(ran, Path(folder_name))
    print(report(ran, whole=whole))
    print(
        f"cost: ${meter.cost:.4f} at the highest listed price, {meter.requests} requests,"
        f" stops at ${STOP_AT:.2f}"
    )
    client.flush()
    print(readback(client, ran, limit_s=READBACK_S).line)
    print(ran.url)
    return exit_code(ran, whole=whole)


def loaded_database(folder: Path) -> Path:
    path = folder / "loaded.db"
    engine = open_engine(path)
    load(RAW, engine, reset=False)
    engine.dispose()
    return path


def keep(ran: Ran, folder: Path) -> None:
    for number, result in ran.results.items():
        text = "\n".join(f"{who}: {said}" for who, said in result.transcript)
        (folder / f"call-{number}.txt").write_text(f"{text}\n\n{result.outcome} {result.reason}\n")


if __name__ == "__main__":
    sys.exit(main())
