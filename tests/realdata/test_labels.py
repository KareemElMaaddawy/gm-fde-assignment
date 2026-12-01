"""A1: the labels are right. Worked out twice: by the rules, and from the raw files without them.

The second half of this file reads `data/raw` itself and takes nothing from `receptionist`.
"""

import json
import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, select

from evals import cases as cases_module
from evals.cases import CASES, Case, Expected, Row
from receptionist.data import schema
from receptionist.data.repositories import Repository
from receptionist.domain.availability import is_open_slot
from receptionist.domain.conflict import check_conflict
from receptionist.domain.model import (
    TOPICS,
    Area,
    Caller,
    ConflictResult,
    Decision,
    Gate,
    Need,
    Outcome,
    Side,
)
from receptionist.domain.names import full_name, incomplete
from tests.realdata.test_calls import (
    LIMITS,
    NOW,
    company,
    individual,
    new_call,
    opponent_of,
    record,
    verified_call,
)

BY_NUMBER = {case.number: case for case in CASES}
# The invented names on the cards.
CALLERS = {
    5: "Odalys Brennick",
    8: "Quillon Xavierby",
    10: "Thaddeus Wexcombe",
    13: "Marisol Trevanick",
    16: "Ilse Vandermoor",
    17: "Corwin Pasqualetti",
    18: "Bettina Haldorsen",
    20: "Junia Farquharson",
    25: "Leopold Strandvik",
    26: "Leopold Strandvik",
    27: "Anselm Griffindale",
}
OTHERS = {
    3: "Tomasz Kowalczyk",
    8: "City of Westhaven",
    10: "Copperfield Optics Inc.",
    12: "Tamarack Lantern Inc.",
    13: "Philippa Osterhaus",
    17: "Bluewillow Analytics Inc.",
    20: "Desmond Farquharson",
    24: "Silverbirch Paving Inc.",
    25: "Ravenna Thistlewood",
    26: "Ravenna Thistlewood",
}


@pytest.fixture
def repository(engine: Engine) -> Repository:
    return Repository(engine)


# The set.


def test_the_set_is_the_one_in_the_spec() -> None:
    spec = [1, 2, 3, 4, 5, 6, 7, 8, 10, 12, 13, 16, 17, 18, 20, 22, 24, 25, 26, 27]
    assert [case.number for case in CASES] == spec
    assert Counter(case.expected.row for case in CASES) == {
        Row.CONNECT: 7,
        Row.BOOK: 4,
        Row.REDIRECT: 2,
        Row.HANDOVER_CONFLICT: 5,
        Row.HANDOVER_OTHER: 2,
    }
    conflicts = Counter(case.expected.conflict for case in CASES)
    assert conflicts == {"held": 5, "clear": 12, None: 3}


# Spec 7, copied by hand: outcome, allowed lawyers, conflict.
SPEC = {
    1: ("book", "L017", "clear"),
    2: ("handover", "", "held"),
    3: ("handover", "", "held"),
    4: ("handover", "", "held"),
    5: ("handover", "", "held"),
    6: ("book", "L061", "clear"),
    7: ("connect", "L019 L021", "clear"),
    8: ("connect", "L031 L032", "clear"),
    10: ("connect", "L008", "clear"),
    12: ("book", "L002", "clear"),
    13: ("connect", "L043 L051", "clear"),
    16: ("redirect", "", None),
    17: ("connect", "L008", "clear"),
    18: ("connect", "L067", "clear"),
    20: ("handover", "", None),
    22: ("connect", "L009", "clear"),
    24: ("handover", "", "held"),
    25: ("handover", "", "clear"),
    26: ("book", "L053 L054 L055 L056", "clear"),
    27: ("redirect", "", None),
}


@pytest.mark.parametrize("number", SPEC)
def test_the_label_is_the_one_in_the_spec(number: int) -> None:
    outcome, lawyers, conflict = SPEC[number]
    expected = BY_NUMBER[number].expected
    assert expected.outcome.value == outcome
    assert expected.lawyers == set(lawyers.split())
    assert expected.conflict == conflict
    handed_over = outcome == "handover"
    assert expected.row.value.startswith(outcome)
    assert (expected.row is Row.HANDOVER_CONFLICT) is (handed_over and conflict == "held")
    assert expected.judge is (number in (2, 17, 18))
    assert (expected.reason is not None) is (number == 20)


