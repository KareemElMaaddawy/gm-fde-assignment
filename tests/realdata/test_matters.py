"""A5: which matter, on all 365 open matters. Counts only, never a name."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from sqlalchemy import Engine, select

from receptionist.data import schema
from receptionist.data.repositories import Repository
from receptionist.domain import matters as module
from receptionist.domain.matters import which_matter
from receptionist.domain.model import Limits, MatterStatus, OwnMatter, PartyKind, PartyRole

type Asked = tuple[OwnMatter, list[OwnMatter], str]


@pytest.fixture
def asked(engine: Engine) -> list[Asked]:
    """Every party of every open matter: the matter, all of that client's matters, the name."""
    m, p = schema.matters.c, schema.parties.c
    repository = Repository(engine)
    found: list[Asked] = []
    with engine.connect() as connection:
        clients = connection.scalars(select(schema.clients.c.client_id)).all()
        for client_id in clients:
            mine = repository.own_matters(client_id)
            # The same order `own_matters` uses.
            ids = connection.scalars(
                select(m.matter_id)
                .where(m.client_id == client_id)
                .order_by(m.opened.desc(), m.matter_id)
            ).all()
            for matter_id, matter in zip(ids, mine, strict=True):
                if not matter.is_open:
                    continue
                names = select(p.name).where(p.matter_id == matter_id, p.role != PartyRole.CLIENT)
                found += [(matter, mine, name) for name in connection.scalars(names)]
    return found


def wrong(asked: list[Asked], spoil: Callable[[str], str] = str) -> int:
    count = 0
    for matter, mine, name in asked:
        choice = which_matter(mine, [spoil(name)], matter.area, matter.topic, Limits())
        right = choice.status is MatterStatus.FOUND and choice.matter is not None
        count += not (right and choice.matter and choice.matter.lawyer_id == matter.lawyer_id)
    return count


def test_every_open_matter_is_found(asked: list[Asked]) -> None:
    assert len({id(matter) for matter, _, _ in asked}) == 365
    assert wrong(asked) == 0


def test_ninety_five_clients_have_several_lawyers(raw: Path, engine: Engine) -> None:
    """Guards the number above: without such clients it would prove nothing."""
    m = schema.matters.c
    lawyers: dict[str, set[str]] = {}
    with engine.connect() as connection:
        for client, lawyer in connection.execute(select(m.client_id, m.lawyer_id).where(m.is_open)):
            lawyers.setdefault(client, set()).add(lawyer)
    assert sum(len(several) > 1 for several in lawyers.values()) == 95
    assert len(json.loads((raw / "clients.json").read_text())) == 183


@pytest.mark.parametrize("unknown", ["Quillon Xavierby", "Zyzzyva Glockenspiel Inc."])
def test_an_unknown_party_is_a_new_problem(unknown: str, asked: list[Asked]) -> None:
    statuses = {
        which_matter(mine, [unknown], matter.area, matter.topic, Limits()).status
        for matter, mine, _ in asked
    }
    assert statuses == {MatterStatus.NEW_PROBLEM}


def test_every_open_matter_has_a_party_to_name(engine: Engine) -> None:
    m, p = schema.matters.c, schema.parties.c
    with engine.connect() as connection:
        named = select(p.matter_id).where(p.role != PartyRole.CLIENT)
        lonely = select(m.matter_id).where(m.is_open, m.matter_id.not_in(named))
        assert connection.scalars(lonely).all() == []
        kinds = set(connection.scalars(select(p.kind)))
    assert kinds == set(PartyKind)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: topic ignored")
def test_mutant_topic_ignored(asked: list[Asked], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "_on", lambda topic, still: still)
    assert wrong(asked) == 0
