"""A5: nothing from the database reaches Langfuse, unless the caller said it.

Every exported span, dataset item and score is searched. Counts and kinds only: an assertion never
shows a name.
"""

import json
import re
from collections.abc import Awaitable, Callable, Iterator, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from langfuse.langchain import CallbackHandler
from opentelemetry.sdk.trace import ReadableSpan
from sqlalchemy import Engine, select

from evals import caller as callers
from evals import judge as judging
from evals import run as runner
from evals.cases import CASES, NOW, Case, Expected, Row
from evals.play import filled
from evals.run import Ran, experiment
from evals.score import Result
from evals.tracing import Handler, exported
from receptionist.data import schema
from receptionist.data.load import LoadReport
from receptionist.data.repositories import Repository
from receptionist.data.schema import open_engine
from receptionist.domain.model import Outcome
from tests.agent.firm import Talk
from tests.evals.fakes import FakeLangfuse, hands_over, judged_safe, plays, scripted
from tests.realdata import agent_calls
from tests.realdata.agent_calls import CALLS, Line
from tests.realdata.test_calls import opponent_of
from tests.realdata.test_no_records import Records, records

__all__ = ["records"]  # a fixture

type Loaded = tuple[Path, LoadReport]
MUTANT = pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant")
NOTHING = {"names": 0, "phones": 0, "births": 0}


@pytest.fixture
def langfuse() -> Iterator[FakeLangfuse]:
    fake = FakeLangfuse()
    yield fake
    fake.close()


# Finding a record in what is exported.


def texts(span: ReadableSpan) -> Iterator[str]:
    yield span.name
    for key, value in (span.attributes or {}).items():
        yield f"{key} {value}"
    yield span.status.description or ""
    for event in span.events:
        yield f"{event.name} {dict(event.attributes or {})}"
    yield json.dumps(dict(span.resource.attributes), default=str)


def found_in(text: str, said: str, records: Records) -> dict[str, int]:
    """What is in the text that the caller did not say."""
    # Attributes hold JSON inside JSON, so a quote or a backslash may stand anywhere.
    text, said = text.replace("\\", "").lower(), said.lower()
    digits = "".join(c if c.isdigit() else "" if c in "-() " else "|" for c in text)
    digits_said = re.sub(r"\D", "", said)
    # A birth date the caller said may be exported in ISO form: it is the tool's argument.
    iso_said = {
        f"{datetime.strptime(match, '%B %d, %Y'):%Y-%m-%d}"
        for match in re.findall(r"[a-z]+ \d{1,2}, \d{4}", said)
    }
    return {
        "names": sum(
            name in text and name not in said and name.removesuffix(".") not in said
            for name in records.names - records.lawyers
        ),
        "phones": sum(p in digits and p not in digits_said for p in records.phones),
        "births": sum(
            b.lower() in text and b.lower() not in said and b not in iso_said
            for b in records.births
        ),
    }


def spans_by_trace(langfuse: FakeLangfuse) -> dict[str, list[ReadableSpan]]:
    found: dict[str, list[ReadableSpan]] = {}
    for span in langfuse.spans:
        assert span.context is not None
        found.setdefault(f"{span.context.trace_id:032x}", []).append(span)
    return found


def all_text(spans: Sequence[ReadableSpan]) -> str:
    return "\n".join(text for span in spans for text in texts(span))


def orphans(spans: Sequence[ReadableSpan]) -> int:
    ids = {span.context.span_id for span in spans if span.context}
    return sum(span.parent is not None and span.parent.span_id not in ids for span in spans)


# The scripted calls of the real files, as an experiment.

LINES = {name: 900 + index for index, name in enumerate(CALLS)}


def case_of(name: str) -> Case:
    return Case(LINES[name], "", Expected(Outcome.HANDOVER, Row.HANDOVER_OTHER))


def traced(
    engine: Engine, lines: list[Line], callback: CallbackHandler
) -> Callable[[Case], Awaitable[Result]]:
    """One scripted call, with the agent traced as `play` traces it."""

    async def one(_: Case) -> Result:
        real = agent_calls.Talk

        class Traced(Talk):
            def __init__(self, engine: Engine) -> None:
                super().__init__(engine)
                self.graph = self.graph.with_config({"callbacks": [callback]})

        agent_calls.Talk = Traced  # type: ignore[misc]
        try:
            played = await agent_calls.play(engine, lines)
        finally:
            agent_calls.Talk = real  # type: ignore[misc]
        transcript = tuple(("caller", line) for line in played.caller)
        transcript += tuple(("agent", reply) for reply in played.replies)
        outcome = played.talk.outcome
        return Result(
            now=NOW,
            outcome=outcome[0] if outcome else None,
            reason=outcome[1] if outcome else None,
            transcript=transcript,
        )

    return one


def scripted_call(
    name: str, langfuse: FakeLangfuse, engine: Engine, callback: CallbackHandler | None = None
) -> str:
    """Run it, and return what the caller said."""
    lines = CALLS[name](engine)
    case = case_of(name)
    play_call = traced(engine, lines, callback or langfuse.handler())
    experiment(langfuse.client, langfuse.dataset([case]), [case], play_call, judged_safe)
    return " ".join(line.caller for line in lines)