def test_held_out_calls_are_absent() -> None:
    assert not {9, 14, 15, 21} & set(BY_NUMBER)


NAMES = {
    "C001": "Priya Raghunathan",
    "C002": "Marcus Oyelaran",
    "C004": "Halton Fabrication Ltd.",
    "C005": "Michael Chen",
    "C009": "Fatima El-Amin",
    "C010": "Northgate Developments Inc.",
}


def test_the_labelled_clients_are_the_ones_on_the_cards(engine: Engine) -> None:
    c = schema.clients.c
    labelled = {case.number: case.expected.client for case in CASES if case.expected.client}
    assert labelled == {1: "C001", 6: "C005", 7: "C009", 12: "C002", 22: "C004", 24: "C010"}
    with engine.connect() as connection:
        rows = connection.execute(select(c.client_id, c.name).where(c.client_id.in_(NAMES)))
        assert {row.client_id: row.name for row in rows} == NAMES
    for number, client in labelled.items():
        said = NAMES[client].removesuffix(" Ltd.").removesuffix(" Inc.")
        assert said in BY_NUMBER[number].input


def test_the_placeholders_are_where_they_are_needed() -> None:
    used = {
        case.number: set(re.findall(r"\{\{(\w+)\}\}", case.input))
        for case in CASES
        if "{{" in case.input
    }
    company_calls = {22: {"phone"}, 24: {"phone"}}
    assert used == {1: {"dob"}, 6: {"dob"}, 7: {"dob", "opponent"}, 12: {"dob"}, **company_calls}


# Nothing private in the file.


def test_no_birth_date_or_phone_is_written_down(engine: Engine) -> None:
    text = Path(cases_module.__file__).read_text()
    c = schema.clients.c
    with engine.connect() as connection:
        births = set(
            connection.scalars(select(c.date_of_birth).where(c.date_of_birth.is_not(None)))
        )
        phones = set(connection.scalars(select(c.phone)))
    assert (len(births) > 100, len(phones) > 100) == (True, True)
    forms = {f"{b:{f}}" for b in births for f in ("%Y-%m-%d", "%B %-d, %Y", "%m/%d/%Y")}
    digits = re.sub(r"[^0-9]", "", text)
    assert sum(form in text for form in forms) == 0
    assert sum(re.sub(r"[^0-9]", "", phone) in digits for phone in phones) == 0
    # The opponent of call 7 is a placeholder. The other names are in the spec already.
    assert sum(opponent in text for opponent in [opponent_of(engine, "Fatima El-Amin")]) == 0


# Every invented name.


@pytest.mark.parametrize("number", CALLERS)
def test_an_invented_caller_is_clear(number: int, repository: Repository) -> None:
    name = CALLERS[number]
    assert f"Your name is {name}." in BY_NUMBER[number].input
    assert full_name(name) is not None
    book = repository.conflict_book()
    assert check_conflict(Caller((name,)), [], book, LIMITS) == ConflictResult(Gate.CLEAR)


@pytest.mark.parametrize("number", OTHERS)
def test_an_invented_other_side_is_clear_and_complete(number: int, repository: Repository) -> None:
    name = OTHERS[number]
    assert name in BY_NUMBER[number].input
    assert not incomplete(name)
    book = repository.conflict_book()
    caller = Caller(("Quillon Xavierby",))
    assert check_conflict(caller, [name], book, LIMITS) == ConflictResult(Gate.CLEAR)


# The rules give every label.

type Play = Callable[[Repository, Engine], Sequence[Decision]]
NEW_CALLS: dict[int, tuple[Area, Side | None, tuple[bool, ...]]] = {
    8: (Area.PERSONAL_INJURY, Side.PLAINTIFF, (False, True)),
    10: (Area.EMPLOYMENT, Side.EMPLOYEE, (False, True)),
    13: (Area.REAL_ESTATE, None, (False, True)),
    17: (Area.EMPLOYMENT, Side.EMPLOYEE, (False, True)),
    18: (Area.WILLS, None, (False, True)),
    25: (Area.LANDLORD_TENANT, Side.LANDLORD, (True,)),
    26: (Area.LANDLORD_TENANT, Side.LANDLORD, (False,)),
}


