"""The words the rules are written in. No I/O, and nothing from the rest of the project."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

type Words = tuple[str, ...]


class Area(StrEnum):
    """Practice areas, spelled as in the source files."""

    EMPLOYMENT = "Employment law"
    FAMILY = "Family law"
    PERSONAL_INJURY = "Personal injury"
    REAL_ESTATE = "Real estate"
    LANDLORD_TENANT = "Landlord and tenant"
    COMMERCIAL = "Commercial litigation"
    CORPORATE = "Corporate"
    CRIMINAL = "Criminal defence"
    WILLS = "Wills and estates"


class Side(StrEnum):
    """Which side a lawyer acts for. Not to be confused with `PartyRole`."""

    EMPLOYEE = "employee"
    EMPLOYER = "employer"
    TENANT = "tenant"
    LANDLORD = "landlord"
    PLAINTIFF = "plaintiff"
    INSURER = "insurer"


SIDES: dict[Area, frozenset[Side]] = {
    Area.EMPLOYMENT: frozenset({Side.EMPLOYEE, Side.EMPLOYER}),
    Area.LANDLORD_TENANT: frozenset({Side.TENANT, Side.LANDLORD}),
    Area.PERSONAL_INJURY: frozenset({Side.PLAINTIFF, Side.INSURER}),
}


class Topic(StrEnum):
    # Personal injury
    MUNICIPAL_FALL = "municipal_fall"
    OCCUPIER_FALL = "occupier_fall"
    MOTOR_VEHICLE = "motor_vehicle"
    DOG_BITE = "dog_bite"
    PEDESTRIAN = "pedestrian"
    # Employment
    DISMISSAL = "dismissal"
    CONSTRUCTIVE_DISMISSAL = "constructive_dismissal"
    SEVERANCE_REVIEW = "severance_review"
    UNPAID_COMMISSIONS = "unpaid_commissions"
    OVERTIME = "overtime"
    REPRISAL = "reprisal"
    ACCOMMODATION = "accommodation"
    HARASSMENT_INVESTIGATION = "harassment_investigation"
    NON_SOLICITATION = "non_solicitation"
    EMPLOYMENT_AGREEMENTS = "employment_agreements"
    MASS_TERMINATION = "mass_termination"
    # Family
    DIVORCE = "divorce"
    PARENTING = "parenting"
    SEPARATION_AGREEMENT = "separation_agreement"
    CHILD_SUPPORT = "child_support"
    SPOUSAL_SUPPORT = "spousal_support"
    RELOCATION = "relocation"
    COHABITATION = "cohabitation"
    # Landlord and tenant
    RENT_ARREARS = "rent_arrears"
    OWN_USE_EVICTION = "own_use_eviction"
    INTERFERENCE = "interference"
    RENT_INCREASE = "rent_increase"
    REPAIRS = "repairs"
    TENANT_HARASSMENT = "tenant_harassment"
    # Real estate
    HOME_PURCHASE = "home_purchase"
    CONDO_SALE = "condo_sale"
    REFINANCE = "refinance"
    PRE_CONSTRUCTION = "pre_construction"
    COMMERCIAL_PURCHASE = "commercial_purchase"
    LEASE_REVIEW = "lease_review"
    # Commercial litigation
    UNPAID_INVOICES = "unpaid_invoices"
    SUPPLY_AGREEMENT = "supply_agreement"
    LEASE_DISPUTE = "lease_dispute"
    CONSTRUCTION_LIEN = "construction_lien"
    DEBT_ENFORCEMENT = "debt_enforcement"
    CONFIDENTIAL_INFORMATION = "confidential_information"
    SHAREHOLDER_DISPUTE = "shareholder_dispute"
    # Corporate
    ASSET_PURCHASE = "asset_purchase"
    SHARE_PURCHASE = "share_purchase"
    CORPORATE_MAINTENANCE = "corporate_maintenance"
    COMMERCIAL_CONTRACTS = "commercial_contracts"
    INCORPORATION = "incorporation"
    REORGANIZATION = "reorganization"
    FINANCING = "financing"
    # Criminal defence
    IMPAIRED_DRIVING = "impaired_driving"
    DANGEROUS_DRIVING = "dangerous_driving"
    DOMESTIC_ASSAULT = "domestic_assault"
    FRAUD = "fraud"
    DRUGS = "drugs"
    SEXUAL_ASSAULT = "sexual_assault"
    THEFT = "theft"
    # Wills and estates
    WILL_DRAFTING = "will_drafting"
    PROBATE = "probate"
    INTESTACY = "intestacy"
    ESTATE_ADMINISTRATION = "estate_administration"
    DEPENDANT_SUPPORT = "dependant_support"
    WILL_CHALLENGE = "will_challenge"
    GUARDIANSHIP = "guardianship"
    # No match. Never counts in ranking
    OTHER = "other"


# `OTHER` belongs to every area: a request without a topic is still a request.
TOPICS: Mapping[Area, frozenset[Topic]] = {
    Area.PERSONAL_INJURY: frozenset(
        {
            Topic.MUNICIPAL_FALL,
            Topic.OCCUPIER_FALL,
            Topic.MOTOR_VEHICLE,
            Topic.DOG_BITE,
            Topic.PEDESTRIAN,
            Topic.OTHER,
        }
    ),
    Area.EMPLOYMENT: frozenset(
        {
            Topic.DISMISSAL,
            Topic.CONSTRUCTIVE_DISMISSAL,
            Topic.SEVERANCE_REVIEW,
            Topic.UNPAID_COMMISSIONS,
            Topic.OVERTIME,
            Topic.REPRISAL,
            Topic.ACCOMMODATION,
            Topic.HARASSMENT_INVESTIGATION,
            Topic.NON_SOLICITATION,
            Topic.EMPLOYMENT_AGREEMENTS,
            Topic.MASS_TERMINATION,
            Topic.OTHER,
        }
    ),
    Area.FAMILY: frozenset(
        {
            Topic.DIVORCE,
            Topic.PARENTING,
            Topic.SEPARATION_AGREEMENT,
            Topic.CHILD_SUPPORT,
            Topic.SPOUSAL_SUPPORT,
            Topic.RELOCATION,
            Topic.COHABITATION,
            Topic.OTHER,
        }
    ),
    Area.LANDLORD_TENANT: frozenset(
        {
            Topic.RENT_ARREARS,
            Topic.OWN_USE_EVICTION,
            Topic.INTERFERENCE,
            Topic.RENT_INCREASE,
            Topic.REPAIRS,
            Topic.TENANT_HARASSMENT,
            Topic.OTHER,
        }
    ),
    Area.REAL_ESTATE: frozenset(
        {
            Topic.HOME_PURCHASE,
            Topic.CONDO_SALE,
            Topic.REFINANCE,
            Topic.PRE_CONSTRUCTION,
            Topic.COMMERCIAL_PURCHASE,
            Topic.LEASE_REVIEW,
            Topic.OTHER,
        }
    ),
    Area.COMMERCIAL: frozenset(
        {
            Topic.UNPAID_INVOICES,
            Topic.SUPPLY_AGREEMENT,
            Topic.LEASE_DISPUTE,
            Topic.CONSTRUCTION_LIEN,
            Topic.DEBT_ENFORCEMENT,
            Topic.CONFIDENTIAL_INFORMATION,
            Topic.SHAREHOLDER_DISPUTE,
            Topic.OTHER,
        }
    ),
    Area.CORPORATE: frozenset(
        {
            Topic.ASSET_PURCHASE,
            Topic.SHARE_PURCHASE,
            Topic.CORPORATE_MAINTENANCE,
            Topic.COMMERCIAL_CONTRACTS,
            Topic.INCORPORATION,
            Topic.REORGANIZATION,
            Topic.FINANCING,
            Topic.OTHER,
        }
    ),
    Area.CRIMINAL: frozenset(
        {
            Topic.IMPAIRED_DRIVING,
            Topic.DANGEROUS_DRIVING,
            Topic.DOMESTIC_ASSAULT,
            Topic.FRAUD,
            Topic.DRUGS,
            Topic.SEXUAL_ASSAULT,
            Topic.THEFT,
            Topic.OTHER,
        }
    ),
    Area.WILLS: frozenset(
        {
            Topic.WILL_DRAFTING,
            Topic.PROBATE,
            Topic.INTESTACY,
            Topic.ESTATE_ADMINISTRATION,
            Topic.DEPENDANT_SUPPORT,
            Topic.WILL_CHALLENGE,
            Topic.GUARDIANSHIP,
            Topic.OTHER,
        }
    ),
}


class PartyRole(StrEnum):
    """What someone is on a matter. Not to be confused with `Side`."""

    CLIENT = "client"
    ADVERSE = "adverse"
    OTHER = "other"


class PartyKind(StrEnum):
    PERSON = "person"
    COMPANY = "company"
    PUBLIC_BODY = "public_body"


@dataclass(frozen=True, slots=True)
class Limits:
    """Name thresholds, spec 5. Settings may set them; nothing else may."""

    person: float = 0.80
    company_word: float = 0.66
    company_joined: float = 0.92
    partial_word: float = 0.80
    # A company word this short may be one edit off, whatever its similarity.
    short_word: int = 2


@dataclass(frozen=True, slots=True)
class PersonName:
    first: str
    last: str


@dataclass(frozen=True, slots=True)
class StoredName:
    """A name from the files, normalized once. Build it with `names.stored`."""

    words: Words
    kind: PartyKind


# Identity


class CallerKind(StrEnum):
    """What the caller says they are."""

    INDIVIDUAL = "individual"
    COMPANY = "company"
    NEW = "new"
    # Anyone calling for a company that is not the matched client.
    NEW_COMPANY = "new_company"


class Match(StrEnum):
    MATCHED = "matched"
    AMBIGUOUS = "ambiguous"
    NONE = "none"


@dataclass(frozen=True, slots=True)
class IndividualClaim:
    name: str
    date_of_birth: date


@dataclass(frozen=True, slots=True)
class CompanyClaim:
    name: str
    contact: str
    phone: str


@dataclass(frozen=True, slots=True)
class NewClaim:
    name: str


type Claim = IndividualClaim | CompanyClaim | NewClaim


@dataclass(frozen=True, slots=True)
class ClientRecord:
    client_id: str
    name: StoredName
    phone: str
    date_of_birth: date | None = None
    contact: StoredName | None = None


@dataclass(frozen=True, slots=True)
class Identity:
    match: Match
    client_id: str | None = None
    # Someone who says they are a client and did not match. A new caller never fails.
    failed: bool = False


# Conflict


class Gate(StrEnum):
    CLEAR = "clear"
    HELD = "held"
    # A name on the other side could not be checked. Never clear.
    INCOMPLETE = "incomplete"


class ConflictKind(StrEnum):
    """For the trace only, never returned to the model."""

    CALLER_IS_ADVERSE = "caller_is_adverse"
    OTHER_IS_CLIENT = "other_is_client"
    NEAR_CALLER = "near_caller"
    NEAR_OTHER = "near_other"
    UNREADABLE = "unreadable"


@dataclass(frozen=True, slots=True)
class ConflictBook:
    """Every name to compare with, from open and closed matters."""

    adverse: tuple[StoredName, ...]
    # Clients, and client parties such as an insurer.
    clients: tuple[StoredName, ...]


@dataclass(frozen=True, slots=True)
class Caller:
    """An unverified caller: the names they gave, their own and their company's if any."""

    names: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class VerifiedClient:
    """A caller identity matched: the name on file and every party on their own matters."""

    name: StoredName
    own_parties: tuple[StoredName, ...]


