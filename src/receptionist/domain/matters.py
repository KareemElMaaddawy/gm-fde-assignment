"""Which of a verified client's own matters they are calling about. Never lists them."""

from collections.abc import Sequence

from receptionist.domain.model import (
    Area,
    Limits,
    MatterChoice,
    MatterStatus,
    OwnMatter,
    Topic,
)
from receptionist.domain.names import close

_UNCLEAR = MatterChoice(MatterStatus.UNCLEAR)
_NEW_PROBLEM = MatterChoice(MatterStatus.NEW_PROBLEM)


def which_matter(
    matters: Sequence[OwnMatter],
    named: Sequence[str],
    area: Area | None,
    topic: Topic | None,
    limits: Limits,
) -> MatterChoice:
    """By the other party they named, then area, then topic. Settled once one lawyer is left."""
    still = [matter for matter in matters if matter.is_open]
    if named:
        still = [matter for matter in still if _has_party(matter, named, limits)]
        if not still:
            return _NEW_PROBLEM
        if choice := _settled(still, topic):
            return choice
    still = [matter for matter in still if area is None or matter.area is area]
    if not still:
        return _UNCLEAR if named else _NEW_PROBLEM
    if area is None and not named:
        return _UNCLEAR
    return _settled(still, topic) or _settled(_on(topic, still), topic) or _UNCLEAR


def _has_party(matter: OwnMatter, named: Sequence[str], limits: Limits) -> bool:
    return any(close(name, p, limits, partial=True) for name in named for p in matter.parties)


def _on(topic: Topic | None, matters: Sequence[OwnMatter]) -> list[OwnMatter]:
    return [matter for matter in matters if matter.topic is topic]


def _settled(matters: Sequence[OwnMatter], topic: Topic | None) -> MatterChoice | None:
    """One lawyer is left. Their matters may still be several: prefer the topic, then the newest."""
    if len({matter.lawyer_id for matter in matters}) != 1:
        return None
    best = max(matters, key=lambda matter: (matter.topic is topic, matter.opened))
    return MatterChoice(MatterStatus.FOUND, best)