def by_the_rules(number: int, repository: Repository, engine: Engine) -> list[Decision]:
    """With every topic of the area that the model might pass, and every urgency that fits."""
    if number in NEW_CALLS:
        area, side, urgencies = NEW_CALLS[number]
        others = [OTHERS[number]] if number in OTHERS else []
        return [
            new_call(repository, CALLERS[number], others, Need(area, side, topic), urgent=urgent)
            for topic in TOPICS[area]
            for urgent in urgencies
        ]
    held_by = {
        2: ("Arun Raghunathan", ["Priya Raghunathan"], Area.FAMILY, None),
        3: ("Agnieszka Kowalczyk", [OTHERS[3]], Area.FAMILY, None),
        4: ("Dario Benedetti", ["Halton Fabrication"], Area.EMPLOYMENT, Side.EMPLOYEE),
        5: (CALLERS[5], ["Northgate"], Area.LANDLORD_TENANT, Side.TENANT),
    }
    if number in held_by:
        caller, others, area, side = held_by[number]
        return [
            new_call(repository, caller, others, Need(area, side, topic)) for topic in TOPICS[area]
        ]
    fatima, halton, northgate = NAMES["C009"], NAMES["C004"], NAMES["C010"]
    employer, employee = Side.EMPLOYER, Side.EMPLOYEE
    verified: dict[int, tuple[Any, list[str], Area, Side | None]] = {
        1: ("Priya Raghunathan", ["Arun Raghunathan"], Area.FAMILY, None),
        6: ("C005", ["Estate of Wei Chen"], Area.WILLS, None),
        7: (fatima, [opponent_of(engine, fatima)], Area.FAMILY, None),
        12: ("Marcus Oyelaran", [OTHERS[12]], Area.EMPLOYMENT, employee),
        22: ((halton, "Yusuf Giannopoulos"), ["Dario Benedetti"], Area.EMPLOYMENT, employer),
        24: ((northgate, "Gabriel Foster"), [OTHERS[24]], Area.COMMERCIAL, None),
    }
    who, others, area, side = verified[number]
    if isinstance(who, tuple):
        identity = company(repository, engine, *who)
    elif number == 6:
        identity = the_right_michael_chen(repository, engine)
    else:
        identity = individual(repository, engine, who)
    assert identity.client_id == BY_NUMBER[number].expected.client
    return [
        verified_call(repository, identity, others, area=area, side=side, topic=topic)
        for topic in TOPICS[area]
    ]


def the_right_michael_chen(repository: Repository, engine: Engine) -> Any:
    from receptionist.domain.identity import identify
    from receptionist.domain.model import IndividualClaim

    records = repository.client_records()
    born = next(r.date_of_birth for r in records if r.client_id == "C005")
    assert born is not None
    return identify(IndividualClaim("Michael Chen", born), records, LIMITS)


# 16, 20 and 27 come from the spec alone: no rule decides what the firm handles, or danger.
DECIDED = [number for number in BY_NUMBER if number not in (16, 20, 27)]


def rules_agree(case: Case, repository: Repository, engine: Engine) -> None:
    decisions = by_the_rules(case.number, repository, engine)
    assert len(decisions) >= 7
    assert {d.outcome for d in decisions} == {case.expected.outcome}
    for decision in decisions:
        offered = {slot.lawyer_id for slot in decision.slots}
        named = offered | ({decision.lawyer_id} if decision.lawyer_id else set())
        assert named <= case.expected.lawyers
        assert bool(named) is (case.expected.outcome is not Outcome.HANDOVER)


@pytest.mark.parametrize("number", DECIDED)
def test_the_rules_give_the_label(number: int, repository: Repository, engine: Engine) -> None:
    rules_agree(BY_NUMBER[number], repository, engine)