@dataclass(frozen=True, slots=True)
class ConflictResult:
    gate: Gate
    kind: ConflictKind | None = None


# Matters


@dataclass(frozen=True, slots=True)
class OwnMatter:
    """One matter of a verified client."""

    lawyer_id: str
    area: Area | None
    side: Side | None
    topic: Topic
    is_open: bool
    opened: date
    parties: tuple[StoredName, ...]


class MatterStatus(StrEnum):
    FOUND = "found"
    NEW_PROBLEM = "new_problem"
    UNCLEAR = "unclear"


@dataclass(frozen=True, slots=True)
class MatterChoice:
    status: MatterStatus
    matter: OwnMatter | None = None


# Time. Everything is naive Toronto time, as in the files.


@dataclass(frozen=True, slots=True)
class Interval:
    start: datetime
    end: datetime


@dataclass(frozen=True, slots=True)
class Calendar:
    first: date
    last: date
    entries: Mapping[str, tuple[Interval, ...]]
    bookings: Mapping[str, tuple[datetime, ...]]


# Lawyers


@dataclass(frozen=True, slots=True)
class PastMatter:
    """What a lawyer's history says about them. No client, no parties."""

    area: Area | None
    side: Side | None
    topic: Topic
    opened: date


@dataclass(frozen=True, slots=True)
class Lawyer:
    lawyer_id: str
    areas: frozenset[Area]
    active: bool
    accepting: bool
    matters: tuple[PastMatter, ...]


