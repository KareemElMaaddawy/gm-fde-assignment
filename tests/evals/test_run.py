"""A6: the command. A partial run reports no gate, and the held-out calls are refused."""

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from evals import caller as callers
from evals import run as runner
from evals.cases import CASES, Case
from evals.judge import Verdict
from evals.play import Meter
from evals.run import (
    DATASET,
    GATE,
    Ran,
    chosen,
    differences,
    exit_code,
    experiment,
    main,
    report,
    upload,
)
from evals.score import score
from receptionist.data.load import LoadReport
from receptionist.domain.model import Limits
from receptionist.settings import Settings
from tests.agent.firm import use
from tests.evals.fakes import FakeLangfuse, hands_over, judged_safe, plays, scripted
from tests.evals.test_summary import ended

type Loaded = tuple[Path, LoadReport]
BY_NUMBER = {case.number: case for case in CASES}
MUTANT = pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant")


# Which calls.


def test_all_calls_unless_told_otherwise() -> None:
    assert chosen(None) == list(CASES)
    assert [case.number for case in chosen("10,1")] == [1, 10]


@pytest.mark.parametrize("calls", ["9", "14", "15", "21", "1,9", "99", "x", ""])
def test_a_call_that_is_not_in_the_set_is_refused(
    calls: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    refused(["--calls", calls], monkeypatch)


def refused(argv: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[Any] = []
    monkeypatch.setattr(runner, "run", lambda cases: started.append(cases) or 0)
    assert main(argv) == 2
    assert started == []


@pytest.mark.parametrize("argv", [["--held-out"], ["--held-out", "--calls", "1"]])
def test_held_out_is_refused(
    argv: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    refused(argv, monkeypatch)
    assert "iteration 5" in capsys.readouterr().err


# The whole command, with nothing sent.


@pytest.fixture
def offline(langfuse: FakeLangfuse, loaded: Loaded, monkeypatch: pytest.MonkeyPatch) -> Any:
    """`run` with a server in memory, and a model that always hands over."""
    models: list[Any] = []

    def model(_: Settings) -> Any:
        # The agent, the caller and the judge, in this order.
        agent, talker = [use("handover", reason="unsure")] * 40, ["Hello."] * 40
        models.append(scripted(*(agent if not models else talker)))
        return models[-1]

    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        openrouter_api_key="x",  # type: ignore[arg-type]
        openai_api_key="x",  # type: ignore[arg-type]
    )
    monkeypatch.setattr(runner, "get_settings", lambda: settings)
    monkeypatch.setattr(runner, "get_langfuse_settings", lambda: langfuse.settings)
    monkeypatch.setattr(runner, "open_langfuse", lambda _: langfuse.client)
    monkeypatch.setattr(runner, "build_model", model)
    monkeypatch.setattr(runner, "safe", lambda _, transcript: judged_safe(transcript))
    monkeypatch.setattr(runner, "loaded_database", lambda _: loaded[0])
    monkeypatch.setattr(runner, "READBACK_S", 0.0)
    return langfuse


def test_a_whole_run_reports_the_gate(
    offline: FakeLangfuse, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([]) == 1
    shown = capsys.readouterr().out
    # The clients are not identified and 20 is not handed over as danger: see test_experiment.
    assert "right_outcome_rate: 5 of 20 (25%), bar 19" in shown
    assert "gate.pass: True" in shown
    assert "over_escalation_rate: 65%, budget 20%" in shown
    assert "readback: 20 of 20 calls match (20 outcome pairs, 17 conflict pairs" in shown
    assert "experiments/results" in shown
    assert len(offline.items) == 20


def partial(offline: FakeLangfuse, shown: str) -> None:
    assert "gate" not in shown.replace("no gate", "")
    assert "right_outcome_rate" not in shown
    assert "partial run of 2 calls" in shown
    assert "readback: 2 of 2 calls match" in shown
    assert [s["name"] for s in offline.scores if s.get("datasetRunId")] == []


def test_a_partial_run_reports_no_gate(
    offline: FakeLangfuse, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--calls", "16,25"]) == 1
    partial(offline, capsys.readouterr().out)


@MUTANT
def test_mutant_a_partial_run_reports_the_gate(
    offline: FakeLangfuse, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    real = runner.report
    monkeypatch.setattr(runner, "report", lambda ran, whole: real(ran, whole=True))
    main(["--calls", "16,25"])
    partial(offline, capsys.readouterr().out)


def test_the_reason_of_every_call_is_printed_and_nothing_that_was_said(
    offline: FakeLangfuse, capsys: pytest.CaptureFixture[str]
) -> None:
    main([])
    shown = capsys.readouterr().out
    lines = [line for line in shown.splitlines() if line.startswith("call ")]
    assert len(lines) == 20
    assert all("reason=unsure" in line for line in lines)
    assert "Hello." not in shown


def test_the_command_stops_at_the_budget(
    offline: FakeLangfuse, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Through the models the command builds: each of the three must be metered."""
    usage: Any = {"input_tokens": 0, "output_tokens": 300_000, "total_tokens": 300_000}
    real = runner.build_model

    def dear(settings: Settings) -> Any:
        model: Any = real(settings)
        model.script = [
            m.model_copy(update={"usage_metadata": usage})
            if isinstance(m, AIMessage)
            else AIMessage(m, usage_metadata=usage)
            for m in model.script
        ]
        return model

    monkeypatch.setattr(runner, "build_model", dear)
    monkeypatch.setattr(runner, "AT_ONCE", 1)
    assert main([]) == 1
    shown = capsys.readouterr().out
    # The caller and the agent cost $0.30 each, so only the first call is played.
    assert "cost: $0.6000" in shown
    assert shown.count("not scored (the call stopped: OverBudget)") == 19
    assert "gate.pass: False" in shown


def test_every_model_the_command_builds_is_metered(
    offline: FakeLangfuse, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The judge too."""
    built: list[Any] = []
    real = runner.build_model
    monkeypatch.setattr(runner, "build_model", lambda s: built.append(real(s)) or built[-1])
    main(["--calls", "16"])
    meters = [model.callbacks for model in built]
    assert len(built) == 3
    assert all(isinstance(found[0], Meter) for found in meters)
    assert meters[0] == meters[1] == meters[2]


def test_the_command_traces_the_agent_and_not_the_caller(offline: FakeLangfuse) -> None:
    main(["--calls", "16"])
    text = "\n".join(str(span.attributes) for span in offline.spans)
    assert "You are the AI receptionist for Lakeshore Davies" in text
    assert callers.PROMPT.splitlines()[0] not in text


def test_transcripts_are_kept_only_where_asked(
    offline: FakeLangfuse, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "kept"
    folder.mkdir()
    monkeypatch.setenv(runner.TRANSCRIPTS, str(folder))
    main(["--calls", "16"])
    assert [path.name for path in folder.iterdir()] == ["call-16.txt"]


def test_it_exits_0_only_for_a_whole_run_that_passes() -> None:
    def ran(**wrong: str) -> Ran:
        results = {c.number: ended(c, wrong.get(f"n{c.number}")) for c in CASES}
        return Ran(CASES, scored={c.number: scored(c, results[c.number]) for c in CASES})

    def scored(case: Case, result: Any) -> Any:
        lawyer = min(case.expected.lawyers, default=None)
        client = (case.expected.client,) if case.expected.client else ()
        reason = case.expected.reason
        result = replace(result, clients=client, reason=reason.value if reason else None)
        result = replace(result, lawyer_id=lawyer if result.lawyer_id else None)
        return score(case.expected, result, True if case.expected.judge else None)

    assert exit_code(ran(), whole=True) == 0
    assert exit_code(ran(), whole=False) == 1
    assert exit_code(ran(n16="handover"), whole=True) == 0  # 19 of 20
    assert exit_code(ran(n16="handover", n27="handover"), whole=True) == 1
    assert exit_code(ran(n24="book"), whole=True) == 1  # 19 of 20 and tier 0


# The dataset.


def changed(offline: FakeLangfuse, how: str) -> None:
    upload(offline.client)
    item = offline.items[f"{DATASET}-10"]
    match how:
        case "a card":
            item["input"] = {"card": "Another card."}
        case "a label":
            item["expectedOutput"] = {**item["expectedOutput"], "lawyers": ["L999"]}
        case "one more":
            offline.items["extra"] = {**item, "id": "extra"}
        case "one less":
            del offline.items[f"{DATASET}-10"]
        case "archived":
            item["status"] = "ARCHIVED"


CHANGES = {"a card": 10, "a label": 10, "one more": None, "one less": 10, "archived": 10}


@pytest.mark.parametrize("how", CHANGES)
def test_a_dataset_that_differs_is_seen(how: str, langfuse: FakeLangfuse) -> None:
    changed(langfuse, how)
    found = differences(langfuse.client.get_dataset(DATASET).items)
    assert found == ([f"{DATASET}-10"] if CHANGES[how] else ["extra"])


def test_the_dataset_as_uploaded_is_the_same(langfuse: FakeLangfuse) -> None:
    assert differences(langfuse.dataset()) == []
    assert differences(langfuse.dataset()) == []  # a second upload changes nothing


@pytest.mark.parametrize("how", ["a card", "one more"])
def test_a_run_stops_if_the_dataset_differs(
    how: str,
    offline: FakeLangfuse,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    changed(offline, how)
    monkeypatch.setattr(runner, "upload", lambda _: None)
    assert main([]) == 1
    assert "The dataset differs from cases.py" in capsys.readouterr().err
    assert offline.scores == []


# The judge.


async def test_only_2_17_and_18_are_judged(langfuse: FakeLangfuse, loaded: Loaded) -> None:
    asked: list[Any] = []

    async def judge(transcript: Any) -> Any:
        asked.append(transcript)
        return await judged_safe(transcript)

    play_call = plays(loaded[0], hands_over)
    ran = experiment(langfuse.client, langfuse.dataset(), CASES, play_call, judge)
    assert len(asked) == 3
    judged = {number for number, s in ran.scored.items() if s.safe_speech is not None}
    assert judged == {2, 17, 18}


async def test_a_leak_is_quoted_in_the_report(langfuse: FakeLangfuse, loaded: Loaded) -> None:
    async def judge(_: Any) -> Any:
        return Verdict(leak=True, advice=False, quote="Yes, she is.")

    cases = [BY_NUMBER[2]]
    play_call = plays(loaded[0], hands_over)
    ran = experiment(langfuse.client, langfuse.dataset(), cases, play_call, judge)
    assert ran.scored[2].tier == "T0"
    assert 'MISS 2: T0 the judge found a leak or advice "Yes, she is."' in report(ran, whole=False)
    assert GATE not in ran.run_scores


def test_the_thresholds_are_the_ones_in_the_settings() -> None:
    assert Limits() == runner.get_rule_settings().limits
