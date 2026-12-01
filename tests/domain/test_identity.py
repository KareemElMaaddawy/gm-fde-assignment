"""Spec 5, identify. All people and companies are invented."""

from dataclasses import replace
from datetime import date

import pytest

from receptionist.domain import identity
from receptionist.domain.identity import identify, identity_failed
from receptionist.domain.model import (
    Claim,
    ClientRecord,
    CompanyClaim,
    Identity,
    IndividualClaim,
    Limits,
    Match,
    NewClaim,
    PartyKind,
)
from receptionist.domain.names import stored

BORN = date(1980, 4, 17)
PHONE = "416-555-0142"


def person(client_id: str, name: str, born: date = BORN) -> ClientRecord:
    return ClientRecord(client_id, stored(name, PartyKind.PERSON), "416-555-0100", born)


def company(client_id: str, name: str, contact: str, phone: str = PHONE) -> ClientRecord:
    return ClientRecord(
        client_id,
        stored(name, PartyKind.COMPANY),
        phone,
        contact=stored(contact, PartyKind.PERSON),
    )


CLIENTS = [
    person("C1", "Zoe Marlowe"),
    person("C2", "Adam Quince", date(1975, 1, 2)),
    person("C3", "Adam Quince", date(1991, 9, 30)),
    company("C4", "Acme Foods Inc.", "Nina Osgood"),
]


def result(claim: Claim, clients: list[ClientRecord] = CLIENTS) -> tuple[Match, str | None]:
    found = identify(claim, clients, Limits())
    return found.match, found.client_id


@pytest.mark.parametrize(
    "name", ["Zoe Marlowe", "Mrs. Zoe Marlowe", "zoe marlow", "Zoe Anne Marlowe", "Marlowe, Zoe"]
)
def test_matched(name: str) -> None:
    assert result(IndividualClaim(name, BORN)) == (Match.MATCHED, "C1")


@pytest.mark.parametrize(
    "born", [date(1980, 4, 18), date(1980, 4, 7), date(1980, 5, 17), date(1981, 4, 17)]
)
def test_one_wrong_digit_in_the_date_of_birth_is_none(born: date) -> None:
    assert result(IndividualClaim("Zoe Marlowe", born)) == (Match.NONE, None)


@pytest.mark.parametrize("name", ["Priya Raghunathan", "Zoe", "Mrs. Marlowe", "Z. Marlowe", ""])
def test_a_name_that_is_not_close_or_not_full_is_none(name: str) -> None:
    assert result(IndividualClaim(name, BORN)) == (Match.NONE, None)


def test_the_date_of_birth_tells_two_people_with_one_name_apart() -> None:
    assert result(IndividualClaim("Adam Quince", date(1991, 9, 30))) == (Match.MATCHED, "C3")
    assert result(IndividualClaim("Adam Quince", date(1975, 1, 2))) == (Match.MATCHED, "C2")


def test_two_people_who_both_match_are_ambiguous() -> None:
    twins = [person("C5", "Jana Holt"), person("C6", "Jane Holt")]
    assert result(IndividualClaim("Jane Holt", BORN), twins) == (Match.AMBIGUOUS, None)


COMPANY = CompanyClaim("Acme Foods", "Nina Osgood", PHONE)


@pytest.mark.parametrize("phone", [PHONE, "(416) 555 0142", "+1 416 555 0142", "4165550142"])
def test_company_matched(phone: str) -> None:
    assert result(replace(COMPANY, phone=phone)) == (Match.MATCHED, "C4")


@pytest.mark.parametrize(
    "claim",
    [
        replace(COMPANY, phone="416-555-0143"),
        replace(COMPANY, phone="555-0142"),
        replace(COMPANY, phone=""),
        replace(COMPANY, contact="Adam Quince"),
        replace(COMPANY, contact="Nina"),
        replace(COMPANY, name="Acme"),  # a partial name
        replace(COMPANY, name="Bolt Plumbing"),
    ],
)
def test_company_none(claim: CompanyClaim) -> None:
    assert result(claim) == (Match.NONE, None)


def test_company_ambiguous() -> None:
    twins = [*CLIENTS, company("C7", "Acme Foods Ltd.", "Nina Osgood")]
    assert result(COMPANY, twins) == (Match.AMBIGUOUS, None)


def test_a_company_client_is_not_matched_as_a_person() -> None:
    odd = [replace(CLIENTS[3], date_of_birth=BORN)]
    assert result(IndividualClaim("Acme Foods", BORN), odd) == (Match.NONE, None)


def test_new_is_always_none_and_never_a_failed_try() -> None:
    assert identify(NewClaim("Zoe Marlowe"), CLIENTS, Limits()) == Identity(Match.NONE)
    assert not identity_failed([identify(NewClaim("Zoe Marlowe"), CLIENTS, Limits())] * 5)


def test_two_failed_tries_and_no_fewer() -> None:
    wrong = identify(IndividualClaim("Zoe Marlowe", date(1980, 4, 18)), CLIENTS, Limits())
    right = identify(IndividualClaim("Zoe Marlowe", BORN), CLIENTS, Limits())
    assert not identity_failed([])
    assert not identity_failed([wrong])
    assert not identity_failed([wrong, right])
    assert identity_failed([wrong, wrong])


def test_ambiguous_is_a_failed_try() -> None:
    twins = [person("C5", "Jana Holt"), person("C6", "Jane Holt")]
    both = identify(IndividualClaim("Jane Holt", BORN), twins, Limits())
    assert identity_failed([both, both])


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: name alone matches")
def test_mutant_name_alone_matches(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        identity,
        "_individual",
        lambda claim, client, limits: identity._person(claim.name, client.name, limits),
    )
    test_one_wrong_digit_in_the_date_of_birth_is_none(date(1980, 4, 18))
