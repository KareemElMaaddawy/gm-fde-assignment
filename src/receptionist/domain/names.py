"""Normalizing and comparing names. The stored name's kind picks the rule."""

import re
import unicodedata
from collections.abc import Sequence, Set

from rapidfuzz import fuzz
from rapidfuzz.distance import Levenshtein

from receptionist.domain.model import Limits, PartyKind, PersonName, StoredName, Words

ATTEMPTS = 2

# Dropped when comparing, so these lists stay short: a misheard "Adam" must not become a title.
_TITLES = frozenset({"mr", "mrs", "ms", "miss", "mx", "dr", "prof"})
_GENERATIONS = frozenset({"jr", "sr"})
_LEGAL_SUFFIXES = frozenset(
    {"inc", "incorporated", "ltd", "limited", "corp", "corporation", "llp", "llc"}
)
# These show that a name is a company, but are too close to real surnames to drop.
_MORE_SUFFIXES = frozenset({"co", "company", "lp", "ltee", "ulc"})
# Letters that Unicode does not decompose into a letter and an accent.
_PLAIN = str.maketrans({"ł": "l", "ø": "o", "đ": "d", "ı": "i", "ß": "ss", "æ": "ae", "œ": "oe"})

_CROWN = frozenset(
    {
        "crown",
        "crown attorney",
        "crown prosecutor",
        "his majesty",
        "his majesty the king",
        "his majesty the king in right of canada",
        "his majesty the king in right of ontario",
        "her majesty",
        "her majesty the queen",
        "attorney general",
        "attorney general of canada",
        "attorney general of ontario",
    }
)
_PUBLIC_BODY = re.compile(
    r"(corporation of the )?"
    r"(city|town|township|village|municipality|regional municipality|region|county"
    r"|district|province|government|ministry) of \S"
)

# Words that describe someone instead of naming them. Compared on whole words, with hyphens both
# split and joined. Measured on the real names: do not change a list without measuring again.
# "son", "man", "guy", "child" and "friend" are real names, so they are not here.
_RELATIONS = frozenset(
    "my our his her their your husband wife spouse partner ex exhusband exwife expartner exspouse"
    " fiance fiancee boyfriend girlfriend mother father mom mum dad parent parents brother sister"
    " sibling daughter stepson stepdaughter aunt uncle cousin niece nephew grandmother grandfather"
    " boss manager supervisor employer employee landlord landlady tenant neighbor neighbour"
    " roommate coworker colleague owner former".split()
)
# These are part of real company names, so two other words make the name complete.
_DESCRIBING = frozenset(
    "company companies corporation firm business organization bank store shop restaurant insurer"
    " insurance person people someone somebody nobody unknown other party parties side driver"
    " hospital school building management property work name factory office no none one not sure"
    " i dont know him them they it".split()
)
_ENOUGH_WORDS = 2


def _tokens(name: str) -> list[str]:
    text = unicodedata.normalize("NFKD", name.lower().replace("&", " and ").translate(_PLAIN))
    text = "".join(c for c in text if not unicodedata.combining(c))
    # Anything that is not a letter, digit or space goes, so a hyphen joins its two halves.
    return "".join(c for c in text if c.isalnum() or c.isspace()).split()


def words(name: str) -> Words:
    """The name as compared: no case, accents, punctuation, title, legal suffix or leading "the"."""
    tokens = _tokens(name)
    while tokens and (tokens[0] == "the" or tokens[0] in _TITLES):
        del tokens[0]
    while len(tokens) > 1 and (tokens[-1] in _LEGAL_SUFFIXES or tokens[-1] in _GENERATIONS):
        del tokens[-1]
    return tuple(tokens)


def stored(name: str, kind: PartyKind) -> StoredName:
    return StoredName(words(name), kind)


def has_legal_suffix(name: str) -> bool:
    tokens = _tokens(name)
    return bool(tokens) and tokens[-1] in _LEGAL_SUFFIXES | _MORE_SUFFIXES


def full_name(name: str) -> PersonName | None:
    """First and last name, or None. A title or an initial does not count as one."""
    given = [word for word in words(name) if len(word) > 1]
    return PersonName(given[0], given[-1]) if len(given) >= 2 else None


def name_unclear(attempts: Sequence[str]) -> bool:
    """True once the caller has had two attempts and neither gave a first and last name."""
    tried = attempts[:ATTEMPTS]
    return len(tried) == ATTEMPTS and all(full_name(name) is None for name in tried)


