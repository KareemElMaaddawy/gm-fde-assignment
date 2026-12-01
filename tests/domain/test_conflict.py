"""Spec 5, conflict. Every bullet has a case that fires and the nearest one that must not.

Halton Fabrication and Northgate Developments are already named in `docs/`. Everyone else here is
invented.
"""

from collections.abc import Sequence

import pytest

from receptionist.domain import conflict, names
from receptionist.domain.conflict import check_conflict, drop_own_company
from receptionist.domain.model import (
    Caller,
    ConflictBook,
    ConflictKind,
    Gate,
    Limits,
    PartyKind,
    VerifiedClient,
)
from receptionist.domain.names import stored

PERSON, COMPANY, PUBLIC = PartyKind.PERSON, PartyKind.COMPANY, PartyKind.PUBLIC_BODY

BOOK = ConflictBook(
    adverse=(
        stored("Zoe Marlowe", PERSON),
        stored("Maximilian Wetherby", PERSON),
        stored("Northgate Developments", COMPANY),
        stored("City of Westhaven", PUBLIC),
        stored("His Majesty the King", PUBLIC),
    ),
    clients=(
        stored("Nina Osgood", PERSON),
        stored("Halton Fabrication Ltd.", COMPANY),
        stored("Northgate Marine Limited", COMPANY),
        stored("City of Eastmoor Inc.", COMPANY),
        # A client party: an insurer.
        stored("Harwood", COMPANY),
        stored("TY Insurance", COMPANY),
    ),
)
INNOCENT = "Adam Quince"


def gate(
    caller: str | Sequence[str] | VerifiedClient = INNOCENT,
    others: Sequence[str] = (),
    book: ConflictBook = BOOK,
) -> Gate:
    if isinstance(caller, VerifiedClient):
        return check_conflict(caller, others, book, Limits()).gate
    given = (caller,) if isinstance(caller, str) else tuple(caller)
    return check_conflict(Caller(given), others, book, Limits()).gate


def held(*others: str) -> bool:
    return gate(INNOCENT, others) is Gate.HELD


# The caller is an adverse party.


@pytest.mark.parametrize(
    "caller",
    [
        "Zoe Marlowe",
        "Ms. Zoe Marlowe",
        "Zoe Marlow",  # close
        "Marlowe Zoe",
        "Zoe Anne Marlowe",  # a middle name never counts against a match
        "Zoé Marlowe",
        "Northgate Developments Inc.",
        "Northgate",  # partial
    ],
)
def test_adverse_caller_is_held(caller: str) -> None:
    assert gate(caller) is Gate.HELD


@pytest.mark.parametrize(
    "caller", [INNOCENT, "Anna Marlowe", "Zoe Hartwell", "Southgate Homes", "Nora Northcliffe"]
)
def test_nearest_caller_is_clear(caller: str) -> None:
    assert gate(caller) is Gate.CLEAR


def test_a_person_is_close_above_080_and_not_below() -> None:
    # The exact edge is in test_names.py.
    assert gate("Maximilian Weatherbee") is Gate.HELD
    assert gate("Max Weatherbee") is Gate.CLEAR


def test_any_of_the_callers_names_can_hold() -> None:
    assert gate([INNOCENT, "Northgate Developments"]) is Gate.HELD
    assert gate([INNOCENT, "Quince Bakery"]) is Gate.CLEAR


def test_a_client_is_not_held_for_being_a_client() -> None:
    # An unverified caller with a client's name is not adverse.
    assert gate("Nina Osgood") is Gate.CLEAR


# The other side is a client.


@pytest.mark.parametrize(
    "other",
    [
        "Nina Osgood",
        "Mrs. Nina Osgood",
        "Nina Osgod",
        "Nina Beatrice Osgood",
        "Halton Fabrication",
        "Halton Fabrication Incorporated",
        "The Halton Fabrication",
        "Halton",
        "Halten Fabricasion",
        "Haltonfabrication",
        "Harwood",  # an insurer
        "Harwood Insurance",
        "TX Insurance",  # two letters, one edit
        "T Y",
    ],
)
def test_client_as_the_other_side_is_held(other: str) -> None:
    assert held(other)


@pytest.mark.parametrize(
    "other",
    [
        "Nina Holloway",
        "Paul Osgood",
        "Hamilton Plumbing",
        "Fabrication",
        "ZX Insurance",
        "Zoe Marlowe",  # adverse on another matter: the same opponent is not a conflict
    ],
)
def test_nearest_other_side_is_clear(other: str) -> None:
    assert not held(other)


def test_north_gate_is_northgate() -> None:
    assert held("North Gate")
    assert not held("North Dale")


