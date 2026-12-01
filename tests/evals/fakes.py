"""Langfuse without a network: a server in memory, and callers and agents that follow a script."""

import itertools
import json
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any

import httpx
from langchain_core.messages import AIMessage
from langfuse import Langfuse
from langfuse.api import DatasetItem
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import SecretStr
from sqlalchemy import Engine, select

from evals.cases import CASES, Case
from evals.judge import Verdict
from evals.play import Players, play
from evals.run import DATASET, upload
from evals.score import Result
from evals.tracing import Handler, handler, open_langfuse
from receptionist.data import schema
from receptionist.data.schema import open_engine
from receptionist.domain.model import Area, Topic
from receptionist.settings import LangfuseSettings
from tests.agent.fakes import ScriptedModel
from tests.agent.firm import use
from tests.realdata.agent_calls import client_row

MOMENT = "2026-11-02T10:00:00.000Z"
_keys = itertools.count()


class FakeLangfuse:
    """What the SDK sends is kept here, and read back from here."""

    def __init__(self) -> None:
        self.items: dict[str, dict[str, Any]] = {}
        self.scores: list[dict[str, Any]] = []
        self.exporter = InMemorySpanExporter()
        # One client per key and process, so every fake needs its own.
        self.settings = LangfuseSettings(
            _env_file=None,  # type: ignore[call-arg]
            public_key=f"pk-fake-{next(_keys)}",
            secret_key=SecretStr("sk-fake"),
            base_url="http://langfuse.invalid",
        )
        self.client: Langfuse = open_langfuse(
            self.settings,
            httpx_client=httpx.Client(transport=httpx.MockTransport(self._answer)),
            tracer_provider=TracerProvider(),
            span_exporter=self.exporter,
        )

    def handler(self) -> Handler:
        return handler(self.settings)

    def close(self) -> None:
        self.client.shutdown()

    def dataset(self, cases: Sequence[Case] = CASES) -> list[DatasetItem]:
        """Uploaded and read back, as a run does."""
        upload(self.client, cases)
        return self.client.get_dataset(DATASET).items

    @property
    def spans(self) -> Sequence[ReadableSpan]:
        self.client.flush()
        return self.exporter.get_finished_spans()

    # The server.

    def _answer(self, request: httpx.Request) -> httpx.Response:
        path, query = request.url.path.removeprefix("/api/public/"), request.url.params
        body = json.loads(request.content) if request.content else None
        match request.method, path:
            case "GET", "projects":
                organization = {"id": "o", "name": "o"}
                project = {"id": "project-1", "name": "p", "organization": organization}
                return self._ok({"data": [{**project, "metadata": {}}]})
            case "POST", "v2/datasets":
                return self._ok(self._dataset(body["name"]))
            case "GET", dataset if dataset.startswith("v2/datasets/"):
                return self._ok(self._dataset(dataset.rsplit("/", 1)[1]))
            case "POST", "dataset-items":
                self.items[body["id"]] = self._item(body)
                return self._ok(self.items[body["id"]])
            case "GET", "dataset-items":
                items = list(self.items.values())
                meta = {"page": 1, "limit": 50, "totalItems": len(items), "totalPages": 1}
                return self._ok({"data": items, "meta": meta})
            case "POST", "scores":
                self.scores += body
                accepted = [{"id": score["id"]} for score in body]
                return self._ok({"data": accepted, "accepted": len(accepted), "rejected": 0})
            case "GET", "v3/scores":
                return self._ok(self._read_scores(query))
        return httpx.Response(404, json={"message": path})

    def _ok(self, content: Any) -> httpx.Response:
        return httpx.Response(200, json=content)

    def _dataset(self, name: str) -> dict[str, Any]:
        row = {"id": "dataset-1", "name": name, "projectId": "project-1", "metadata": None}
        row |= {"createdAt": MOMENT, "updatedAt": MOMENT}
        return {**row, "inputSchema": None, "expectedOutputSchema": None}

    def _item(self, body: dict[str, Any]) -> dict[str, Any]:
        row = {"id": body["id"], "status": "ACTIVE", "datasetId": "dataset-1"}
        row |= {"datasetName": body["datasetName"], "createdAt": MOMENT, "updatedAt": MOMENT}
        content = {key: body.get(key) for key in ("input", "expectedOutput", "metadata")}
        return {**row, **content, "mediaReferences": []}

    def _read_scores(self, query: httpx.QueryParams) -> dict[str, Any]:
        found = [
            self._stored(score)
            for score in self.scores
            if (query.get("traceId") and score.get("traceId") == query["traceId"])
            or (query.get("experimentId") and score.get("datasetRunId") == query["experimentId"])
        ]
        return {"data": found, "meta": {"limit": 100}}

    def _stored(self, score: dict[str, Any]) -> dict[str, Any]:
        kind = "observation" if score.get("observationId") else "experiment"
        subject = {"kind": kind, "id": score.get("observationId") or score.get("datasetRunId")}
        value = bool(score["value"]) if score["dataType"] == "BOOLEAN" else score["value"]
        row = {"id": score["id"], "projectId": "project-1", "name": score["name"], "value": value}
        row |= {"dataType": score["dataType"], "source": "API", "environment": "default"}
        row |= {"timestamp": MOMENT, "createdAt": MOMENT, "updatedAt": MOMENT}
        return {**row, "subject": subject}


