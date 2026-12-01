"""Who is calling. A name alone never identifies anyone."""

from collections.abc import Sequence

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
    StoredName,
)
from receptionist.domain.names import close, full_name

FAILED_TRIES = 2


def identify(claim: Claim, clients: Sequence[ClientRecord], limits: Limits) -> Identity:
    """Name close, never partial, and the date of birth or phone exact."""
    match claim:
        case NewClaim():
            return Identity(Match.NONE)
        case IndividualClaim():
            found = [c.client_id for c in clients if _individual(claim, c, limits)]
        case CompanyClaim():
            found = [c.client_id for c in clients if _company(claim, c, limits)]
    match found:
        case [client_id]:
            return Identity(Match.MATCHED, client_id)
        case []:
            return Identity(Match.NONE, failed=True)
        case _:
            return Identity(Match.AMBIGUOUS, failed=True)


def identity_failed(tries: Sequence[Identity]) -> bool:
    """Two failed tries by someone who says they are a client."""
    return sum(identity.failed for identity in tries) >= FAILED_TRIES


def _individual(claim: IndividualClaim, client: ClientRecord, limits: Limits) -> bool:
    return (
        client.name.kind is PartyKind.PERSON
        and client.date_of_birth == claim.date_of_birth
        and _person(claim.name, client.name, limits)
    )


def _company(claim: CompanyClaim, client: ClientRecord, limits: Limits) -> bool:
    return (
        client.contact is not None
        and bool(digits := _digits(claim.phone))
        and digits == _digits(client.phone)
        and close(claim.name, client.name, limits, partial=False)
        and _person(claim.contact, client.contact, limits)
    )


def _person(said: str, name: StoredName, limits: Limits) -> bool:
    return full_name(said) is not None and close(said, name, limits, partial=False)


def _digits(phone: str) -> str:
    digits = "".join(c for c in phone if c.isdecimal())
    return digits[1:] if len(digits) == 11 and digits.startswith("1") else digits