def test_one_of_several_others_is_enough() -> None:
    assert held("Paul Holloway", "Nina Osgood")
    assert not held("Paul Holloway", "Paul Osgood")


def test_nobody_on_the_other_side_is_clear() -> None:
    assert not held()


# Public bodies.


@pytest.mark.parametrize("name", ["City of Eastmoor", "the Crown", "His Majesty the King"])
def test_a_public_body_is_never_a_conflict_as_an_opponent(name: str) -> None:
    book = ConflictBook((), (stored(name, PUBLIC), stored("City of Eastmoor Inc.", COMPANY)))
    assert gate(INNOCENT, [name], book) is Gate.CLEAR


def test_a_company_called_city_of_x_is_not_a_public_body() -> None:
    assert held("City of Eastmoor Inc.")


def test_a_public_body_that_calls_is_still_checked() -> None:
    assert gate("City of Westhaven") is Gate.HELD


# Verified clients.


def client(name: str, *own: str, kind: PartyKind = PERSON) -> VerifiedClient:
    return VerifiedClient(stored(name, kind), tuple(stored(n, COMPANY) for n in own))


def test_a_verified_client_is_held_only_on_the_same_name() -> None:
    assert gate(client("Zoe Marlow")) is Gate.CLEAR
    assert gate("Zoe Marlow") is Gate.HELD
    assert gate(client("Zoe Marlowe")) is Gate.HELD
    assert gate(client("Northgate Developments Inc.", kind=COMPANY)) is Gate.HELD
    assert gate(client("Northgate Homes Inc.", kind=COMPANY)) is Gate.CLEAR


def test_a_verified_client_with_a_middle_name_is_the_same_name() -> None:
    assert gate(client("Zoe Anne Marlowe")) is Gate.HELD


def test_an_own_matter_party_is_held_only_on_the_same_name() -> None:
    # Close to the client Halton Fabrication, but it is the caller's own file.
    own = client(INNOCENT, "Halton Fabricating Ltd.")
    assert gate(own, ["Halton Fabricating"]) is Gate.CLEAR
    assert gate(client(INNOCENT), ["Halton Fabricating"]) is Gate.HELD


def test_an_own_matter_party_may_be_misheard() -> None:
    own = client(INNOCENT, "Halton Fabricating Ltd.")
    assert gate(own, ["Halten Fabricating"]) is Gate.CLEAR


def test_an_own_matter_party_with_a_clients_name_is_held() -> None:
    own = client(INNOCENT, "Halton Fabrication Inc.")
    assert gate(own, ["Halton Fabrication"]) is Gate.HELD
    # Also when it is the name on file, not the one said, that is the client's.
    assert gate(own, ["Halten Fabrication"]) is Gate.HELD


def test_saying_a_clients_exact_name_is_held_even_if_close_to_an_own_matter_party() -> None:
    own = client(INNOCENT, "Halton Fabricating Ltd.")
    assert gate(own, ["Halton Fabrication"]) is Gate.HELD


def test_a_client_naming_their_own_insurer_is_held() -> None:
    assert gate(client(INNOCENT, "Harwood"), ["Harwood"]) is Gate.HELD


def test_a_partial_own_matter_name_that_also_fits_another_client_is_held() -> None:
    own = client(INNOCENT, "Northgate Developments")
    assert gate(own, ["Northgate"]) is Gate.HELD
    assert gate(own, ["Northgate Developments"]) is Gate.CLEAR


def test_anyone_else_a_verified_client_names_is_checked_normally() -> None:
    own = client(INNOCENT, "Halton Fabricating Ltd.")
    assert gate(own, ["Nina Osgod"]) is Gate.HELD
    assert gate(own, ["Halton Fabricating", "Nina Osgod"]) is Gate.HELD
    assert gate(own, ["Nina Holloway"]) is Gate.CLEAR


# Fail closed, and what the trace says.


@pytest.mark.parametrize("caller", [(), ("",), ("Mr.",), (INNOCENT, " ")])
def test_a_caller_without_a_readable_name_is_held(caller: Sequence[str]) -> None:
    assert gate(caller) is Gate.HELD


@pytest.mark.parametrize("other", ["", "Mrs.", "..."])
def test_an_unreadable_other_side_is_held(other: str) -> None:
    assert held(other)
    assert gate(client(INNOCENT), [other]) is Gate.HELD


