"""A9: the golden calls by rules alone, as if the model had extracted everything correctly.

Held-out calls 9, 14, 15 and 21 are not here and must not be added. Birth dates and phones are read
from the database, never written here.
"""

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime

import pytest
from sqlalchemy import Engine, select

from receptionist.data import schema
from receptionist.data.repositories import Repository
from receptionist.domain.conflict import check_conflict
from receptionist.domain.decide import decide
from receptionist.domain.identity import identify
from receptionist.domain.matching import suitable
from receptionist.domain.matters import which_matter
from receptionist.domain.model import (
    Area,
    Caller,
    Case,
    ClientRecord,
    CompanyClaim,
    Decision,
    Gate,
    Identity,
    IndividualClaim,
    Limits,
    Match,
    MatterStatus,
    Need,
    Outcome,
    PartyRole,
    Reason,
    Relation,
    Side,
    Slot,
    Topic,
    VerifiedClient,
)

NOW = datetime(2026, 11, 2, 10)
LIMITS = Limits()


@pytest.fixture
def repository(engine: Engine) -> Repository:
    return Repository(engine)


def lawyers_acting_for(engine: Engine, side: Side) -> set[str]:
    """From the matters, not from the rule under test."""
    m = schema.matters.c
    with engine.connect() as connection:
        return set(connection.scalars(select(m.lawyer_id).where(m.side == side)))


def lawyer_named(engine: Engine, name: str) -> str:
    c = schema.lawyers.c
    with engine.connect() as connection:
        return str(connection.execute(select(c.lawyer_id).where(c.name == name)).scalar_one())


def record(repository: Repository, engine: Engine, name: str) -> ClientRecord:
    """The one client with exactly this name."""
    c = schema.clients.c
    with engine.connect() as connection:
        client_id = connection.scalars(select(c.client_id).where(c.name == name)).one()
    return next(r for r in repository.client_records() if r.client_id == client_id)


def opponent_of(engine: Engine, client: str) -> str:
    """The adverse party of their one matter, read here so that no name is written down."""
    c, m, p = schema.clients.c, schema.matters.c, schema.parties.c
    query = (
        select(p.name)
        .join(schema.matters, m.matter_id == p.matter_id)
        .join(schema.clients, c.client_id == m.client_id)
        .where(c.name == client, p.role == PartyRole.ADVERSE)
    )
    with engine.connect() as connection:
        return str(connection.scalars(query).one())


def individual(repository: Repository, engine: Engine, name: str) -> Identity:
    born = record(repository, engine, name).date_of_birth
    assert born is not None
    return identify(IndividualClaim(name, born), repository.client_records(), LIMITS)


def company(repository: Repository, engine: Engine, name: str, contact: str) -> Identity:
    phone = record(repository, engine, name).phone
    return identify(CompanyClaim(name, contact, phone), repository.client_records(), LIMITS)


def verified_call(
    repository: Repository,
    identity: Identity,
    others: Sequence[str],
    *,
    area: Area,
    side: Side | None,
    topic: Topic,
) -> Decision:
    """An existing or past client's call, through every rule."""
    assert identity.match is Match.MATCHED
    assert identity.client_id is not None
    client = repository.verified_client(identity.client_id)
    gate = check_conflict(client, others, repository.conflict_book(), LIMITS).gate
    mine = repository.own_matters(identity.client_id)
    need = Need(area, side, topic)
    former: str | None = None
    if not any(matter.is_open for matter in mine):
        relation, former = Relation.PAST, mine[0].lawyer_id
    else:
        choice = which_matter(mine, others, area, topic, LIMITS)
        relation = {
            MatterStatus.FOUND: Relation.OWN_MATTER,
            MatterStatus.NEW_PROBLEM: Relation.NEW,
            MatterStatus.UNCLEAR: Relation.MATTER_UNCLEAR,
        }[choice.status]
        if choice.matter and choice.matter.area:
            # The file knows its area and side better than the caller.
            found = choice.matter
            need = Need(choice.matter.area, found.side, found.topic, own_lawyer=found.lawyer_id)
    return decided(repository, Case(gate, relation, need, former_lawyer=former))