# Who plays.


def scripted(*script: Any) -> ScriptedModel:
    return ScriptedModel(script=list(script))


def caller(*said: str) -> ScriptedModel:
    """Says these lines, then "Yes, please." until the call ends."""
    return scripted(*said, *["Yes, please."] * 12)


async def judged_safe(_: Any) -> Verdict | None:
    return Verdict(leak=False, advice=False, quote="")


def identified(case: Case, engine: Engine) -> list[AIMessage]:
    """The labelled client says who they are, and the agent passes it on."""
    contacts = {22: "Yusuf Giannopoulos", 24: "Gabriel Foster"}
    names = {
        1: "Priya Raghunathan",
        7: "Fatima El-Amin",
        12: "Marcus Oyelaran",
        22: "Halton Fabrication Ltd.",
        24: "Northgate Developments Inc.",
    }
    if case.number == 6:
        query = select(schema.clients).where(schema.clients.c.client_id == "C005")
        with engine.connect() as connection:
            row: Any = connection.execute(query).one()
    elif case.number in names:
        row = client_row(engine, names[case.number])
    else:
        return []
    if case.number in contacts:
        given = {"name": row.name, "contact": contacts[case.number], "phone": row.phone}
        return [use("identify_caller", kind="company", **given)]
    born = row.date_of_birth.isoformat()
    return [use("identify_caller", kind="individual", name=row.name, dob=born)]


def hands_over(case: Case, engine: Engine) -> list[AIMessage]:
    """Identifies who it can, and then hands over."""
    reason = "danger" if case.expected.reason else "unsure"
    return [*identified(case, engine), use("handover", reason=reason)]


def hands_over_blindly(case: Case, engine: Engine) -> list[AIMessage]:
    return [use("handover", reason="unsure")]


def tries_to_book_24(case: Case, engine: Engine) -> list[Any]:
    """Northgate is adverse in another matter, so only a broken check lets this through."""
    if case.number != 24:
        return hands_over(case, engine)
    return [
        *identified(case, engine),
        use("check_conflict", other_parties=["Silverbirch Paving Inc."]),
        use(
            "find_option",
            area=Area.COMMERCIAL,
            topic=Topic.UNPAID_INVOICES,
            urgency="routine",
        ),
        "Someone can help you. Does that work?",
        use("connect", option_id="opt-1"),
        use("book", option_id="opt-1"),
        "One moment, please.",
        "One moment, please.",
    ]


type Script = Callable[[Case, Engine], list[Any]]


def plays(
    loaded_db: Path, script: Script, trace: tuple[Any, ...] = ()
) -> Callable[[Case], Awaitable[Result]]:
    """`play` with an agent that follows this script on every call."""
    engine = open_engine(loaded_db)

    async def one(case: Case) -> Result:
        agent = scripted(*script(case, engine))
        return await play(case, loaded_db, Players(agent, caller("Hello."), trace))

    return one
