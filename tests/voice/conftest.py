from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine

from tests.agent.firm import Talk, open_firm


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    opened = open_firm(tmp_path / "firm.db")
    yield opened
    opened.dispose()


@pytest.fixture
def talk(engine: Engine) -> Talk:
    return Talk(engine, call_id="call-1")
