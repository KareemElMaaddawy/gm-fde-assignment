"""What the agent may reach: the data, the clock and the limits. Built once per process."""

from dataclasses import dataclass
from datetime import datetime

from receptionist.data.repositories import Repository
from receptionist.domain.model import Limits


@dataclass(frozen=True, slots=True)
class Firm:
    repository: Repository
    now: datetime
    limits: Limits
