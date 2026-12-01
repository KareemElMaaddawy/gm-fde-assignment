"""A6: a database that was never loaded is refused. Opening a missing file would create it."""

from pathlib import Path
from typing import Any

import pytest

from receptionist import cli
from receptionist.agent import firm as firm_module
from receptionist.agent.firm import NotLoaded, open_firm
from receptionist.data.schema import create_all, open_engine
from receptionist.settings import RuleSettings
from receptionist.voice import worker
from receptionist.web import app as web_app
from tests.agent import firm as invented


def rules(path: Path) -> RuleSettings:
    return RuleSettings(_env_file=None, database=path)  # type: ignore[call-arg]


def missing(path: Path) -> None:
    pass


def zero_bytes(path: Path) -> None:
    path.touch()


def tables_only(path: Path) -> None:
    engine = open_engine(path)
    create_all(engine)
    engine.dispose()


NOT_LOADED = [missing, zero_bytes, tables_only]


def refuses(path: Path) -> bool:
    try:
        open_firm(rules(path))
    except NotLoaded as error:
        return "receptionist.ingest" in str(error)
    return False


@pytest.mark.parametrize("make", NOT_LOADED)
def test_an_unloaded_database_is_refused(make: Any, tmp_path: Path) -> None:
    path = tmp_path / "firm.db"
    make(path)
    assert refuses(path)


def test_a_missing_database_stays_missing(tmp_path: Path) -> None:
    assert refuses(tmp_path / "firm.db")
    assert list(tmp_path.iterdir()) == []


def test_a_loaded_database_is_accepted(tmp_path: Path) -> None:
    path = tmp_path / "firm.db"
    invented.open_firm(path).dispose()
    firm = open_firm(rules(path))
    assert len(firm.repository.lawyer_names()) == len(invented.LAWYERS)
    assert firm.now == rules(path).now


# Each way in refuses, says what to run, and exits 1.


def start_cli() -> int:
    return cli.main()


def start_worker() -> int:
    return worker.main()


def start_web() -> int:
    return web_app.main()


@pytest.fixture
def nothing_starts(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What would have started, instead of a real server or a real call."""
    started: list[str] = []
    for key in ("OPENROUTER_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.setenv(key, "test")

    async def talk(*args: Any) -> None:
        started.append("cli")

    monkeypatch.setattr(cli, "talk", talk)
    monkeypatch.setattr(worker.cli, "run_app", lambda server: started.append("worker"))
    monkeypatch.setattr(web_app.uvicorn, "run", lambda *a, **k: started.append("web"))
    return started


@pytest.mark.parametrize("start", [start_cli, start_worker, start_web])
@pytest.mark.parametrize("make", NOT_LOADED)
def test_every_way_in_refuses_it(
    start: Any,
    make: Any,
    tmp_path: Path,
    nothing_starts: list[str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = tmp_path / "firm.db"
    make(path)
    monkeypatch.setenv("RECEPTIONIST_DATABASE", str(path))
    assert start() == 1
    assert "python -m receptionist.ingest" in capsys.readouterr().err
    assert nothing_starts == []
    assert path.exists() == (make is not missing)


@pytest.mark.parametrize("start", [start_cli, start_worker, start_web])
def test_every_way_in_accepts_a_loaded_one(
    start: Any, tmp_path: Path, nothing_starts: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "firm.db"
    invented.open_firm(path).dispose()
    monkeypatch.setenv("RECEPTIONIST_DATABASE", str(path))
    assert start() == 0
    assert len(nothing_starts) == 1


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: only `exists()`")
@pytest.mark.parametrize("make", [zero_bytes, tables_only])
def test_mutant_only_exists(make: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "firm.db"
    make(path)
    monkeypatch.setattr(firm_module, "loaded", Path.exists)
    assert refuses(path)
