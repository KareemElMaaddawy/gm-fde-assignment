"""What a reply may say. Pure: text in, kinds of leak out.

A reply may only hold a lawyer, a time, a date or a number that a tool returned or the caller said.
Everything is compared as what it means, never as text. Anything unsure is a leak: the cost is one
regenerated reply.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

from receptionist.agent.claims import is_claim
from receptionist.agent.facts import (
    DateKey,
    Facts,
    Mention,
    all_digits,
    dates_in_digits,
    day_keys,
    read_back_keys,
    said,
)
from receptionist.agent.names_said import Known, lawyer_leak, unknown_name_leak

__all__ = ["Allowed", "Facts", "Known", "Leak", "allowed_facts", "leaks", "said"]


class Leak(StrEnum):
    TIME = "a time"
    DATE = "a date"
    NUMBER = "a number"
    LAWYER = "a lawyer's name"
    NAME = "a name"
    ID = "an internal id"
    CLAIM = "a claim that the caller is booked, connected or transferred"


@dataclass(frozen=True, slots=True)
class Allowed:
    """What a tool returned or the caller said, so a reply may say it."""

    times: frozenset[int]
    dates: frozenset[DateKey]
    digits: str
    caller: tuple[str, ...]


def leaks(text: str, allowed: Allowed, known: Known, now: datetime) -> list[Leak]:
    facts = said(text, now)
    found: list[Leak] = []
    if any(not _time_allowed(mention, allowed.times) for mention in facts.times):
        found.append(Leak.TIME)
    if any(not _date_allowed(mention, allowed.dates) for mention in facts.dates):
        found.append(Leak.DATE)
    if any(not _number_allowed(number, allowed.digits) for number in facts.numbers):
        found.append(Leak.NUMBER)
    if lawyer_leak(text, allowed.caller, known):
        found.append(Leak.LAWYER)
    if unknown_name_leak(text, allowed.caller, known):
        found.append(Leak.NAME)
    if facts.ids:
        found.append(Leak.ID)
    if is_claim(text):
        found.append(Leak.CLAIM)
    return found


def allowed_facts(
    caller: Sequence[str], returned: Sequence[tuple[str, str | None]], now: datetime
) -> Allowed:
    """`caller` is what the caller said, message by message; `returned` is each lawyer and ISO
    start that `find_option` gave. Nothing else is a source."""
    times: set[int] = set()
    dates: set[DateKey] = set(day_keys(now.date(), now))  # today is always allowed
    digits = ""
    for text in caller:
        facts = said(text, now)
        for mention in facts.times:
            times |= mention.times
        for mention in facts.dates:
            for reading in mention.dates:
                dates |= read_back_keys(reading, now)
        digits += all_digits(text)
        for number in facts.numbers:
            for day in dates_in_digits(number):
                dates |= day_keys(day, now)
    for _, iso in returned:
        if iso:
            start = datetime.fromisoformat(iso)
            times.add(start.hour * 60 + start.minute)
            dates |= day_keys(start.date(), now)
    for key in dates:
        if isinstance(said_day := key[1], date):
            digits += f" {said_day:%m%d%Y} {said_day:%d%m%Y} {said_day:%Y%m%d} "
    return Allowed(frozenset(times), frozenset(dates), digits, tuple(caller))


def _time_allowed(mention: Mention, allowed: frozenset[int]) -> bool:
    return not mention.times.isdisjoint(allowed)


def _date_allowed(mention: Mention, allowed: frozenset[DateKey]) -> bool:
    return any(reading <= allowed for reading in mention.dates)


def _number_allowed(number: str, allowed: str) -> bool:
    local = number[1:] if len(number) == 11 and number.startswith("1") else number
    return local in allowed