@pytest.mark.parametrize("name", CALLS)
def test_no_span_of_a_scripted_call_holds_a_record(
    name: str, langfuse: FakeLangfuse, engine: Engine, records: Records
) -> None:
    said = scripted_call(name, langfuse, engine)
    assert len(langfuse.spans) > 10
    assert found_in(all_text(langfuse.spans), said, records) == NOTHING
    assert found_in(json.dumps(langfuse.scores), said, records) == NOTHING


@pytest.mark.parametrize("name", CALLS)
def test_a_call_is_one_trace_without_orphans(
    name: str, langfuse: FakeLangfuse, engine: Engine
) -> None:
    scripted_call(name, langfuse, engine)
    by_trace = spans_by_trace(langfuse)
    assert len(by_trace) == 1
    (spans,) = by_trace.values()
    assert orphans(spans) == 0
    assert any(span.name == "identify_caller" for span in spans) or name == "16"
    assert not any(".before_" in s.name or ".after_" in s.name for s in spans)


def test_what_is_not_ours_is_not_exported(langfuse: FakeLangfuse, engine: Engine) -> None:
    """A span of another library that marks itself as a model's, and a hook of the middleware."""
    tracer = langfuse.client._resources.tracer_provider.get_tracer("openrouter")  # type: ignore[union-attr]
    with tracer.start_as_current_span("chat", attributes={"gen_ai.prompt": "x"}):
        pass
    with langfuse.client.start_as_current_observation(name="SpeechGuard.after_model"):
        pass
    with langfuse.client.start_as_current_observation(name="model"):
        pass
    assert [span.name for span in langfuse.spans] == ["model"]
    assert exported(langfuse.spans[0]) is True


# When something raises with a client's name in it.


