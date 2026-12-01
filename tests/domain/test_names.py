"""Spec 5, names. All names are invented."""

import pytest

from receptionist.domain import names
from receptionist.domain.model import Limits, PartyKind, PersonName
from receptionist.domain.names import (
    close,
    full_name,
    is_public_body,
    name_unclear,
    party_kind,
    same,
    stored,
    words,
)

LIMITS = Limits()
PERSON, COMPANY, PUBLIC = PartyKind.PERSON, PartyKind.COMPANY, PartyKind.PUBLIC_BODY


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Zoë  Marlowe", ("zoe", "marlowe")),
        ("Nina El-Amari", ("nina", "elamari")),
        ("Sean O'Dell", ("sean", "odell")),
        ("Sean O’Dell", ("sean", "odell")),
        ("Mr. John Smith", ("john", "smith")),
        ("The Acme Foods Inc.", ("acme", "foods")),
        ("Acme Foods Incorporated", ("acme", "foods")),
        ("Acme & Sons Ltd", ("acme", "and", "sons")),
        ("Limited Edition Prints", ("limited", "edition", "prints")),
        ("Łukasz Møller", ("lukasz", "moller")),
        ("Mr.", ()),
        ("", ()),
    ],
)
def test_words(name: str, expected: tuple[str, ...]) -> None:
    assert words(name) == expected


@pytest.mark.parametrize(
    "name", ["Priya", "Mrs. Raghunathan", "Priya R.", "P. Raghunathan", "Mr. J. Doe", "", "Dr."]
)
def test_not_a_full_name(name: str) -> None:
    assert full_name(name) is None


def test_full_names() -> None:
    assert full_name("Mrs. Priya Raghunathan") == PersonName("priya", "raghunathan")
    assert full_name("Priya Anne Raghunathan") == PersonName("priya", "raghunathan")
    assert full_name("Petra Ho") == PersonName("petra", "ho")


def test_one_unclear_attempt_does_not_hand_over_and_two_do() -> None:
    assert not name_unclear([])
    assert not name_unclear(["Priya"])
    assert name_unclear(["Priya", "Priya R."])
    assert not name_unclear(["Priya", "Priya Raghunathan"])
    # Two unclear attempts are final: a third cannot undo them.
    assert name_unclear(["Priya", "Priya R.", "Priya Raghunathan"])


def is_close(said: str, name: str, kind: PartyKind = COMPANY, *, partial: bool = True) -> bool:
    return close(said, stored(name, kind), LIMITS, partial=partial)


def test_person_at_the_threshold_and_just_below() -> None:
    assert is_close("Mel Vu", "Mei Vu", PERSON)  # 4 of 5 letters: exactly 0.80
    assert not is_close("Mel Vo", "Mei Vu", PERSON)


def test_person_in_either_order() -> None:
    assert is_close("Marlowe Zoe", "Zoe Marlowe", PERSON)
    assert not is_close("Marlowe Ann", "Zoe Marlowe", PERSON)


@pytest.mark.parametrize("said", ["Zoe Alexandra Marlowe", "Dr. Zoe Alexandra Marlowe"])
def test_middle_name_never_counts_against_a_match(said: str) -> None:
    assert is_close(said, "Zoe Marlowe", PERSON, partial=False)
    assert is_close("Zoe Marlowe", said, PERSON, partial=False)
    assert same(said, stored("Zoe Marlowe", PERSON))


def test_a_different_middle_name_is_not_a_different_person() -> None:
    assert is_close("Zoe Alexandra Marlowe", "Zoe Wilhelmina Marlowe", PERSON)


def test_whole_name_still_counts_with_three_words() -> None:
    # "mei lo" against "mai la" alone is 0.60. The whole names are well above 0.80.
    assert is_close("Mei Alexandra Lo", "Mai Alexandra La", PERSON)


@pytest.mark.parametrize(
    ("said", "name"),
    # One letter away from a longer list of titles and legal suffixes, which would drop the word.
    [("Madam Quince", "Adam Quince"), ("Petra Ltee", "Petra Lee"), ("Mei Lp", "Mei Lo")],
)
def test_an_error_that_looks_like_a_title_or_suffix_is_still_close(said: str, name: str) -> None:
    assert is_close(said, name, PERSON)


def test_people_have_no_partial_match() -> None:
    assert not is_close("Zoe", "Zoe Marlowe", PERSON)


