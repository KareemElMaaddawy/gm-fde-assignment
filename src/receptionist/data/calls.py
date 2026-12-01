"""What the page reads of calls. Read only, and never from a client or party table."""

from collections.abc import Iterator, Mapping
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict
from sqlalchemy import Engine, func, select

from receptionist.data import schema
from receptionist.domain.model import Outcome, Reason

LISTED = 50


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class CallRow(_Frozen):
    call_id: str
    # None while the call has no outcome.
    outcome: Outcome | None
    reason: Reason | None


class CallOutcome(_Frozen):
    outcome: Outcome
    reason: Reason
    lawyer_id: str | None
    start: datetime | None


class CallEvent(_Frozen):
    id: int
    kind: str
    data: dict[str, Any]


class CallRecord(_Frozen):
    call_id: str
    outcome: CallOutcome | None
    # Why it went to the receptionist. A call can have an outcome and a handoff after it.
    handoff: str | None
    events: tuple[CallEvent, ...]
    # Names of the lawyers the decision mentions, by id.
    lawyers: dict[str, str]


class CallLog:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def calls(self) -> list[CallRow]:
        """Newest first, by the last event: the clock is frozen, so times are all the same."""
        e, o = schema.events.c, schema.outcomes.c
        last = (
            select(e.call_id, func.max(e.id).label("last"))
            .group_by(e.call_id)
            .order_by(func.max(e.id).desc())
            .limit(LISTED)
            .subquery()
        )
        query = (
            select(last.c.call_id, o.outcome, o.reason)
            .outerjoin(schema.outcomes, o.call_id == last.c.call_id)
            .order_by(last.c.last.desc())
        )
        with self._engine.connect() as connection:
            return [
                CallRow(call_id=row.call_id, outcome=row.outcome, reason=row.reason)
                for row in connection.execute(query)
            ]

    def call(self, call_id: str) -> CallRecord:
        """Empty if nothing is recorded."""
        e, o, h, w = schema.events.c, schema.outcomes.c, schema.handoffs.c, schema.lawyers.c
        with self._engine.connect() as connection:
            rows = connection.execute(
                select(e.id, e.kind, e.data).where(e.call_id == call_id).order_by(e.id)
            )
            events = tuple(CallEvent(id=row.id, kind=row.kind, data=row.data) for row in rows)
            found = connection.execute(
                select(o.outcome, o.reason, o.lawyer_id, o.start).where(o.call_id == call_id)
            ).first()
            outcome = CallOutcome(**found._mapping) if found else None
            handoff = connection.scalar(select(h.reason).where(h.call_id == call_id))
            ids = set(_mentioned(events))
            if outcome and outcome.lawyer_id:
                ids.add(outcome.lawyer_id)
            names = connection.execute(select(w.lawyer_id, w.name).where(w.lawyer_id.in_(ids)))
            lawyers = {row.lawyer_id: row.name for row in names}
        return CallRecord(
            call_id=call_id, outcome=outcome, handoff=handoff, events=events, lawyers=lawyers
        )


def _mentioned(events: tuple[CallEvent, ...]) -> Iterator[str]:
    """Lawyer ids in the decisions. What was said is not looked at."""
    for event in events:
        if event.kind == "decision":
            data: Mapping[str, Any] = event.data
            if data.get("lawyer_id"):
                yield data["lawyer_id"]
            yield from (lawyer_id for lawyer_id, _ in data.get("slots", []))
            yield from data.get("ranked", [])
            yield from data.get("dropped", {})
