"""A bad file must fail without quoting a record, and must change nothing."""

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, func, insert, select

from receptionist import ingest
from receptionist.data import schema
from receptionist.data.load import LoadError, load
from receptionist.data.schema import open_engine

MATTER = {
    "matter_id": "M1",
    "lawyer_id": "L1",
    "opened": "2026-01-05",
    "closed": None,
    "status": "open",
    "parties": {"adverse": ["Hush Marlowe"], "other": []},
    "summary": "Separation from Hush Marlowe; parenting time contested.",
}
CLIENT = {
    "client_id": "C1",
    "type": "individual",
    "name": "Hush Quince",
    "date_of_birth": "1980-01-01",
    "phone": "416-555-0100",
    "matters": [MATTER],
}
LAWYER = {
    "lawyer_id": "L1",
    "name": "Hush Lawyer",
    "practice_areas": ["Family law"],
    "status": "active",
    "accepting_new_clients": True,
}
ENTRY = {"lawyer_id": "L1", "start": "2026-11-02T09:00:00", "end": "2026-11-02T10:00:00"}


def write(folder: Path, clients: object = None) -> Path:
    schedule = {"window": {"start": "2026-11-02", "end": "2026-11-13"}, "entries": [ENTRY]}
    (folder / "lawyers.json").write_text(json.dumps([LAWYER]))
    (folder / "clients.json").write_text(json.dumps(clients or [CLIENT]))
    (folder / "schedule.json").write_text(json.dumps(schedule))
    return folder


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    return open_engine(tmp_path / "test.db")


def test_loads(tmp_path: Path, engine: Engine) -> None:
    report = load(write(tmp_path), engine, reset=False)
    assert report.counts["parties"] == 1
    assert report.errors == 0


def test_no_area_is_reported_as_an_error(tmp_path: Path, engine: Engine) -> None:
    unknown = {**MATTER, "summary": "Something nobody has written before."}
    report = load(write(tmp_path, [{**CLIENT, "matters": [unknown]}]), engine, reset=False)
    assert report.no_area == ["M1"]
    assert report.errors == 1


@pytest.mark.parametrize(
    "client",
    [
        {**CLIENT, "date_of_birth": "Hush"},
        {**CLIENT, "matters": [{**MATTER, "status": "Hush"}]},
    ],
)
def test_bad_values_are_not_quoted(client: object, tmp_path: Path, engine: Engine) -> None:
    with pytest.raises(LoadError) as error:
        load(write(tmp_path, [client]), engine, reset=False)
    assert "Hush" not in str(error.value)


def test_a_database_error_quotes_nothing(tmp_path: Path, engine: Engine) -> None:
    # The same id twice fails on the insert that holds the names.
    with pytest.raises(Exception, match="UNIQUE") as error:
        load(write(tmp_path, [CLIENT, {**CLIENT, "matters": []}]), engine, reset=False)
    assert "Hush" not in str(error.value)


@pytest.mark.parametrize(("status", "active"), [("active", True), ("on_leave", False)])
def test_a_lawyer_on_leave_is_not_active(
    status: str, active: bool, tmp_path: Path, engine: Engine
) -> None:
    write(tmp_path)
    (tmp_path / "lawyers.json").write_text(json.dumps([{**LAWYER, "status": status}]))
    load(tmp_path, engine, reset=False)
    with engine.connect() as connection:
        assert connection.scalar(select(schema.lawyers.c.active)) is active


def test_missing_file_is_a_load_error(tmp_path: Path, engine: Engine) -> None:
    with pytest.raises(LoadError):
        load(tmp_path, engine, reset=False)


def test_a_failed_load_changes_nothing_and_quotes_nothing(tmp_path: Path, engine: Engine) -> None:
    load(write(tmp_path), engine, reset=False)
    # A matter that points at a lawyer who does not exist fails inside the database.
    orphan = {**CLIENT, "matters": [{**MATTER, "lawyer_id": "L9"}]}
    with pytest.raises(Exception, match="FOREIGN KEY") as error:
        load(write(tmp_path, [orphan]), engine, reset=True)
    assert "Hush" not in str(error.value)
    with engine.connect() as connection:
        assert connection.scalar(select(func.count()).select_from(schema.matters)) == 1


CALL_ROWS: dict[str, dict[str, Any]] = {
    "bookings": {"lawyer_id": "L1", "start": datetime(2026, 11, 2, 12)},
    "events": {"at": datetime(2026, 11, 2, 10), "kind": "said", "data": {}},
    "handoffs": {"at": datetime(2026, 11, 2, 10), "reason": "unsure"},
    "outcomes": {"at": datetime(2026, 11, 2, 10), "outcome": "redirect", "reason": "not_handled"},
}


@pytest.mark.parametrize("name", CALL_ROWS)
def test_ingest_refuses_without_reset_when_only_this_table_has_rows(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RECEPTIONIST_DATABASE", str(tmp_path / "ingest.db"))
    write(tmp_path)
    table = schema.metadata.tables[name]
    engine = open_engine(tmp_path / "ingest.db")

    def ingested(*args: str) -> tuple[int, int | None]:
        code = ingest.main(["--raw", str(tmp_path), *args])
        with engine.connect() as connection:
            return code, connection.scalar(select(func.count()).select_from(table))

    assert ingested() == (0, 0)
    with engine.begin() as connection:
        connection.execute(insert(table), {"call_id": "call", **CALL_ROWS[name]})
    assert ingested() == (1, 1)
    assert ingested("--reset") == (0, 0)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: not a call table")
def test_mutant_outcomes_is_not_a_call_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kept = tuple(table for table in schema.CALL_TABLES if table.name != "outcomes")
    monkeypatch.setattr(schema, "CALL_TABLES", kept)
    test_ingest_refuses_without_reset_when_only_this_table_has_rows(
        "outcomes", tmp_path, monkeypatch
    )


def test_ingest_fails_when_a_matter_has_no_area(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RECEPTIONIST_DATABASE", str(tmp_path / "ingest.db"))
    unknown = {**MATTER, "summary": "Something nobody has written before."}
    write(tmp_path, [{**CLIENT, "matters": [unknown]}])
    assert ingest.main(["--raw", str(tmp_path)]) == 1
