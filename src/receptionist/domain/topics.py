"""Whether a topic and a side belong to an area."""

from receptionist.domain.model import SIDES, TOPICS, Area, Side, Topic


def mismatch(area: Area, side: Side | None, topic: Topic) -> str | None:
    """What does not fit the area, "topic" or "side", or None. Where an area has no sides, the
    side is not looked at."""
    if topic not in TOPICS[area]:
        return "topic"
    if area in SIDES and side not in SIDES[area]:
        return "side"
    return None