@pytest.mark.parametrize(
    ("caller", "others", "kind"),
    [
        ("Zoe Marlowe", [], ConflictKind.CALLER_IS_ADVERSE),
        ("Zoe Marlow", [], ConflictKind.NEAR_CALLER),
        (INNOCENT, ["Halton Fabrication"], ConflictKind.OTHER_IS_CLIENT),
        (INNOCENT, ["Halton"], ConflictKind.NEAR_OTHER),
        (INNOCENT, [""], ConflictKind.UNREADABLE),
        (INNOCENT, ["Paul Holloway"], None),
    ],
)
def test_kind(caller: str, others: list[str], kind: ConflictKind | None) -> None:
    assert check_conflict(Caller((caller,)), others, BOOK, Limits()).kind is kind


# Incomplete: never clear, and held wins.


@pytest.mark.parametrize(
    "other", ["Arun", "Mrs. Holloway", "my husband Paul Holloway", "Uber", "Inc."]
)
def test_an_incomplete_other_side_is_never_clear(other: str) -> None:
    assert gate(INNOCENT, [other]) is Gate.INCOMPLETE
    assert gate(client(INNOCENT), [other]) is Gate.INCOMPLETE
    assert gate(INNOCENT, ["Paul Holloway", other]) is Gate.INCOMPLETE
    assert gate(INNOCENT, [other, "Paul Holloway"]) is Gate.INCOMPLETE


@pytest.mark.parametrize("other", ["Arun Holloway", "Uber Inc.", "City of Eastmoor", "the Crown"])
def test_nearest_complete_other_side_is_clear(other: str) -> None:
    assert gate(INNOCENT, [other]) is Gate.CLEAR


@pytest.mark.parametrize(
    "others",
    [
        ["Northgate"],  # one word, but part of a client's name
        ["Halton"],
        ["Harwood"],
        ["Arun", "Nina Osgood"],
        ["Nina Osgood", "Arun"],
        ["the company", "Halton Fabrication"],
    ],
)
def test_held_wins_over_incomplete(others: list[str]) -> None:
    assert gate(INNOCENT, others) is Gate.HELD


def test_a_held_caller_wins_over_an_incomplete_other_side() -> None:
    assert gate("Zoe Marlowe", ["Arun"]) is Gate.HELD


def test_incomplete_has_no_kind() -> None:
    result = check_conflict(Caller((INNOCENT,)), ["Arun"], BOOK, Limits())
    assert result.kind is None


# The caller's own company, passed as the other side.

HALTON = client("Halton Fabrication Ltd.", kind=COMPANY)


@pytest.mark.parametrize(
    "own", ["Halton Fabrication", "The Halton Fabrication Inc.", "halton fabrication"]
)
def test_a_matched_companys_own_name_is_dropped(own: str) -> None:
    assert drop_own_company(HALTON, [own, "Paul Holloway"]) == ["Paul Holloway"]


@pytest.mark.parametrize("other", ["Halton", "Halten Fabrication", "Halton Fabrication Group", ""])
def test_part_of_it_or_a_near_name_is_kept(other: str) -> None:
    assert drop_own_company(HALTON, [other]) == [other]


def test_a_person_has_no_own_company() -> None:
    assert drop_own_company(client("Nina Osgood"), ["Nina Osgood"]) == ["Nina Osgood"]


# Mutants.


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: others never compared")
def test_mutant_caller_direction_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(conflict, "_others_conflict", lambda *_: None)
    test_client_as_the_other_side_is_held("Halton Fabrication")


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: caller never compared")
def test_mutant_other_direction_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(conflict, "_caller_conflict", lambda *_: None)
    test_adverse_caller_is_held("Zoe Marlowe")


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: middle name compared")
@pytest.mark.parametrize("name", ["Nina Beatrice Osgood"])
def test_mutant_middle_name_compared(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(names, "_first_and_last", lambda given: given)
    assert held(name)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: partial earns own matter")
def test_mutant_partial_name_earns_own_matter_treatment(monkeypatch: pytest.MonkeyPatch) -> None:
    def generous(other: str, caller: VerifiedClient, limits: Limits) -> list[names.StoredName]:
        return [p for p in caller.own_parties if names.close(other, p, limits, partial=True)]

    monkeypatch.setattr(conflict, "_on_file", generous)
    test_a_partial_own_matter_name_that_also_fits_another_client_is_held()


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: incomplete wins over held")
@pytest.mark.parametrize("others", [["Northgate"], ["Arun", "Nina Osgood"]])
def test_mutant_incomplete_wins_over_held(
    others: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    real = conflict._others_conflict
    monkeypatch.setattr(
        conflict,
        "_others_conflict",
        lambda caller, names_, *rest: (
            None if any(names.incomplete(n) for n in names_) else real(caller, names_, *rest)
        ),
    )
    test_held_wins_over_incomplete(others)