@pytest.mark.parametrize(
    ("said", "name"),
    [
        ("Acme Foods", "Acme Foods Inc."),
        ("Akme Fods", "Acme Foods Inc."),  # each word above 0.66
        ("North gate Developments", "Northgate Developments"),  # joined
        ("Nort gate Developments", "Northgate Developments"),  # joined, and one letter short
        ("XY Insurance", "TY Insurance"),  # two letters, one edit
        ("TYX Insurance", "TY Insurance"),
    ],
)
def test_companies_close_without_a_partial_name(said: str, name: str) -> None:
    assert is_close(said, name, partial=False)


@pytest.mark.parametrize(
    ("said", "name"),
    [
        ("Acme Plumbing", "Acme Foods"),
        ("ZX Insurance", "TY Insurance"),  # two edits
        ("Bolt Foods", "Acme Foods"),
        ("Acme", "Acme Foods"),  # only a partial name
        ("North gate", "Northgate Developments"),
    ],
)
def test_companies_not_close_without_a_partial_name(said: str, name: str) -> None:
    assert not is_close(said, name, partial=False)


@pytest.mark.parametrize(
    ("said", "name"),
    [
        ("Northgate", "Northgate Developments Inc."),
        ("Nortgate", "Northgate Developments Inc."),
        ("North Gate", "Northgate Developments Inc."),
        ("North Gate Homes", "Northgate"),
        ("T Y", "TY Insurance"),
        ("Northgate Developments Group", "Northgate Developments"),
        ("Harwoud Insurance", "Harwood"),
    ],
)
def test_partial_names(said: str, name: str) -> None:
    assert is_close(said, name)
    assert not is_close(said, name, partial=False)


@pytest.mark.parametrize("said", ["Developments", "Southgate Homes", "North"])
def test_not_partial_names(said: str) -> None:
    assert not is_close(said, "Northgate Developments Inc.")


def test_nothing_is_close_to_no_name() -> None:
    assert not is_close("", "Northgate")
    assert not is_close("Mr.", "Zoe Marlowe", PERSON)


def test_same_ignores_suffix_title_case_and_spaces_only() -> None:
    acme = stored("Acme Foods Inc.", COMPANY)
    assert same("the acme foods LTD.", acme)
    assert not same("Acme Food", acme)
    # A middle word is only a middle name for a person.
    assert not same("Cedar Foods", stored("Cedar Hollow Foods", COMPANY))


@pytest.mark.parametrize(
    "name",
    [
        "the Crown",
        "Crown",
        "His Majesty the King",
        "Her Majesty the Queen",
        "City of Westhaven",
        "The City of Westhaven",
        "The Corporation of the City of Westhaven",
        "Town of Westhaven",
        "Regional Municipality of Westhaven",
        "Province of Ontario",
    ],
)
def test_public_bodies(name: str) -> None:
    assert is_public_body(name)


@pytest.mark.parametrize(
    "name",
    [
        "City of Westhaven Inc.",
        "Town of Westhaven Holdings Ltd.",
        "City of Westhaven Holdings LP",
        "City Plumbing",
        "City of",
        "Crown Foods",
        "Amy Crown",
        "King",
        "Friends of the City of Westhaven",
    ],
)
def test_not_public_bodies(name: str) -> None:
    assert not is_public_body(name)


def test_the_crown_is_one_party_under_every_alias() -> None:
    assert is_close("the Crown", "His Majesty the King", PUBLIC, partial=False)
    assert not is_close("Crown Foods", "His Majesty the King", PUBLIC)


ENDINGS = frozenset({"foods", "developments"})


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("Acme Widgets Ltd.", COMPANY),
        ("Northgate Developments", COMPANY),
        ("Union, Local 77", COMPANY),
        ("Zoe Marlowe", PERSON),
        ("Foods Marlowe", PERSON),
        ("City of Westhaven", PUBLIC),
        ("City of Westhaven Inc.", COMPANY),
    ],
)
def test_party_kind(name: str, kind: PartyKind) -> None:
    assert party_kind(name, ENDINGS) is kind


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: middle name compared")
def test_mutant_middle_name_compared(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(names, "_first_and_last", lambda name: name)
    test_middle_name_never_counts_against_a_match("Zoe Alexandra Marlowe")
