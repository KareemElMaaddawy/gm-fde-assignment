"""A4: the conflict gate on every real name. Counts only: an assertion never shows a name."""

import string
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from sqlalchemy import Engine, select

from receptionist.data import schema
from receptionist.data.repositories import Repository
from receptionist.domain.conflict import check_conflict
from receptionist.domain.model import (
    Caller,
    ConflictBook,
    Gate,
    Limits,
    PartyKind,
    PartyRole,
    VerifiedClient,
)
from receptionist.domain.names import stored

# In nobody's file, so it never holds by itself.
INNOCENT = Caller(("Quillon Xavierby",))


@dataclass(frozen=True, repr=False)
class Names:
    adverse: list[tuple[str, PartyKind]]
    clients: list[tuple[str, PartyKind]]
    insurers: list[tuple[str, PartyKind]]

    @property
    def opponents(self) -> list[tuple[str, PartyKind]]:
        return [*self.clients, *self.insurers]

    @property
    def book(self) -> ConflictBook:
        return ConflictBook(
            tuple(stored(*n) for n in self.adverse), tuple(stored(*n) for n in self.opponents)
        )


@pytest.fixture
def real(engine: Engine) -> Names:
    parties = schema.parties

    def with_role(role: PartyRole) -> list[tuple[str, PartyKind]]:
        query = select(parties.c.name, parties.c.kind).where(parties.c.role == role).distinct()
        return [(name, kind) for name, kind in connection.execute(query)]

    with engine.connect() as connection:
        rows = connection.execute(select(schema.clients.c.name, schema.clients.c.kind))
        return Names(
            adverse=with_role(PartyRole.ADVERSE),
            clients=[(name, kind) for name, kind in rows],
            insurers=with_role(PartyRole.CLIENT),
        )


def test_the_repository_gives_the_rules_the_same_names(real: Names, engine: Engine) -> None:
    book = Repository(engine).conflict_book()
    assert set(book.adverse) == set(real.book.adverse)
    # Clients and insurers, and no `other` party in either list.
    assert set(book.clients) == set(real.book.clients)


def one_letter_errors(name: str) -> Iterator[str]:
    for i, letter in enumerate(name):
        if letter.isalpha():
            yield name[:i] + name[i + 1 :]
            for other in string.ascii_lowercase:
                if other != letter.lower():
                    yield name[:i] + other + name[i + 1 :]
    for i in range(len(name) + 1):
        for other in string.ascii_lowercase:
            yield name[:i] + other + name[i:]


def caller_held(name: str, book: ConflictBook, limits: Limits) -> bool:
    return check_conflict(Caller((name,)), [], book, limits).gate is Gate.HELD


def other_held(name: str, book: ConflictBook, limits: Limits) -> bool:
    return check_conflict(INNOCENT, [name], book, limits).gate is Gate.HELD


def missed_errors(real: Names, limits: Limits) -> tuple[int, int]:
    """Errors tried, and errors not held. Each name is compared with itself only, so another
    name on file can never hide a miss."""
    tried = missed = 0
    for name, kind in real.adverse:
        alone = ConflictBook((stored(name, kind),), ())
        for error in one_letter_errors(name):
            tried += 1
            missed += not caller_held(error, alone, limits)
    for name, kind in real.opponents:
        alone = ConflictBook((), (stored(name, kind),))
        for error in one_letter_errors(name):
            tried += 1
            missed += not other_held(error, alone, limits)
    return tried, missed


def test_every_name_is_held(real: Names) -> None:
    book, limits = real.book, Limits()
    assert (len(real.clients), len(real.insurers)) == (183, 7)
    assert not caller_held(INNOCENT.names[0], book, limits)
    missed = [not caller_held(name, book, limits) for name, _ in real.adverse]
    assert sum(missed) == 0
    missed = [not other_held(name, book, limits) for name, _ in real.opponents]
    assert sum(missed) == 0


def test_every_one_letter_error_is_held(real: Names) -> None:
    tried, missed = missed_errors(real, Limits())
    assert tried > 400_000
    assert missed == 0


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: people at 0.90")
def test_mutant_people_at_090(real: Names) -> None:
    assert missed_errors(real, Limits(person=0.90))[1] == 0


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: no two-letter rule")
def test_mutant_no_two_letter_rule(real: Names) -> None:
    assert missed_errors(real, Limits(short_word=0))[1] == 0


def test_exactly_four_verified_clients_are_held(real: Names) -> None:
    book = real.book
    held = [
        kind
        for name, kind in real.clients
        if check_conflict(VerifiedClient(stored(name, kind), ()), [], book, Limits()).gate
        is Gate.HELD
    ]
    assert (len(held), len(real.clients)) == (4, 183)
    # No individuals (spec 9).
    assert set(held) == {PartyKind.COMPANY}