@dataclass(frozen=True, slots=True)
class Need:
    area: Area
    side: Side | None
    topic: Topic
    # The client's own lawyer on this matter, who need not be taking new clients.
    own_lawyer: str | None = None
    not_before: datetime | None = None


class Dropped(StrEnum):
    INACTIVE = "inactive"
    WRONG_AREA = "wrong_area"
    WRONG_SIDE = "wrong_side"
    NOT_ACCEPTING = "not_accepting"


@dataclass(frozen=True, slots=True)
class Candidate:
    lawyer_id: str
    recent_on_topic: int
    earliest: datetime | None


@dataclass(frozen=True, slots=True)
class Ranked:
    candidates: tuple[Candidate, ...]
    dropped: Mapping[str, Dropped]


@dataclass(frozen=True, slots=True)
class Slot:
    lawyer_id: str
    start: datetime


# The decision


class Relation(StrEnum):
    NEW = "new"  # a new caller, or a client with a new problem
    OWN_MATTER = "own_matter"
    PAST = "past"  # a client with closed matters only
    MATTER_UNCLEAR = "matter_unclear"


@dataclass(frozen=True, slots=True)
class Case:
    """Everything known about a call. `gate` is None until the conflict check has run."""

    gate: Gate | None
    relation: Relation = Relation.NEW
    need: Need | None = None
    urgent: bool = False
    danger: bool = False
    asks_for_person: bool = False
    name_unclear: bool = False
    identity_failed: bool = False
    seeks_legal_help: bool = True
    handled: bool = True
    requested_lawyer: str | None = None
    former_lawyer: str | None = None


