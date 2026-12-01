"""Area, side, topic and names, read from a matter's summary."""

import re
from dataclasses import dataclass

from receptionist.domain.model import SIDES, Area, Side, Topic


@dataclass(frozen=True, slots=True)
class Classified:
    area: Area | None
    side: Side | None
    topic: Topic


@dataclass(frozen=True, slots=True)
class _Rule:
    pattern: re.Pattern[str]
    area: Area
    topic: Topic
    # Set where the wording itself shows the side. Otherwise only a stated side counts.
    side: Side | None = None


def _rules(area: Area, *rows: tuple[str, Topic], side: Side | None = None) -> list[_Rule]:
    return [_Rule(re.compile(pattern), area, topic, side) for pattern, topic in rows]


# First match wins, against the summary after "Acting for ..." or "Insurer defence ...".
_RULES: list[_Rule] = [
    *_rules(
        Area.PERSONAL_INJURY,
        (r"Pedestrian struck", Topic.PEDESTRIAN),
        (r"(Slip|Trip) and fall on (municipal|uneven) sidewalk", Topic.MUNICIPAL_FALL),
        (r"Fall on (City|Town) of", Topic.MUNICIPAL_FALL),
        (r"Occupiers' liability[;,] fall at", Topic.OCCUPIER_FALL),
        (r"Trip and fall on .+ premises", Topic.OCCUPIER_FALL),
        (r"Dog bite; claim against", Topic.DOG_BITE),
        (r"MVA, rear-ended", Topic.MOTOR_VEHICLE),
        side=Side.PLAINTIFF,
    ),
    *_rules(
        Area.PERSONAL_INJURY,
        (r"Occupiers' liability, slip and fall by", Topic.OCCUPIER_FALL),
        (r"Dog bite claim by", Topic.DOG_BITE),
        (r"Defending MVA tort claim", Topic.MOTOR_VEHICLE),
        (r"LAT accident benefits", Topic.MOTOR_VEHICLE),
        (r"Product liability", Topic.OTHER),
    ),
    *_rules(
        Area.EMPLOYMENT,
        (r"Terminated without cause|Defending wrongful dismissal", Topic.DISMISSAL),
        (r"Constructive dismissal", Topic.CONSTRUCTIVE_DISMISSAL),
        (r"Review of termination package", Topic.SEVERANCE_REVIEW),
        (r"Unpaid commissions", Topic.UNPAID_COMMISSIONS),
        (r"Response to ESA claim .* unpaid overtime", Topic.OVERTIME),
        (r"Alleged reprisal", Topic.REPRISAL),
        (r"HRTO application", Topic.ACCOMMODATION),
        (r"Workplace investigation into harassment", Topic.HARASSMENT_INVESTIGATION),
        (r"Enforcement of non-solicitation", Topic.NON_SOLICITATION),
        (r"Drafted .*employment agreements", Topic.EMPLOYMENT_AGREEMENTS),
        (r"Mass termination", Topic.MASS_TERMINATION),
    ),
    *_rules(
        Area.LANDLORD_TENANT,
        (r"Bad-faith N12|N12 served", Topic.OWN_USE_EVICTION),
        (r"N4 served|Defending L1 arrears", Topic.RENT_ARREARS),
        (r"L2 application .* substantial interference", Topic.INTERFERENCE),
        (r"Above-guideline rent increase|Rent increase above guideline", Topic.RENT_INCREASE),
        (r"T6 maintenance", Topic.REPAIRS),
        (r"T2 application .* harassment", Topic.TENANT_HARASSMENT),
    ),
    *_rules(
        Area.FAMILY,
        (r"Divorce application", Topic.DIVORCE),
        (r"Separation agreement", Topic.SEPARATION_AGREEMENT),
        (r"Separation from .* parenting time", Topic.PARENTING),
        (r"Motion to change child support", Topic.CHILD_SUPPORT),
        (r"Spousal support claim", Topic.SPOUSAL_SUPPORT),
        (r"Mobility application", Topic.RELOCATION),
        (r"Cohabitation agreement", Topic.COHABITATION),
    ),
    *_rules(
        Area.REAL_ESTATE,
        (r"Purchase of residential property", Topic.HOME_PURCHASE),
        (r"Sale of condominium", Topic.CONDO_SALE),
        (r"Refinance", Topic.REFINANCE),
        (r"Assignment of pre-construction", Topic.PRE_CONSTRUCTION),
        (r"Purchase of mixed-use commercial", Topic.COMMERCIAL_PURCHASE),
        (r"Commercial lease review", Topic.LEASE_REVIEW),
    ),
    *_rules(
        Area.COMMERCIAL,
        (r"Breach of contract claim .* unpaid invoices", Topic.UNPAID_INVOICES),
        (r"Defending claim by .* supply agreement", Topic.SUPPLY_AGREEMENT),
        (r"Commercial lease dispute", Topic.LEASE_DISPUTE),
        (r"Construction lien", Topic.CONSTRUCTION_LIEN),
        (r"Debt enforcement", Topic.DEBT_ENFORCEMENT),
        (r"Misappropriation of confidential", Topic.CONFIDENTIAL_INFORMATION),
        (r"Shareholder dispute", Topic.SHAREHOLDER_DISPUTE),
    ),
    *_rules(
        Area.CORPORATE,
        (r"Asset purchase", Topic.ASSET_PURCHASE),
        (r"Share purchase", Topic.SHARE_PURCHASE),
        (r"Annual corporate maintenance", Topic.CORPORATE_MAINTENANCE),
        (r"Commercial contracts", Topic.COMMERCIAL_CONTRACTS),
        (r"Incorporation", Topic.INCORPORATION),
        (r"Reorganization", Topic.REORGANIZATION),
        (r"Seed financing", Topic.FINANCING),
    ),
    *_rules(
        Area.CRIMINAL,
        (r"Charged with impaired", Topic.IMPAIRED_DRIVING),
        (r"Dangerous operation", Topic.DANGEROUS_DRIVING),
        (r"Domestic assault", Topic.DOMESTIC_ASSAULT),
        (r"Fraud over", Topic.FRAUD),
        (r"Possession for the purpose", Topic.DRUGS),
        (r"Sexual assault", Topic.SEXUAL_ASSAULT),
        (r"Theft under", Topic.THEFT),
    ),
    *_rules(
        Area.WILLS,
        (r"Will and powers of attorney", Topic.WILL_DRAFTING),
        (r"Application for certificate of appointment of estate trustee", Topic.PROBATE),
        (r"Intestacy", Topic.INTESTACY),
        (r"Estate administration", Topic.ESTATE_ADMINISTRATION),
        (r"Dependant's support", Topic.DEPENDANT_SUPPORT),
        (r"Will challenge", Topic.WILL_CHALLENGE),
        (r"Guardianship", Topic.GUARDIANSHIP),
    ),
]

