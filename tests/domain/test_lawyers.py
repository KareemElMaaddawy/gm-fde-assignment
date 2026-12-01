"""A lawyer the caller asks for by name. All lawyers here are invented."""

import pytest

from receptionist.domain.lawyers import who
from receptionist.domain.model import Limits

NAMES = {
    "L1": "Rosalind Ferreira",
    "L2": "Tobias Ferreira",
    "L3": "Grace Holloway",
    "L4": "Mei Lo",
    "L5": "Tobias Vanterpool",
    "L6": "Anne-Marie O'Dell",
}


def fits(said: str) -> tuple[str, ...]:
    return who(said, NAMES, Limits())


@pytest.mark.parametrize(
    "said", ["", "Mr.", "the", "Nina Osgood", "Osgood", "somebody", "Grace Ferreira"]
)
def test_nobody(said: str) -> None:
    assert fits(said) == ()


@pytest.mark.parametrize(
    ("said", "lawyer"),
    [
        ("Holloway", "L3"),
        ("Ms. Holloway", "L3"),
        ("holloway", "L3"),
        ("Grace", "L3"),
        ("Rosalind", "L1"),
        ("Vanterpool", "L5"),
        ("Holoway", "L3"),  # misspelled
        ("Grace Holloway", "L3"),
        ("Dr. Grace Holloway", "L3"),
        ("Holloway, Grace", "L3"),
        ("Grace Jane Holloway", "L3"),
        ("Grase Holoway", "L3"),
        ("O'Dell", "L6"),
        ("Anne-Marie", "L6"),
    ],
)
def test_one(said: str, lawyer: str) -> None:
    assert fits(said) == (lawyer,)


@pytest.mark.parametrize(
    ("said", "lawyers"),
    [
        ("Ferreira", ("L1", "L2")),
        ("Mr. Ferreira", ("L1", "L2")),  # a title does not settle it
        ("Fereira", ("L1", "L2")),
        ("Tobias", ("L2", "L5")),
    ],
)
def test_two(said: str, lawyers: tuple[str, ...]) -> None:
    assert fits(said) == lawyers


def test_the_full_name_settles_it() -> None:
    assert fits("Tobias Ferreira") == ("L2",)
    assert fits("Rosalind Ferreira") == ("L1",)


def test_the_same_full_name_wins_over_one_that_is_only_close() -> None:
    near = {"L1": "Jana Holt", "L2": "Jane Holt"}
    assert who("Jane Holt", near, Limits()) == ("L2",)
    # Not the same as either, and close to both.
    assert who("Janna Holt", near, Limits()) == ("L1", "L2")


def test_a_short_name_is_not_close_to_everything() -> None:
    assert fits("Lo") == ("L4",)
    assert fits("Lu") == ()