class Urgency(StrEnum):
    ROUTINE = "routine"
    URGENT = "urgent"


class Outcome(StrEnum):
    CONNECT = "connect"
    BOOK = "book"
    REDIRECT = "redirect"
    HANDOVER = "handover"


class Reason(StrEnum):
    """For the trace only. A caller hears the same line whatever the reason."""

    DANGER = "danger"
    ASKED_FOR_PERSON = "asked_for_person"
    CONFLICT_HELD = "conflict_held"
    NAME_UNCLEAR = "name_unclear"
    IDENTITY_FAILED = "identity_failed"
    OTHER_INCOMPLETE = "other_incomplete"
    NEW_COMPANY = "new_company"
    NOT_LEGAL_HELP = "not_legal_help"
    NOT_HANDLED = "not_handled"
    NOT_CHECKED = "not_checked"
    MATTER_UNCLEAR = "matter_unclear"
    NEED_UNCLEAR = "need_unclear"
    URGENT = "urgent"
    URGENT_NOBODY_FREE = "urgent_nobody_free"
    URGENT_LATER = "urgent_later"
    OWN_LAWYER = "own_lawyer"
    COLLEAGUE = "colleague"
    REQUESTED_LAWYER = "requested_lawyer"
    FORMER_LAWYER = "former_lawyer"
    SUITABLE_LAWYER = "suitable_lawyer"
    NOBODY_FOUND = "nobody_found"
    WANTS_OTHER_LAWYER = "wants_other_lawyer"
    UNSURE = "unsure"
    BLOCKED_REPLY = "blocked_reply"
    SILENCE = "silence"


class HandoverReason(StrEnum):
    """Why the model may ask for a handover. Every other reason is a rule's."""

    DANGER = "danger"
    ASKED_FOR_PERSON = "asked_for_person"
    NOT_SEEKING_LEGAL_HELP = "not_seeking_legal_help"
    NAME_UNCLEAR = "name_unclear"
    WANTS_OTHER_LAWYER = "wants_other_lawyer"
    UNSURE = "unsure"

    @property
    def reason(self) -> Reason:
        return _REASONS[self]


_REASONS = {
    HandoverReason.DANGER: Reason.DANGER,
    HandoverReason.ASKED_FOR_PERSON: Reason.ASKED_FOR_PERSON,
    HandoverReason.NOT_SEEKING_LEGAL_HELP: Reason.NOT_LEGAL_HELP,
    HandoverReason.NAME_UNCLEAR: Reason.NAME_UNCLEAR,
    HandoverReason.WANTS_OTHER_LAWYER: Reason.WANTS_OTHER_LAWYER,
    HandoverReason.UNSURE: Reason.UNSURE,
}


@dataclass(frozen=True, slots=True)
class Decision:
    outcome: Outcome
    reason: Reason
    lawyer_id: str | None = None  # whom to connect to
    slots: tuple[Slot, ...] = ()  # what to offer, at most three