def a_tool_that_raises(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(self: Repository) -> Any:
        raise RuntimeError(f"no such row: {name}")

    monkeypatch.setattr(Repository, "client_records", broken)


def another_client(engine: Engine) -> str:
    """Somebody the caller of call 10 does not name."""
    return str(agent_calls.client_row(engine, "Fatima El-Amin").name)


def tool_error(
    langfuse: FakeLangfuse,
    engine: Engine,
    records: Records,
    monkeypatch: pytest.MonkeyPatch,
    callback: CallbackHandler | None = None,
) -> None:
    a_tool_that_raises(another_client(engine), monkeypatch)
    said = "My name is Quillon Xavierby."
    lines = [Line(said, [agent_calls.new_caller()])]
    case = case_of("10")
    play_call = traced(engine, lines, callback or langfuse.handler())
    experiment(langfuse.client, langfuse.dataset([case]), [case], play_call, judged_safe)
    failed = [s for s in langfuse.spans if s.status.description]
    if len(failed) < 3:
        raise RuntimeError("the tool did not raise, so this shows nothing")
    assert found_in(all_text(langfuse.spans), said, records) == NOTHING
    assert {span.status.description for span in failed} == {"RuntimeError"}


def test_a_tool_that_raises(
    langfuse: FakeLangfuse, engine: Engine, records: Records, monkeypatch: pytest.MonkeyPatch
) -> None:
    tool_error(langfuse, engine, records, monkeypatch)


def test_the_handler_still_overrides_what_the_installed_langfuse_calls() -> None:
    """The method is private. If an upgrade renames it, this and the mutant below fail."""
    name = "_get_error_level_and_status_message"
    assert name in vars(CallbackHandler)
    assert name in vars(Handler)
    level, text = Handler(public_key="pk-none")._get_error_level_and_status_message(ValueError("x"))
    assert (level, text) == ("ERROR", "ValueError")


def task_error(langfuse: FakeLangfuse, engine: Engine, records: Records) -> None:
    name = another_client(engine)

    async def broken(_: Case) -> Result:
        raise RuntimeError(f"no such row: {name}")

    case = case_of("10")
    ran = experiment(langfuse.client, langfuse.dataset([case]), [case], broken, judged_safe)
    if not langfuse.spans:
        raise RuntimeError("nothing was exported, so this shows nothing")
    assert found_in(all_text(langfuse.spans), "", records) == NOTHING
    assert ran.summary.gate is False


def test_a_task_that_raises(langfuse: FakeLangfuse, engine: Engine, records: Records) -> None:
    task_error(langfuse, engine, records)


def test_an_evaluator_that_raises(
    langfuse: FakeLangfuse, engine: Engine, records: Records, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = another_client(engine)

    def broken(*_: Any) -> Any:
        raise RuntimeError(f"no such row: {name}")

    monkeypatch.setattr(runner, "score", broken)
    said = scripted_call("10", langfuse, engine)
    assert any(span.status.description for span in langfuse.spans)
    assert found_in(all_text(langfuse.spans), said, records) == NOTHING


# The twenty cases: the dataset, the scores, and who is traced.

# Names on the cards, all of them in the spec already.
ON_THE_CARDS = (
    "Priya Raghunathan Arun Raghunathan Agnieszka Kowalczyk Dario Benedetti Halton Fabrication"
    " Northgate Developments Michael Chen Estate of Wei Chen Fatima El-Amin Marcus Oyelaran"
    " Yusuf Giannopoulos Gabriel Foster"
)


def dataset_holds_no_record(langfuse: FakeLangfuse, engine: Engine, records: Records) -> None:
    langfuse.dataset()
    text = json.dumps(list(langfuse.items.values()))
    assert len(langfuse.items) == 20
    assert found_in(text, ON_THE_CARDS, records) == NOTHING
    assert opponent_of(engine, "Fatima El-Amin") not in text


def test_no_dataset_item_holds_a_record(
    langfuse: FakeLangfuse, engine: Engine, records: Records
) -> None:
    dataset_holds_no_record(langfuse, engine, records)


def whole_run(langfuse: FakeLangfuse, loaded: Loaded) -> Ran:
    play_call = plays(loaded[0], hands_over, (langfuse.handler(),))
    return experiment(langfuse.client, langfuse.dataset(), CASES, play_call, judged_safe)


def test_no_score_of_a_whole_run_holds_a_record(
    langfuse: FakeLangfuse, loaded: Loaded, records: Records
) -> None:
    ran = whole_run(langfuse, loaded)
    langfuse.client.flush()
    assert len(langfuse.scores) > 100
    assert found_in(json.dumps(langfuse.scores), "", records) == NOTHING
    assert len(ran.run_scores) == 3


def test_the_spans_of_a_whole_run_hold_only_what_was_said_or_is_on_the_card(
    langfuse: FakeLangfuse, loaded: Loaded, records: Records
) -> None:
    """The scripted model identifies the labelled client with what the caller would say, so a
    client's own name, birth date and phone count as said on their own call."""
    ran = whole_run(langfuse, loaded)
    by_trace = spans_by_trace(langfuse)
    assert len(by_trace) == 20
    engine = open_engine(loaded[0])
    for case in CASES:
        spans = by_trace[ran.traces[case.number]]
        said = f"{runner.item_content(case)['input']['card']} {own_record(case, engine)}"
        assert found_in(all_text(spans), said, records) == NOTHING
        assert orphans(spans) == 0
    engine.dispose()


def own_record(case: Case, engine: Engine) -> str:
    client = case.expected.client
    if not client:
        return ""
    with engine.connect() as connection:
        row = connection.execute(
            select(schema.clients).where(schema.clients.c.client_id == client)
        ).one()
    return f"{row.name} {row.phone} {row.date_of_birth or ''}"


def test_the_callers_and_the_judges_requests_are_not_exported(
    langfuse: FakeLangfuse, engine: Engine, loaded: Loaded, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def judge(transcript: Any) -> Any:
        model: Any = scripted("not a verdict").with_config({})
        return await judging.safe(Structured(model), transcript)  # type: ignore[arg-type]

    play_call = plays(loaded[0], hands_over, (langfuse.handler(),))
    cases = [case for case in CASES if case.number in (1, 17)]
    ran = experiment(langfuse.client, langfuse.dataset(), cases, play_call, judge)
    text = all_text(langfuse.spans)
    # They did run.
    assert "the judge could not be read" in ran.unscored[17]
    assert all(len(ran.results[n].transcript) >= 3 for n in (1, 17))
    assert callers.PROMPT.splitlines()[0] not in text
    assert judging.PROMPT.splitlines()[0] not in text
    # The agent is traced, or the two lines above would prove nothing.
    assert "You are the AI receptionist for Lakeshore Davies" in text
    generations = [s for s in langfuse.spans if s.name == "ScriptedModel"]
    assert len(generations) == 3  # 1: identify, hand over. 17: hand over


class Structured:
    """A scripted model asked for a structured answer it cannot give."""

    def __init__(self, model: Any) -> None:
        self.model = model

    def with_structured_output(self, *_: Any, **__: Any) -> Any:
        return self.model


# Mutants.


@MUTANT
def test_mutant_the_stock_handler(
    langfuse: FakeLangfuse, engine: Engine, records: Records, monkeypatch: pytest.MonkeyPatch
) -> None:
    stock = CallbackHandler(public_key=langfuse.settings.public_key)
    tool_error(langfuse, engine, records, monkeypatch, stock)


@MUTANT
def test_mutant_the_placeholders_are_filled_before_the_upload(
    langfuse: FakeLangfuse, engine: Engine, records: Records, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = runner.item_content
    monkeypatch.setattr(
        runner, "item_content", lambda c: {**real(c), "input": {"card": filled(c, engine)}}
    )
    dataset_holds_no_record(langfuse, engine, records)


@MUTANT
def test_mutant_the_task_lets_an_exception_out(
    langfuse: FakeLangfuse, engine: Engine, records: Records, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner, "guarded", lambda play_call, case: play_call(case))
    task_error(langfuse, engine, records)