def incomplete(name: str) -> bool:
    """A name on the other side that cannot be checked: part of a name, or a description."""
    if is_public_body(name):
        return False
    tokens = _tokens(name)
    parts = [*_tokens(name.replace("-", " ")), *tokens]
    if _described_by_relation(parts):
        return True
    if not _DESCRIBING.isdisjoint(parts):
        return len(_naming_words(tokens)) < _ENOUGH_WORDS
    if has_legal_suffix(name):
        return _only_suffixes(tokens)
    return full_name(name) is None


def _described_by_relation(parts: Sequence[str]) -> bool:
    return not _RELATIONS.isdisjoint(parts)


def _naming_words(tokens: Sequence[str]) -> list[str]:
    ignored = _DESCRIBING | _TITLES | _LEGAL_SUFFIXES | _MORE_SUFFIXES | {"the"}
    # One letter is an initial, or the "a" in "a company".
    return [word for word in tokens if word not in ignored and len(word) > 1]


def _only_suffixes(tokens: Sequence[str]) -> bool:
    return all(word in _LEGAL_SUFFIXES | _MORE_SUFFIXES | {"the"} for word in tokens)


def is_public_body(name: str) -> bool:
    if has_legal_suffix(name):
        return False
    parts = words(name)
    return _is_crown(parts) or _PUBLIC_BODY.match(" ".join(parts)) is not None


def party_kind(name: str, company_endings: Set[str]) -> PartyKind:
    """`company_endings` are the last words of names known to be companies."""
    if is_public_body(name):
        return PartyKind.PUBLIC_BODY
    parts = words(name)
    if (
        has_legal_suffix(name)
        or any(c.isdigit() for c in name)
        or (parts and parts[-1] in company_endings)
    ):
        return PartyKind.COMPANY
    return PartyKind.PERSON


def same(said: str | Words, name: StoredName) -> bool:
    """The same name, ignoring only what `words` ignores and a person's middle names."""
    a, b = _as_words(said), name.words
    if not a or not b:
        return False
    if "".join(a) == "".join(b):
        return True
    return name.kind is PartyKind.PERSON and _first_and_last(a) == _first_and_last(b)


def close(said: str | Words, name: StoredName, limits: Limits, *, partial: bool) -> bool:
    """Near enough to be the same name. `partial` also accepts part of a company's name."""
    a, b = _as_words(said), name.words
    if not a or not b:
        return False
    if name.kind is PartyKind.PERSON:
        return _close_person(a, b, limits)
    if _is_crown(a) and _is_crown(b):
        return True
    return _close_company(a, b, limits) or (partial and _partial_company(a, b, limits))


def _as_words(name: str | Words) -> Words:
    return words(name) if isinstance(name, str) else name


def _is_crown(name: Words) -> bool:
    return " ".join(name) in _CROWN


def _ratio(a: str, b: str) -> float:
    return fuzz.ratio(a, b) / 100


def _first_and_last(name: Words) -> Words:
    return (name[0], name[-1]) if len(name) > 2 else name


def _close_person(a: Words, b: Words, limits: Limits) -> bool:
    if _person_ratio(a, b) >= limits.person:
        return True
    # First and last alone as well, so a middle name never counts against a match. As well, not
    # instead: first and last only would miss one-letter errors in short names.
    return _person_ratio(_first_and_last(a), _first_and_last(b)) >= limits.person


def _person_ratio(a: Words, b: Words) -> float:
    return max(_ratio("".join(a), "".join(b)), _ratio("".join(sorted(a)), "".join(sorted(b))))


def _close_company(a: Words, b: Words, limits: Limits) -> bool:
    if len(a) == len(b) and all(_close_word(x, y, limits) for x, y in zip(a, b, strict=True)):
        return True
    return _ratio("".join(a), "".join(b)) >= limits.company_joined


def _close_word(said: str, word: str, limits: Limits) -> bool:
    if _ratio(said, word) >= limits.company_word:
        return True
    return len(word) <= limits.short_word and Levenshtein.distance(said, word) <= 1


def _partial_company(a: Words, b: Words, limits: Limits) -> bool:
    """One name is the start of the other, word by word or once spaces are ignored."""
    if all(_ratio(x, y) >= limits.partial_word for x, y in zip(a, b, strict=False)):
        return True
    return "".join(a) in _starts(b) or "".join(b) in _starts(a)


def _starts(name: Words) -> set[str]:
    return {"".join(name[:n]) for n in range(1, len(name) + 1)}
