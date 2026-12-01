"""A1: a name that cannot be checked, on every real name. Counts only: no assertion shows a name."""

from collections.abc import Callable

import pytest
from sqlalchemy import Engine, select

from receptionist.data import schema
from receptionist.data.repositories import Repository
from receptionist.domain import names
from receptionist.domain.conflict import check_conflict
from receptionist.domain.model import Caller, ConflictBook, Gate, Limits, PartyKind, PartyRole
from receptionist.domain.names import incomplete, words

INNOCENT = Caller(("Quillon Xavierby",))

type Form = Callable[[str], str]


def first(name: str) -> str:
    return name.split()[0]


def last(name: str) -> str:
    return name.split()[-1]


# What a caller may say about a person, and what the model may pass on.
PEOPLE: dict[str, Form] = {
    "first": first,
    "last": last,
    "mrs": lambda n: f"Mrs. {last(n)}",
    "mr": lambda n: f"Mr. {last(n)}",
    "initial last": lambda n: f"{first(n)[0]}. {last(n)}",
    "first initial": lambda n: f"{first(n)} {last(n)[0]}.",
    "my husband first": lambda n: f"my husband {first(n)}",
    "my husband full": lambda n: f"my husband {n}",
    "full my husband": lambda n: f"{n}, my husband",
    "ex-husband full": lambda n: f"ex-husband {n}",
    "my ex first": lambda n: f"my ex {first(n)}",
    "former boss last": lambda n: f"former boss {last(n)}",
    "landlord first": lambda n: f"landlord {first(n)}",
    "co-worker full": lambda n: f"co-worker {n}",
    "someone first": lambda n: f"someone {first(n)}",
    "the person last": lambda n: f"the person {last(n)}",
    "the other driver last": lambda n: f"the other driver {last(n)}",
}
COMPANIES: dict[str, Form] = {
    form: lambda n, form=form: form.format(word=first(n), name=n)  # type: ignore[misc]
    for form in [
        # The seven that were clear for 49 of 49 before this rule.
        "the company {word}",
        "{word} company",
        "{word} people",
        "{word} store",
        "the {word} firm",
        "{word} building",
        "{word} Company Inc.",
        "{word}",
        "{name}",
        "{word} Inc.",
        "a company {word}",
        "the people {word}",
        "{word} business",
        "my employer {word}",
        "my employer {name}",
        "my landlord {word}",
        "{word} office",
    ]
}


@pytest.fixture
def book(engine: Engine) -> ConflictBook:
    return Repository(engine).conflict_book()


def clients(engine: Engine, kind: PartyKind) -> list[str]:
    c = schema.clients.c
    with engine.connect() as connection:
        return list(connection.scalars(select(c.name).where(c.kind == kind)))


def gate(name: str, book: ConflictBook) -> Gate:
    return check_conflict(INNOCENT, [name], book, Limits()).gate


def passed(people: list[str], form: Form, book: ConflictBook) -> int:
    return sum(gate(form(name), book) is Gate.CLEAR for name in people)


@pytest.mark.parametrize("form", PEOPLE)
def test_every_person_in_every_form_is_held_or_incomplete(
    form: str, engine: Engine, book: ConflictBook
) -> None:
    people = clients(engine, PartyKind.PERSON)
    assert (len(people), passed(people, PEOPLE[form], book)) == (134, 0)


@pytest.mark.parametrize("form", COMPANIES)
def test_every_company_in_every_form_is_held_or_incomplete(
    form: str, engine: Engine, book: ConflictBook
) -> None:
    companies = clients(engine, PartyKind.COMPANY)
    assert (len(companies), passed(companies, COMPANIES[form], book)) == (49, 0)


def real_names(engine: Engine) -> set[str]:
    c, p = schema.clients.c, schema.parties.c
    with engine.connect() as connection:
        found = set(connection.scalars(select(c.name)))
        found |= set(connection.scalars(select(c.contact_name).where(c.contact_name.is_not(None))))
        return found | set(connection.scalars(select(p.name)))


def test_no_real_name_is_answered_incomplete(engine: Engine, book: ConflictBook) -> None:
    every = real_names(engine)
    assert (len(every), len({words(name) for name in every})) == (727, 707)
    looks = [name for name in every if incomplete(name)]
    assert len(looks) == 6
    assert sum(gate(name, book) is not Gate.HELD for name in looks) == 0


def test_a_client_naming_their_own_opponent_is_never_asked_again(
    engine: Engine, book: ConflictBook
) -> None:
    c, m, p = schema.clients.c, schema.matters.c, schema.parties.c
    query = (
        select(c.client_id, p.name)
        .join(schema.matters, m.client_id == c.client_id)
        .join(schema.parties, p.matter_id == m.matter_id)
        .where(p.role == PartyRole.ADVERSE)
        .distinct()
    )
    with engine.connect() as connection:
        pairs = connection.execute(query).all()
    repository = Repository(engine)
    asked = [
        check_conflict(repository.verified_client(client_id), [name], book, Limits()).gate
        is Gate.INCOMPLETE
        for client_id, name in pairs
    ]
    assert (len(pairs), sum(asked)) == (340, 0)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason='mutant: "not a full name" alone')
@pytest.mark.parametrize("form", ["my husband full", "someone first"])
def test_mutant_not_a_full_name_alone(
    form: str, engine: Engine, book: ConflictBook, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(names, "_RELATIONS", frozenset())
    monkeypatch.setattr(names, "_DESCRIBING", frozenset())
    test_every_person_in_every_form_is_held_or_incomplete(form, engine, book)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: describing words ignored")
@pytest.mark.parametrize("form", list(COMPANIES)[:7])
def test_mutant_describing_words_ignored(
    form: str, engine: Engine, book: ConflictBook, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(names, "_DESCRIBING", frozenset())
    test_every_company_in_every_form_is_held_or_incomplete(form, engine, book)
