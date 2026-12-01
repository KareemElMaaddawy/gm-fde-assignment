"""Which lawyer a caller means by the name they said."""

from collections.abc import Mapping

from rapidfuzz import fuzz

from receptionist.domain.model import Limits, PartyKind
from receptionist.domain.names import close, same, stored, words


def who(said: str, names: Mapping[str, str], limits: Limits) -> tuple[str, ...]:
    """Ids of the lawyers the name fits, whether or not they could take the call.

    Filtering first would settle on the one who passes, who could be the wrong person.
    """
    spoken = words(said)
    if not spoken:
        return ()
    known = {lawyer_id: stored(name, PartyKind.PERSON) for lawyer_id, name in names.items()}
    if len(spoken) == 1:
        return tuple(
            lawyer_id
            for lawyer_id, name in known.items()
            if any(fuzz.ratio(spoken[0], word) / 100 >= limits.person for word in name.words)
        )
    exact = tuple(lawyer_id for lawyer_id, name in known.items() if same(spoken, name))
    return exact or tuple(
        lawyer_id for lawyer_id, name in known.items() if close(spoken, name, limits, partial=False)
    )
