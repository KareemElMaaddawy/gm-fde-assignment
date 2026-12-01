"""Topics belong to an area, and sides to the areas that have them."""

import pytest

from receptionist.data.classify import _RULES
from receptionist.domain import topics
from receptionist.domain.model import SIDES, TOPICS, Area, Side, Topic
from receptionist.domain.topics import mismatch


def test_the_topics_are_the_ones_the_patterns_find() -> None:
    found: dict[Area, set[Topic]] = {area: {Topic.OTHER} for area in Area}
    for rule in _RULES:
        found[rule.area].add(rule.topic)
    assert found == {area: set(topics_) for area, topics_ in TOPICS.items()}


def test_every_topic_but_other_has_one_area() -> None:
    for topic in set(Topic) - {Topic.OTHER}:
        assert sum(topic in topics_ for topics_ in TOPICS.values()) == 1


@pytest.mark.parametrize("area", Area)
def test_a_topic_of_the_area_fits(area: Area) -> None:
    side = next(iter(sorted(SIDES[area])), None) if area in SIDES else None
    for topic in TOPICS[area]:
        assert mismatch(area, side, topic) is None


@pytest.mark.parametrize(
    ("area", "side", "topic"),
    [
        (Area.FAMILY, None, Topic.DISMISSAL),
        (Area.EMPLOYMENT, Side.EMPLOYEE, Topic.DIVORCE),
        (Area.REAL_ESTATE, None, Topic.LEASE_DISPUTE),
        (Area.COMMERCIAL, None, Topic.LEASE_REVIEW),
        (Area.PERSONAL_INJURY, Side.PLAINTIFF, Topic.IMPAIRED_DRIVING),
    ],
)
def test_a_topic_of_another_area_is_refused(area: Area, side: Side | None, topic: Topic) -> None:
    assert mismatch(area, side, topic) == "topic"


@pytest.mark.parametrize("area", SIDES)
def test_an_area_with_sides_needs_one_of_its_own(area: Area) -> None:
    assert mismatch(area, None, Topic.OTHER) == "side"
    for side in Side:
        expected = None if side in SIDES[area] else "side"
        assert mismatch(area, side, Topic.OTHER) == expected


def test_an_area_without_sides_needs_none() -> None:
    assert mismatch(Area.FAMILY, None, Topic.DIVORCE) is None
    # Whatever side comes with it has no meaning there, so it is not a reason to ask again.
    assert mismatch(Area.FAMILY, Side.TENANT, Topic.DIVORCE) is None


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: topic not checked")
def test_mutant_topic_not_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(topics, "TOPICS", {area: frozenset(Topic) for area in Area})
    test_a_topic_of_another_area_is_refused(Area.FAMILY, None, Topic.DISMISSAL)