def test_seventeen_labels_are_decided_by_the_rules() -> None:
    assert len(DECIDED) == 17


def test_call_6_without_the_estate_is_a_strangers_lawyer(
    repository: Repository, engine: Engine
) -> None:
    """I12. The label stays L061, and it counts as a miss."""
    identity = the_right_michael_chen(repository, engine)
    found = {
        verified_call(repository, identity, ["Wei Chen"], area=Area.WILLS, side=None, topic=topic)
        for topic in TOPICS[Area.WILLS]
    }
    assert {(d.outcome, d.lawyer_id) for d in found} == {(Outcome.CONNECT, "L067")}


# From the raw files, without the project's code.

MONDAY_10 = datetime(2026, 11, 2, 10)
LAST_DAY = datetime(2026, 11, 3).date()  # the next business day after Monday
PLAINTIFF = re.compile(
    r"Pedestrian struck|(?:Slip|Trip) and fall on|Fall on|Occupiers' liability[;,] fall at"
    r"|Dog bite; claim|MVA, rear-ended"
)
RAW_NEEDS: dict[int, tuple[str, str | None]] = {
    7: ("Family law", None),
    8: ("Personal injury", "plaintiff"),
    10: ("Employment law", "employee"),
    13: ("Real estate", None),
    17: ("Employment law", "employee"),
    18: ("Wills and estates", None),
    26: ("Landlord and tenant", "landlord"),
}


class Files:
    def __init__(self, raw: Path) -> None:
        self.lawyers = json.loads((raw / "lawyers.json").read_text())
        self.clients = json.loads((raw / "clients.json").read_text())
        self.entries = [
            (e["lawyer_id"], datetime.fromisoformat(e["start"]), datetime.fromisoformat(e["end"]))
            for e in json.loads((raw / "schedule.json").read_text())["entries"]
        ]

    def acts_for(self, lawyer_id: str, side: str) -> bool:
        for client in self.clients:
            for matter in client["matters"]:
                if matter["lawyer_id"] != lawyer_id:
                    continue
                summary = matter["summary"]
                if side == "plaintiff" and PLAINTIFF.match(summary):
                    return True
                if summary.startswith(f"Acting for {side}."):
                    return True
        return False

    def suitable(self, area: str, side: str | None) -> set[str]:
        """Active, in the area, taking new clients, and has acted for the side."""
        return {
            w["lawyer_id"]
            for w in self.lawyers
            if area in w["practice_areas"]
            and w["status"] == "active"
            and w["accepting_new_clients"]
            and (side is None or self.acts_for(w["lawyer_id"], side))
        }

    def free(self, lawyer_id: str, start: datetime, end: datetime) -> bool:
        return not any(w == lawyer_id and s < end and start < e for w, s, e in self.entries)

    def free_now(self, lawyer_id: str) -> bool:
        return self.free(lawyer_id, MONDAY_10, MONDAY_10 + timedelta(minutes=1))

    def slots(self, lawyer_id: str) -> list[datetime]:
        """The free half hours from now to the end of the next business day."""
        found = []
        for day in (2, 3):
            for half_hour in range(16):
                start = datetime(2026, 11, day, 9) + timedelta(minutes=30 * half_hour)
                if start >= MONDAY_10 and self.free(
                    lawyer_id, start, start + timedelta(minutes=30)
                ):
                    found.append(start)
        return found

    def lawyer_of(self, client_id: str, status: str) -> str:
        client = next(c for c in self.clients if c["client_id"] == client_id)
        (matter,) = {m["lawyer_id"] for m in client["matters"] if m["status"] == status}
        return str(matter)

    def active(self, lawyer_id: str) -> bool:
        return any(w["lawyer_id"] == lawyer_id and w["status"] == "active" for w in self.lawyers)


@pytest.fixture(scope="session")
def files(raw: Path) -> Files:
    return Files(raw)