_ACTING_FOR = re.compile(r"Acting for (employee|employer|tenant|landlord)\. ")
_INSURER = re.compile(r"Insurer defence \(instructed by ([^)]+)\)\. ")


def classify(summary: str) -> Classified:
    stated: Side | None = None
    body = summary
    if acting := _ACTING_FOR.match(summary):
        stated, body = Side(acting[1]), summary[acting.end() :]
    elif insurer := _INSURER.match(summary):
        stated, body = Side.INSURER, summary[insurer.end() :]
    for rule in _RULES:
        if rule.pattern.match(body):
            side = _side(summary, rule.area, stated or rule.side)
            return Classified(rule.area, side, rule.topic)
    return Classified(None, None, Topic.OTHER)


def _side(summary: str, area: Area | None, stated: Side | None) -> Side | None:
    """Only what the summary shows. A side is never worked out from another one being absent."""
    if area is None or stated not in SIDES.get(area, ()):
        return None
    return stated


def insurer_name(summary: str) -> str | None:
    found = _INSURER.match(summary)
    return found[1] if found else None


# Words without a full stop, so a name cannot run into the next sentence.
_WORD = r"[A-Z][\w'’-]*"
_WORDS = rf"{_WORD}(?: {_WORD})*"
_NAME = (
    rf"((?:City|Town) of {_WORDS}"
    rf"|{_WORDS} (?:Inc\.|Ltd\.|Corp\.)"
    rf"|{_WORDS})"
)
_ADVERSE = [
    re.compile(pattern)
    for pattern in (
        rf"\b(?:against|by|from|with|served on|[Ff]all on|notice to|structure at)"
        rf"(?: estate of)? {_NAME}",
        rf"\bestate of {_NAME}",
        rf"\b(?:former|departing) [a-z ]+\({_NAME}\)",
        rf"; {_NAME} respondent",
        rf", {_NAME} opposing",
        rf"; {_NAME} failed to serve",
    )
]
# What else those words introduce in the summaries. Compared whole, so a company whose name starts
# with one of these is still a name.
_NOT_A_NAME = frozenset({"AB", "Director", "ESA", "LTB", "Ministry"})


def adverse_names(summary: str) -> list[str]:
    """Names of the other side. Only meaningful on a matter that has an adverse party."""
    body = _INSURER.sub("", summary)
    found: list[tuple[int, str]] = []
    for pattern in _ADVERSE:
        for match in pattern.finditer(body):
            if match[1] not in _NOT_A_NAME and (match.start(1), match[1]) not in found:
                found.append((match.start(1), match[1]))
    return [name for _, name in sorted(found)]
