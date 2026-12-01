"""Tests on the real files. They skip without `data/raw`, and a skip counts as not run."""

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine

from receptionist.data.load import LoadReport, load
from receptionist.data.schema import open_engine

RAW = Path(__file__).parents[2] / "data" / "raw"


@pytest.fixture(scope="session")
def raw() -> Path:
    if not (RAW / "clients.json").exists():
        pytest.skip("needs data/raw, so this check was NOT run")
    return RAW


@pytest.fixture(scope="session")
def loaded(raw: Path, tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, LoadReport]:
    path = tmp_path_factory.mktemp("realdata") / "loaded.db"
    engine = open_engine(path)
    report = load(raw, engine, reset=False)
    engine.dispose()
    return path, report


@pytest.fixture
def engine(loaded: tuple[Path, LoadReport], tmp_path: Path) -> Iterator[Engine]:
    """A fresh copy of the loaded database."""
    copy = tmp_path / "copy.db"
    shutil.copy(loaded[0], copy)
    opened = open_engine(copy)
    yield opened
    opened.dispose()
