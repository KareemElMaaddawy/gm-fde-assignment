"""A1: what the load produces from the real files. Ids and counts only, never a name."""

import json
import logging
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import Engine, func, insert, select

from receptionist import ingest
from receptionist.data import load as load_module
from receptionist.data import schema
from receptionist.data.classify import Classified, classify
from receptionist.data.load import LoadReport, load
from receptionist.data.schema import Source, open_engine
from receptionist.domain.model import Area, PartyRole, Side

# Emily Malik (L001) is an employment lawyer with three old real estate files (discovery 13).
OLD_REAL_ESTATE = ("M0013", "M0014", "M0015")
# Catherine Varga (L041) has commercial and insurer files.
VARGA = "L041"


def test_counts(loaded: tuple[Path, LoadReport]) -> None:
    report = loaded[1]
    assert report.counts == {
        "lawyers": 100,
        "clients": 183,
        "matters": 491,
        "parties": 564,
        "schedule_entries": 1755,
    }
    assert report.parties_by_role == {
        PartyRole.CLIENT: 28,
        PartyRole.ADVERSE: 344,
        PartyRole.OTHER: 192,
    }


def test_the_database_holds_what_the_report_says(
    loaded: tuple[Path, LoadReport], engine: Engine
) -> None:
    with engine.connect() as connection:
        for name, expected in loaded[1].counts.items():
            table = schema.metadata.tables[name]
            assert connection.scalar(select(func.count()).select_from(table)) == expected


def test_four_adverse_parties_come_only_from_a_summary(engine: Engine) -> None:
    parties = schema.parties
    found = select(parties.c.matter_id).where(
        parties.c.role == PartyRole.ADVERSE, parties.c.source == Source.SUMMARY
    )
    with engine.connect() as connection:
        assert sorted(connection.scalars(found)) == ["M0018", "M0019", "M0021", "M0022"]


def test_both_names_are_kept_where_the_field_and_the_summary_differ(engine: Engine) -> None:
    parties = schema.parties
    for matter in ("M0018", "M0019", "M0021", "M0022"):
        query = select(parties.c.source).where(
            parties.c.matter_id == matter, parties.c.role == PartyRole.ADVERSE
        )
        with engine.connect() as connection:
            assert set(connection.scalars(query)) == {Source.FIELD, Source.SUMMARY}


def test_every_matter_has_an_area_and_four_have_no_topic(
    loaded: tuple[Path, LoadReport],
) -> None:
    report = loaded[1]
    assert report.no_area == []
    assert report.no_side == []
    assert len(report.no_topic) == 4


def area_of(engine: Engine, matter: str) -> Area | None:
    matters = schema.matters
    with engine.connect() as connection:
        query = select(matters.c.area).where(matters.c.matter_id == matter)
        area: Area | None = connection.scalar(query)
        return area


def assert_old_files_are_real_estate(engine: Engine) -> None:
    assert [area_of(engine, matter) for matter in OLD_REAL_ESTATE] == [Area.REAL_ESTATE] * 3


def test_area_comes_from_the_summary(engine: Engine) -> None:
    assert_old_files_are_real_estate(engine)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: area from the lawyer")
def test_mutant_area_from_the_lawyer(
    raw: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    area_by_summary = {
        matter["summary"]: Area(lawyer["practice_areas"][0])
        for lawyer in json.loads((raw / "lawyers.json").read_text())
        for matter in lawyer["recent_matters"]
    }

    def from_lawyer(summary: str) -> Classified:
        read = classify(summary)
        return Classified(area_by_summary[summary], read.side, read.topic)

    monkeypatch.setattr(load_module, "classify", from_lawyer)
    mutant = open_engine(tmp_path / "mutant.db")
    load(raw, mutant, reset=False)
    assert_old_files_are_real_estate(mutant)


def assert_varga_is_never_plaintiff(engine: Engine) -> None:
    matters = schema.matters
    query = select(matters.c.side).where(matters.c.lawyer_id == VARGA)
    with engine.connect() as connection:
        sides = list(connection.scalars(query))
    assert set(sides) == {Side.INSURER, None}


def test_a_commercial_and_insurer_lawyer_has_no_plaintiff_files(engine: Engine) -> None:
    assert_varga_is_never_plaintiff(engine)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: not insurer, so plaintiff")
def test_mutant_not_insurer_so_plaintiff(
    raw: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def guess(summary: str) -> Classified:
        read = classify(summary)
        insurer = read.side is Side.INSURER
        return Classified(read.area, Side.INSURER if insurer else Side.PLAINTIFF, read.topic)

    monkeypatch.setattr(load_module, "classify", guess)
    mutant = open_engine(tmp_path / "mutant.db")
    load(raw, mutant, reset=False)
    assert_varga_is_never_plaintiff(mutant)


def run_ingest(monkeypatch: pytest.MonkeyPatch, database: Path, *args: str) -> int:
    monkeypatch.setenv("RECEPTIONIST_DATABASE", str(database))
    return ingest.main(args)


def test_ingest_prints_no_names(
    raw: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    assert run_ingest(monkeypatch, tmp_path / "new.db", "--raw", str(raw)) == 0
    captured = capsys.readouterr()
    printed = (captured.out + captured.err + caplog.text).lower()
    assert "clients: 183" in printed

    names = set()
    for client in json.loads((raw / "clients.json").read_text()):
        names |= {client["name"], client.get("contact_name") or client["name"], client["phone"]}
        for matter in client["matters"]:
            names |= {*matter["parties"]["adverse"], *matter["parties"]["other"]}
    for lawyer in json.loads((raw / "lawyers.json").read_text()):
        names.add(lawyer["name"])
    assert [name for name in names if name.lower() in printed] == []


CALL_ROWS = {
    "bookings": {"call_id": "call", "lawyer_id": "L002", "start": datetime(2026, 11, 2, 15, 30)},
    "events": {"call_id": "call", "at": datetime(2026, 11, 2, 10), "kind": "x", "data": {}},
    "handoffs": {"call_id": "call", "at": datetime(2026, 11, 2, 10), "reason": "x"},
}


@pytest.mark.parametrize("table", CALL_ROWS)
def test_ingest_refuses_without_reset_when_a_call_wrote_something(
    table: str,
    raw: Path,
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    written = schema.metadata.tables[table]
    with engine.begin() as connection:
        connection.execute(insert(written), CALL_ROWS[table])
    database = Path(str(engine.url.database))

    assert run_ingest(monkeypatch, database, "--raw", str(raw)) == 1
    assert "--reset" in capsys.readouterr().err
    with engine.connect() as connection:
        assert connection.scalar(select(func.count()).select_from(written)) == 1

    assert run_ingest(monkeypatch, database, "--raw", str(raw), "--reset") == 0
    with engine.connect() as connection:
        assert connection.scalar(select(func.count()).select_from(written)) == 0
        assert connection.scalar(select(func.count()).select_from(schema.clients)) == 183


def test_ingest_replaces_the_files_without_reset_when_no_call_wrote_anything(
    raw: Path, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = Path(str(engine.url.database))
    assert run_ingest(monkeypatch, database, "--raw", str(raw)) == 0