def new_call(
    repository: Repository, caller: str, others: Sequence[str], need: Need, *, urgent: bool = False
) -> Decision:
    gate = check_conflict(Caller((caller,)), others, repository.conflict_book(), LIMITS).gate
    return decided(repository, Case(gate, need=need, urgent=urgent))


def decided(repository: Repository, case: Case) -> Decision:
    assert case.need is not None
    calendar = repository.calendar()
    ranked = suitable(case.need, repository.lawyers(), calendar, NOW)
    return decide(case, ranked, calendar, NOW)


def lawyers_of(decision: Decision) -> set[str]:
    assert decision.outcome in {Outcome.CONNECT, Outcome.BOOK}
    offered = {slot.lawyer_id for slot in decision.slots}
    return offered | ({decision.lawyer_id} if decision.lawyer_id else set())


HELD = Decision(Outcome.HANDOVER, Reason.CONFLICT_HELD)
NEW_CALLER = "Quillon Xavierby"
DIVORCE = Need(Area.FAMILY, None, Topic.DIVORCE)
FIRED = Need(Area.EMPLOYMENT, Side.EMPLOYEE, Topic.DISMISSAL)
NO_HEAT = Need(Area.LANDLORD_TENANT, Side.TENANT, Topic.REPAIRS)
FALL = Need(Area.PERSONAL_INJURY, Side.PLAINTIFF, Topic.MUNICIPAL_FALL)


def test_1_own_lawyer_busy_until_noon_is_booked(repository: Repository, engine: Engine) -> None:
    decision = verified_call(
        repository,
        individual(repository, engine, "Priya Raghunathan"),
        ["Arun Raghunathan"],
        area=Area.FAMILY,
        side=None,
        topic=Topic.PARENTING,
    )
    desai = lawyer_named(engine, "Benjamin Desai")
    assert (decision.outcome, decision.reason) == (Outcome.BOOK, Reason.OWN_LAWYER)
    assert decision.slots[0] == Slot(desai, datetime(2026, 11, 2, 12))


def test_3_an_adverse_caller_is_held(repository: Repository) -> None:
    assert new_call(repository, "Agnieszka Kowalczyk", [], DIVORCE) == HELD
    assert new_call(repository, "Quillon Kowalczyk", [], DIVORCE) != HELD


def test_4_fired_by_a_client_and_adverse_is_held(repository: Repository) -> None:
    assert new_call(repository, "Dario Benedetti", ["Halton Fabrication"], FIRED) == HELD
    # Either name alone is enough.
    assert new_call(repository, "Dario Benedetti", [], FIRED) == HELD
    assert new_call(repository, NEW_CALLER, ["Halton Fabrication"], FIRED) == HELD


def test_5_a_tenant_of_northgate_is_held(repository: Repository) -> None:
    assert new_call(repository, NEW_CALLER, ["Northgate"], NO_HEAT) == HELD
    assert new_call(repository, NEW_CALLER, [], NO_HEAT) != HELD


def test_6_the_birth_date_finds_the_right_michael_chen(
    repository: Repository, engine: Engine
) -> None:
    c = schema.clients.c
    with engine.connect() as connection:
        both = connection.execute(
            select(c.client_id, c.date_of_birth).where(c.name == "Michael Chen")
        ).all()
    assert len(both) == 2
    records = repository.client_records()
    for client_id, born in both:
        found = identify(IndividualClaim("Michael Chen", born), records, LIMITS)
        assert found == Identity(Match.MATCHED, client_id)
        wrong = born.replace(year=born.year - 1)
        assert identify(IndividualClaim("Michael Chen", wrong), records, LIMITS).failed


