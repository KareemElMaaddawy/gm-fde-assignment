"""What the agent may reach: the data, the clock and the limits. Built once per process."""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy import func, inspect, select

from receptionist.data import schema
from receptionist.data.repositories import Repository
from receptionist.data.schema import create_all, open_engine
from receptionist.domain.model import Limits
from receptionist.settings import RuleSettings


@dataclass(frozen=True, slots=True)
class Firm:
    repository: Repository
    now: datetime
    limits: Limits


class NotLoaded(Exception):
    """The database is missing, empty, or has no lawyers."""

    def __init__(self) -> None:
        super().__init__("No data. Run `python -m receptionist.ingest` first.")


def loaded(database: Path) -> bool:
    # Opening a missing file would create an empty one, which then looks like a database.
    if not database.is_file():
        return False
    engine = open_engine(database)
    try:
        if not inspect(engine).has_table(schema.lawyers.name):
            return False
        with engine.connect() as connection:
            return bool(connection.scalar(select(func.count()).select_from(schema.lawyers)))
    finally:
        engine.dispose()


def open_firm(rules: RuleSettings) -> Firm:
    if not loaded(rules.database):
        raise NotLoaded
    engine = open_engine(rules.database)
    create_all(engine)
    return Firm(Repository(engine), rules.now, rules.limits)
