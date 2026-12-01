"""The conflict gate. Both directions. Anything short of certain is held."""

from collections.abc import Sequence

from receptionist.domain.model import (
    Caller,
    ConflictBook,
    ConflictKind,
    ConflictResult,
    Gate,
    Limits,
    PartyKind,
    StoredName,
    VerifiedClient,
)
from receptionist.domain.names import close, incomplete, is_public_body, same, words


def check_conflict(
    caller: Caller | VerifiedClient,
    others: Sequence[str],
    book: ConflictBook,
    limits: Limits,
) -> ConflictResult:
    """Held if the caller is an adverse party, or the other side is a client, or either is close.
    Otherwise incomplete if a name on the other side cannot be checked."""
    kind = _caller_conflict(caller, book, limits) or _others_conflict(caller, others, book, limits)
    if kind:
        return ConflictResult(Gate.HELD, kind)
    # After the comparison, so that held wins.
    if any(incomplete(other) for other in others):
        return ConflictResult(Gate.INCOMPLETE)
    return ConflictResult(Gate.CLEAR)


def drop_own_company(client: VerifiedClient, others: Sequence[str]) -> list[str]:
    """The other side without the matched company itself. The same name only, not part of it."""
    if client.name.kind is not PartyKind.COMPANY:
        return list(others)
    return [other for other in others if not same(other, client.name)]


def _caller_conflict(
    caller: Caller | VerifiedClient, book: ConflictBook, limits: Limits
) -> ConflictKind | None:
    if isinstance(caller, VerifiedClient):
        # We know exactly who this is, so only the same name holds.
        if any(same(caller.name.words, adverse) for adverse in book.adverse):
            return ConflictKind.CALLER_IS_ADVERSE
        return None
    if not caller.names:
        return ConflictKind.UNREADABLE
    for name in caller.names:
        if kind := _compare(
            name,
            book.adverse,
            limits,
            exact=ConflictKind.CALLER_IS_ADVERSE,
            near=ConflictKind.NEAR_CALLER,
        ):
            return kind
    return None


def _others_conflict(
    caller: Caller | VerifiedClient, others: Sequence[str], book: ConflictBook, limits: Limits
) -> ConflictKind | None:
    for other in others:
        # Never a conflict as an opponent.
        if is_public_body(other):
            continue
        if isinstance(caller, VerifiedClient) and (known := _on_file(other, caller, limits)):
            if _same_as_a_client(other, known, book):
                return ConflictKind.OTHER_IS_CLIENT
            continue
        if kind := _compare(
            other,
            book.clients,
            limits,
            exact=ConflictKind.OTHER_IS_CLIENT,
            near=ConflictKind.NEAR_OTHER,
        ):
            return kind
    return None


def _on_file(other: str, caller: VerifiedClient, limits: Limits) -> list[StoredName]:
    """Parties on the client's own matters that this is. A partial name does not earn it."""
    return [p for p in caller.own_parties if close(other, p, limits, partial=False)]


def _same_as_a_client(other: str, known: Sequence[StoredName], book: ConflictBook) -> bool:
    # What the caller said as well as the name on file: either being a client's name is a conflict.
    names = [words(other), *(party.words for party in known)]
    return any(same(name, client) for name in names for client in book.clients)


def _compare(
    name: str,
    against: Sequence[StoredName],
    limits: Limits,
    *,
    exact: ConflictKind,
    near: ConflictKind,
) -> ConflictKind | None:
    said = words(name)
    if not said:
        return ConflictKind.UNREADABLE
    if any(same(said, other) for other in against):
        return exact
    if any(close(said, other, limits, partial=True) for other in against):
        return near
    return None