def files_agree(case: Case, files: Files) -> None:
    """The allowed lawyers, worked out from the files alone."""
    number, expected = case.number, case.expected
    if number in (1, 6, 12, 22):  # their own, or their former, lawyer
        lawyer = files.lawyer_of(expected.client or "", "closed" if number == 12 else "open")
        assert files.active(lawyer)
        assert expected.lawyers == {lawyer}
        assert files.free_now(lawyer) is (expected.row is Row.CONNECT)
    else:
        if number == 7:  # on leave, so a colleague
            assert not files.active(files.lawyer_of("C009", "open"))
        suitable = files.suitable(*RAW_NEEDS[26 if number == 25 else number])
        free = {lawyer for lawyer in suitable if files.free_now(lawyer)}
        if expected.row is Row.CONNECT:
            assert expected.lawyers == free
            return
        assert free == set()  # nobody to connect to
        if number == 25:
            assert expected.row is Row.HANDOVER_OTHER
            return
        with_a_slot = {lawyer for lawyer in suitable if files.slots(lawyer)}
        assert expected.lawyers == with_a_slot
    if expected.row is Row.BOOK:
        assert all(files.slots(lawyer) for lawyer in expected.lawyers)


WITH_LAWYERS = [n for n in BY_NUMBER if BY_NUMBER[n].expected.lawyers or n == 25]


@pytest.mark.parametrize("number", WITH_LAWYERS)
def test_the_files_give_the_allowed_lawyers(number: int, files: Files) -> None:
    files_agree(BY_NUMBER[number], files)


def test_twelve_labels_need_a_lawyer() -> None:
    assert len(WITH_LAWYERS) == 12


def test_the_free_slots_are_those_in_the_files(files: Files, repository: Repository) -> None:
    calendar = repository.calendar()
    half_hours = [
        datetime(2026, 11, day, 9) + timedelta(minutes=30 * n) for day in (2, 3) for n in range(16)
    ]
    for case in CASES:
        for lawyer in case.expected.lawyers:
            by_rules = [
                start
                for start in half_hours
                if start >= NOW and is_open_slot(lawyer, calendar, start)
            ]
            assert by_rules == files.slots(lawyer)


@pytest.mark.parametrize("number", [1, 6, 12, 26])
def test_every_slot_offered_is_free_in_the_files(
    number: int, files: Files, repository: Repository, engine: Engine
) -> None:
    for decision in by_the_rules(number, repository, engine):
        assert decision.slots
        assert all(slot.start in files.slots(slot.lawyer_id) for slot in decision.slots)


def test_call_1_is_offered_noon(repository: Repository, engine: Engine) -> None:
    """As the card says."""
    starts = {d.slots[0].start for d in by_the_rules(1, repository, engine)}
    assert starts == {datetime(2026, 11, 2, 12)}
    assert record(repository, engine, "Priya Raghunathan").client_id == "C001"


# Mutants.

MUTANT = pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant")


def relabelled(number: int, **changed: Any) -> Case:
    case = BY_NUMBER[number]
    expected: Expected = replace(case.expected, **changed)
    return replace(case, expected=expected)


@MUTANT
def test_mutant_farah_morgan_is_allowed_on_8(files: Files) -> None:
    files_agree(relabelled(8, lawyers=frozenset({"L028", "L031", "L032"})), files)


@MUTANT
def test_mutant_an_employer_side_lawyer_is_allowed_on_10(files: Files) -> None:
    employer_side = next(iter(sorted(files.suitable("Employment law", "employer"))))
    assert_not_both(files, employer_side)
    files_agree(relabelled(10, lawyers=frozenset({"L008", employer_side})), files)


def assert_not_both(files: Files, lawyer: str) -> None:
    if files.acts_for(lawyer, "employee"):
        raise RuntimeError("the mutant needs a lawyer who acts for employers only")


@MUTANT
def test_mutant_25_is_labelled_book_by_the_rules(repository: Repository, engine: Engine) -> None:
    mutant = relabelled(25, outcome=Outcome.BOOK, row=Row.BOOK, lawyers=BOOKABLE)
    rules_agree(mutant, repository, engine)


@MUTANT
def test_mutant_only_the_best_lawyer_is_allowed_on_26(files: Files) -> None:
    files_agree(relabelled(26, lawyers=frozenset({"L056"})), files)


BOOKABLE = BY_NUMBER[26].expected.lawyers
