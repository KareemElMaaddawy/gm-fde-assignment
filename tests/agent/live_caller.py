"""A caller who answers by rules, without a model. Facts are read from the database at run time."""

import re
from dataclasses import dataclass


@dataclass
class Card:
    """What the caller knows and wants."""

    opening: str
    name: str
    client: str
    need: str
    other: str
    details: str
    born: str = ""
    phone: str = ""
    company: str = "No, I'm calling for myself."
    side: str = ""
    urgent: str = "No, it isn't urgent."
    # What to say to an offer.
    yes: str = "Yes, please."


def spelled(name: str) -> str:
    """ "Ann Lee" as "A-N-N L-E-E"."""
    words = [re.sub(r"[^A-Za-z]", "", word).upper() for word in name.split()]
    return " ".join("-".join(word) for word in words if word)


_OFFER = re.compile(
    r"\b(?:noon|\d{1,2}:\d\d|o'clock|\d ?[ap]\.?m)\b|\bconnect you\b|put you through"
    r"|(?:like|want) me to (?:connect|book|put)|shall i (?:connect|book|put)"
    r"|would you like to (?:be connected|speak with|book)"
)
_CONFIRM = re.compile(r"\b(?:right|correct|confirm)\b|^is (?:that|it) |^did i|^was that")
_OTHER = (
    r"\b(?:other|employer|employee|opposing|else|involved|against|husband|his|their"
    r"|ex|party|parties|company)\b"
)
# The first of these that fits a question is the answer to it.
_ASKS: list[tuple[str, str]] = [
    (rf"\bspell.*{_OTHER}|{_OTHER}.*\bspell", "spell_other"),
    (r"\bspell|letter by letter", "spell_name"),
    (r"\bdate of birth|birth ?date|birthday|when were you born", "born"),
    (r"\bphone|telephone", "phone"),
    (r"\bclient\b", "client"),
    (r"yourself or|behalf of|for a company|your company|name of the company", "company"),
    (r"\byour\b.*\bname\b|who am i speaking|who(?:'s| is) calling|your full name", "name"),
    (rf"\b(?:who|anyone|name|names)\b.*{_OTHER}|{_OTHER}.*\b(?:who|name|names)\b", "other"),
    (r"urgent|deadline|how soon|time.sensitive", "urgent"),
    (r"employee or|employer or|which side|as the employee|as the employer", "side"),
    (r"what (?:kind|type|sort)|help|about|happened|few words|matter|issue", "need"),
]


_OF_OTHER = {"spell_name": "spell_other", "name": "other", "company": "other"}


def answer(card: Card, agent: str) -> str:
    """The reply to what the agent just said: yes to an offer, else whatever it asks for."""
    text = agent.lower().replace("’", "'")
    if _OFFER.search(text):
        return card.yes
    replies: list[str] = []
    other = card.other.lower().split()[0]
    for question in re.split(r"[.?!;]\s*|, and ", text):
        if kind := next((kind for ask, kind in _ASKS if re.search(ask, question)), None):
            # By name, or as the company that employed them: not the caller themselves.
            about_other = other in question or re.search(r"\bemployer'?s?\b|employed", question)
            replies.append(_fact(card, _OF_OTHER.get(kind, kind) if about_other else kind))
        elif _CONFIRM.search(question):
            replies.append("Yes, that's right.")
    replies = [reply for reply in dict.fromkeys(replies) if reply]
    return " ".join(replies) or card.details


def _fact(card: Card, kind: str) -> str:
    match kind:
        case "spell_other":
            return f"{card.other}, {spelled(card.other)}."
        case "spell_name":
            return f"{card.name}, {spelled(card.name)}."
        case "name":
            return f"My name is {card.name}."
        case "other":
            return f"{card.other}."
        case _:
            return str(getattr(card, kind))
