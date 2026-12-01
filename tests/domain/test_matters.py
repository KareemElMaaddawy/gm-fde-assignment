"""Spec 5, which matter. Invented names."""

from dataclasses import replace
from datetime import date

import pytest

from receptionist.domain import matters as module
from receptionist.domain.matters import which_matter
from receptionist.domain.model import (
    Area,
    Limits,
    MatterStatus,
    OwnMatter,
    PartyKind,
    Side,
    StoredName,
    Topic,
)
from receptionist.domain.names import stored


def company(name: str) -> StoredName:
    return stored(name, PartyKind.COMPANY)


DISMISSAL = OwnMatter(
    lawyer_id="L1",
    area=Area.EMPLOYMENT,
    side=Side.EMPLOYEE,
    topic=Topic.DISMISSAL,
    is_open=True,
    opened=date(2026, 1, 5),
    parties=(company("Acme Foods Inc."),),
)
HOME = replace(
    DISMISSAL,
    lawyer_id="L2",
    area=Area.REAL_ESTATE,
    side=None,
    topic=Topic.HOME_PURCHASE,
    parties=(stored("Zoe Marlowe", PartyKind.PERSON),),
)
THEFT = replace(
    DISMISSAL,
    lawyer_id="L3",
    area=Area.CRIMINAL,
    side=None,
    topic=Topic.THEFT,
    parties=(stored("His Majesty the King", PartyKind.PUBLIC_BODY),),
)
# The same opponent as DISMISSAL, and the same area, with another lawyer.
OVERTIME = replace(DISMISSAL, lawyer_id="L4", topic=Topic.OVERTIME)
MINE = [DISMISSAL, HOME, THEFT]
BOTH = [*MINE, OVERTIME]


def ask(
    mine: list[OwnMatter],
    *named: str,
    area: Area | None = None,
    topic: Topic | None = None,
) -> tuple[MatterStatus, str | None]:
    choice = which_matter(mine, named, area, topic, Limits())
    return choice.status, choice.matter.lawyer_id if choice.matter else None


def found(lawyer: str) -> tuple[MatterStatus, str]:
    return MatterStatus.FOUND, lawyer


NEW = (MatterStatus.NEW_PROBLEM, None)
UNCLEAR = (MatterStatus.UNCLEAR, None)


@pytest.mark.parametrize("said", ["Acme Foods", "Acme Food", "Acme", "ac me"])
def test_the_party_settles_it(said: str) -> None:
    assert ask(MINE, said) == found("L1")


def test_the_crown_under_any_name() -> None:
    assert ask(MINE, "the Crown") == found("L3")


def test_one_of_several_named_is_enough() -> None:
    assert ask(MINE, "Paul Holloway", "Zoe Marlowe") == found("L2")


def test_an_unknown_party_is_a_new_problem() -> None:
    assert ask(MINE, "Bolt Plumbing", area=Area.EMPLOYMENT, topic=Topic.DISMISSAL) == NEW


def test_the_topic_settles_one_opponent_with_two_lawyers() -> None:
    assert ask(BOTH, "Acme", area=Area.EMPLOYMENT, topic=Topic.OVERTIME) == found("L4")
    assert ask(BOTH, "Acme", area=Area.EMPLOYMENT, topic=Topic.DISMISSAL) == found("L1")


def test_still_two_lawyers_is_unclear() -> None:
    assert ask(BOTH, "Acme") == UNCLEAR
    assert ask(BOTH, "Acme", area=Area.EMPLOYMENT) == UNCLEAR
    assert ask(BOTH, "Acme", area=Area.EMPLOYMENT, topic=Topic.REPRISAL) == UNCLEAR


def test_two_lawyers_and_an_area_neither_has_is_unclear() -> None:
    assert ask(BOTH, "Acme", area=Area.FAMILY) == UNCLEAR


def test_two_matters_with_one_lawyer_are_settled() -> None:
    second = replace(OVERTIME, lawyer_id="L1")
    choice = which_matter([DISMISSAL, second], ["Acme"], None, Topic.OVERTIME, Limits())
    assert choice.matter == second


def test_naming_nobody_goes_by_area_then_topic() -> None:
    assert ask(MINE, area=Area.REAL_ESTATE) == found("L2")
    assert ask(BOTH, area=Area.EMPLOYMENT) == UNCLEAR
    assert ask(BOTH, area=Area.EMPLOYMENT, topic=Topic.OVERTIME) == found("L4")
    assert ask(MINE, area=Area.FAMILY) == NEW


def test_naming_nobody_and_no_area_is_unclear() -> None:
    assert ask([HOME]) == UNCLEAR


def test_closed_matters_do_not_count() -> None:
    closed = replace(DISMISSAL, is_open=False)
    assert ask([closed, HOME], "Acme Foods") == NEW
    assert ask([closed, OVERTIME], "Acme Foods") == found("L4")
    assert ask([], area=Area.EMPLOYMENT) == NEW


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: topic ignored")
def test_mutant_topic_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "_on", lambda topic, still: still)
    test_the_topic_settles_one_opponent_with_two_lawyers()