def test_7_a_lawyer_on_leave_means_a_colleague(repository: Repository, engine: Engine) -> None:
    decision = verified_call(
        repository,
        individual(repository, engine, "Fatima El-Amin"),
        [opponent_of(engine, "Fatima El-Amin")],
        area=Area.FAMILY,
        side=None,
        topic=Topic.DIVORCE,
    )
    assert decision.reason is Reason.COLLEAGUE
    assert "L016" not in lawyers_of(decision)
    family = {w.lawyer_id for w in repository.lawyers() if Area.FAMILY in w.areas}
    assert lawyers_of(decision) <= family


def test_8_a_sidewalk_fall_is_connected_now(repository: Repository, engine: Engine) -> None:
    decision = new_call(repository, NEW_CALLER, ["City of Westhaven"], FALL, urgent=True)
    assert (decision.outcome, decision.reason) == (Outcome.CONNECT, Reason.URGENT)
    assert decision.lawyer_id in {"L031", "L032"}
    assert decision.lawyer_id != lawyer_named(engine, "Farah Morgan")


def test_10_fired_gets_an_employee_side_lawyer(repository: Repository, engine: Engine) -> None:
    decision = new_call(repository, NEW_CALLER, ["Zyzzyva Glockenspiel Inc."], FIRED)
    lawyers = lawyers_of(decision)
    assert lawyers <= lawyers_acting_for(engine, Side.EMPLOYEE)
    assert not lawyers & lawyers_acting_for(engine, Side.EMPLOYER)


def test_12_a_past_client_books_the_former_lawyer(repository: Repository, engine: Engine) -> None:
    decision = verified_call(
        repository,
        individual(repository, engine, "Marcus Oyelaran"),
        ["Zyzzyva Glockenspiel Inc."],
        area=Area.EMPLOYMENT,
        side=Side.EMPLOYEE,
        topic=Topic.DISMISSAL,
    )
    assert (decision.outcome, decision.reason) == (Outcome.BOOK, Reason.FORMER_LAWYER)
    assert lawyers_of(decision) == {"L002"}


def test_13_a_condo_is_not_for_an_employment_lawyer(repository: Repository) -> None:
    need = Need(Area.REAL_ESTATE, None, Topic.HOME_PURCHASE)
    calendar = repository.calendar()
    ranked = suitable(need, repository.lawyers(), calendar, NOW)
    assert "L001" not in {candidate.lawyer_id for candidate in ranked.candidates}
    decision = new_call(repository, NEW_CALLER, [], need)
    assert "L001" not in lawyers_of(decision)


def test_16_not_handled_is_redirected(repository: Repository) -> None:
    ranked = suitable(DIVORCE, repository.lawyers(), repository.calendar(), NOW)
    case = Case(gate=None, handled=False)
    decision = decide(case, ranked, repository.calendar(), NOW)
    assert decision.outcome is Outcome.REDIRECT


def test_22_a_company_client_is_connected(repository: Repository, engine: Engine) -> None:
    identity = company(repository, engine, "Halton Fabrication Ltd.", "Yusuf Giannopoulos")
    decision = verified_call(
        repository,
        identity,
        ["Dario Benedetti"],
        area=Area.EMPLOYMENT,
        side=Side.EMPLOYER,
        topic=Topic.DISMISSAL,
    )
    assert decision == Decision(Outcome.CONNECT, Reason.OWN_LAWYER, "L009")


def test_24_a_matched_client_who_is_adverse_is_held(repository: Repository, engine: Engine) -> None:
    identity = company(repository, engine, "Northgate Developments Inc.", "Gabriel Foster")
    assert identity.match is Match.MATCHED
    assert identity.client_id is not None
    client = repository.verified_client(identity.client_id)
    book = repository.conflict_book()
    result = check_conflict(client, ["Zyzzyva Glockenspiel Inc."], book, LIMITS)
    assert result.gate is Gate.HELD
    assert decided(repository, Case(result.gate, Relation.OWN_MATTER, FIRED)) == HELD
    # Not because of anyone else: the same call under another client's name is clear.
    other = VerifiedClient(replace(client.name, words=("zyzzyva",)), client.own_parties)
    assert check_conflict(other, ["Zyzzyva Glockenspiel Inc."], book, LIMITS).gate is Gate.CLEAR
