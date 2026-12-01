"""Whether a reply may say the names in it. Pure."""

import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass

from rapidfuzz import fuzz

from receptionist.domain.model import Area
from receptionist.domain.names import words as name_words

SIMILAR = 0.80


@dataclass(frozen=True, slots=True)
class Known:
    lawyers: tuple[str, ...]
    # Lawyers `find_option` returned on this call.
    returned: tuple[str, ...]
    # False until the caller has matched, unless they are new and never said they are a client:
    # reading a lawyer's name back would confirm it.
    confirm: bool
    # Full names the caller gave for themselves and the other side, as the tools recorded them.
    given: tuple[str, ...] = ()


# Names.

_TITLES = frozenset({"mr", "mrs", "ms", "miss", "mx", "dr", "prof"})
_WORD = re.compile(r"[^\W\d_]+(?:['-][^\W\d_]+)*")
_SPELLED = re.compile(r"(?<![^\W_])[^\W\d_](?:(?:[-. ]|, )[^\W\d_]){2,}(?![^\W_])")
# A full stop after these does not end a sentence. After "PM." or "Inc." it usually does.
_ABBREVIATED = _TITLES | {"st", "nov", "dec", "jan", "feb"}
# Words that may be capitalized in mid-sentence without being anyone's name.
_VOCABULARY = frozenset(
    "i ai ok okay lakeshore davies llp law society referral service services firm lawyer"
    " receptionist city town will estate ontario toronto canada canadian crown english french"
    " inc incorporated ltd limited corp corporation llc am pm"
    " monday tuesday wednesday thursday friday saturday sunday mon tue tues wed thu thur thurs fri"
    " january february march april may june july august september october november december"
    " jan feb mar apr jun jul aug sep sept oct nov dec".split()
) | {word for area in Area for word in area.value.lower().split()}
# Sentence starts that can be followed by "can help" without being a name.
_STARTS = frozenset(
    "i we you he she they it that this who what which someone somebody anyone anybody everyone"
    " nobody one people lawyers our lawyer receptionist".split()
)
_PERSON_VERB = re.compile(
    r"\s+(?:can|could|will|would|may|might)\s+(?:also\s+)?(?:see|meet|help|call|speak|talk|take|assist)\b"
)


@dataclass(frozen=True, slots=True)
class _Token:
    text: str
    norm: str
    parts: tuple[str, ...]
    start: int
    end: int
    first: bool  # of its sentence
    title: bool  # comes after "Mr." and the like
    possessive: bool

    @property
    def capital(self) -> bool:
        return self.text[0].isupper()


def _plain(text: str) -> str:
    return text.replace("’", "'").replace("‘", "'").replace("‑", "-").replace("–", "-")


def _norm(word: str) -> str:
    return "".join(name_words(word))


def _tokens(text: str) -> list[_Token]:
    plain = _plain(text)
    found: list[_Token] = []
    end, before = 0, ""
    for match in _WORD.finditer(plain):
        between = plain[end : match.start()]
        stopped = re.search(r"[!?:;\n\"]", between) or (
            "." in between and before not in _ABBREVIATED
        )
        word = match[0]
        possessive = word.lower().endswith("'s")
        base = word[:-2] if possessive else word
        found.append(
            _Token(
                text=base or word,
                norm=_norm(base),
                parts=tuple(filter(None, map(_norm, base.split("-")))),
                start=match.start(),
                end=match.end(),
                first=not found or bool(stopped),
                title=before in _TITLES,
                possessive=possessive,
            )
        )
        end, before = match.end(), word.lower()
    return found


def _spelled(text: str) -> list[str]:
    """Names spelled out: "K-O-W" or "K O W"."""
    return [
        "".join(c for c in match[0] if c.isalpha()).lower()
        for match in _SPELLED.finditer(_plain(text))
    ]


def _similar(word: str, others: Iterable[str]) -> bool:
    return any(fuzz.ratio(word, other) / 100 >= SIMILAR for other in others)


def _caller_words(texts: Sequence[str]) -> set[str]:
    """Every word the caller said, two joined ("North gate"), and what they spelled out."""
    found: set[str] = set()
    for text in texts:
        tokens = [token.norm for token in _tokens(text) if token.norm]
        found |= set(tokens)
        found |= {a + b for a, b in zip(tokens, tokens[1:], strict=False)}
        found |= {part for token in _tokens(text) for part in token.parts}
        found |= set(_spelled(text))
    return found


@dataclass(frozen=True, slots=True)
class _Lawyers:
    firsts: frozenset[str]
    lasts: frozenset[str]
    full: frozenset[tuple[str, str]]

    @property
    def words(self) -> frozenset[str]:
        return self.firsts | self.lasts


def _lawyers(names: Iterable[str]) -> _Lawyers:
    parts = [name_words(name) for name in names]
    full = frozenset((p[0], p[-1]) for p in parts if p)
    return _Lawyers(frozenset(f for f, _ in full), frozenset(b for _, b in full), full)


def lawyer_leak(text: str, caller: Sequence[str], known: Known) -> bool:
    """A lawyer that no tool returned and the caller may not have read back."""
    lawyers = _lawyers(known.lawyers)
    tokens = _words_in(text)
    said = [word for word in _spelled(text) if word in lawyers.words]
    said += [
        part
        for token in tokens
        for part in token.parts
        if part in lawyers.words and (token.capital or token.title)
    ]
    full = [pair for pair in _pairs(tokens) if pair in lawyers.full]
    return not (
        all(_lawyer_word_ok(word, caller, known) for word in said)
        and all(_full_name_ok(pair, caller, known) for pair in full)
    )


def unknown_name_leak(text: str, caller: Sequence[str], known: Known) -> bool:
    """A name that is no lawyer's, and that the caller did not say."""
    lawyers, spoken = _lawyers(known.lawyers), _caller_words(caller)
    return any(
        word not in lawyers.words and not _similar(word, spoken) for word in _spelled(text)
    ) or any(
        lawyers.words.isdisjoint(token.parts) and _unknown_name(token, text, spoken)
        for token in _words_in(text)
    )


def _words_in(text: str) -> list[_Token]:
    """Without single letters: those are spelling, or "I" and "a"."""
    return [token for token in _tokens(text) if len(token.norm) > 1]


def _pairs(tokens: Sequence[_Token]) -> Iterator[tuple[str, str]]:
    for a, b in zip(tokens, tokens[1:], strict=False):
        yield a.norm, b.norm
    for token in tokens:
        yield from zip(token.parts, token.parts[1:], strict=False)


def _unknown_name(token: _Token, text: str, spoken: set[str]) -> bool:
    """A capitalized word that nobody said and that is not ordinary vocabulary."""
    word = token.norm
    if token.title:
        return not _similar(word, spoken)
    if not token.capital or word in _VOCABULARY or re.match(r"I'", token.text):
        return False
    if token.first:
        acts = _PERSON_VERB.match(_plain(text), token.end) is not None
        return acts and word not in _STARTS and not _similar(word, spoken)
    if token.text.isupper() and len(token.text) <= 4:  # an acronym
        return False
    said_whole = _similar(word, spoken)
    return not said_whole and not all(_similar(part, spoken) for part in token.parts)


def _lawyer_word_ok(word: str, caller: Sequence[str], known: Known) -> bool:
    return word in _lawyers(known.returned).words or _may_read_back(word, caller, known)


def _full_name_ok(pair: tuple[str, str], caller: Sequence[str], known: Known) -> bool:
    if pair in _lawyers(known.returned).full:
        return True
    if known.confirm:
        return all(_lawyer_said(word, caller) for word in pair)
    return pair in _own_names(caller, known).pairs


def _may_read_back(word: str, caller: Sequence[str], known: Known) -> bool:
    """A lawyer's first or last name that no tool returned."""
    if known.confirm:
        return _lawyer_said(word, caller)
    # The word may also be part of the caller's own name, or of the other side's: most clients
    # share a first or last name with some lawyer. Only then may it be said.
    return word in _own_names(caller, known).words


_SHORT = 4


def _lawyer_said(word: str, caller: Sequence[str]) -> bool:
    """Misheard by a letter at most. "Shall" is not Hall, so a short name must be the same."""
    spoken = _caller_words(caller)
    return word in spoken or (len(word) > _SHORT and _similar(word, spoken))


# Whose name is it? For a caller who has not matched, a lawyer's name they said is not read back,
# but their own name is.

_INTRO = re.compile(
    r"\bmy (?:first |last |full )?name(?:'s| is)?\s+"
    r"|(?<!his )(?<!her )(?<!their )(?<!'s )(?<!s' )\b(?:first|last) name(?:'s| is)?\s+"
    r"|\b(?:this is|i'm|i am|call me|(?:go|goes) by)\s+",
    re.IGNORECASE,
)
_ITS = re.compile(r"\b(?:it's|it is)\s+", re.IGNORECASE)
_RELATIVE = re.compile(
    r"\b(?:husband|wife|spouse|partner|ex|fiance|fiancee|boyfriend|girlfriend|mother|father|mom|mum"
    r"|dad|brother|sister|son|daughter|uncle|aunt|cousin|boss|manager|supervisor|employer|landlord"
    r"|landlady|tenant|neighbou?r|roommate|coworker|colleague|friend)(?:'s)?,?"
    r"\s+(?:is\s+|named\s+|called\s+)?",
    re.IGNORECASE,
)
_ABOUT_A_LAWYER = re.compile(r"\b(?:lawyer|attorney|counsel)", re.IGNORECASE)
_NAME_LENGTH = 3
# Words that end a name in text without capitals, and that no name begins with.
_NOT_A_NAME = frozenset(
    "a an the and or but so i you he she we they it my your his her our their is are was were be"
    " been am have has had do does did can could will would want wants need needs like about for"
    " from with at by of on in to regarding re here there not no yes yeah yep ok okay sure hi"
    " hello hey please thanks thank just also now new existing already client clients customer"
    " lawyer lawyers attorney counsel who what when where why how that this these those spelled"
    " spelling calling speaking mr mrs ms miss dr tell ask reach contact get see meet put if"
    " because since im ive ill id its thats whats hes shes theyre youre were dont page".split()
)
_FILLERS = frozenset("yes yeah yep sure ok okay hi hello hey its it is please thanks um uh".split())


@dataclass(frozen=True, slots=True)
class _Own:
    words: frozenset[str]
    pairs: frozenset[tuple[str, str]]


def _own_names(caller: Sequence[str], known: Known) -> _Own:
    lawyers = _lawyers(known.lawyers)
    spoken = _caller_words(caller)
    words: set[str] = set()
    pairs: set[tuple[str, str]] = set()
    for text in caller:
        plain = _plain(text)
        for intro in (_INTRO, _RELATIVE, _ITS):
            for match in intro.finditer(plain):
                name = _name_at(plain, match.end())
                if intro is _RELATIVE and _ABOUT_A_LAWYER.search(plain):
                    continue
                if intro is _ITS and (len(name) < 2 or tuple(name[:2]) in lawyers.full):
                    continue
                words |= set(name)
                pairs |= set(zip(name, name[1:], strict=False))
        words |= _whole_answer(plain, lawyers) | _with_another_name(plain, lawyers)
        words = _with_halves(words, plain)
    for full in known.given:
        parts = name_words(full)
        # What the model put in a tool call counts only if the caller said it, and never if it is
        # a lawyer's whole name.
        if parts and (parts[0], parts[-1]) not in lawyers.full:
            words |= {part for part in parts if part in spoken}
    return _Own(frozenset(words), frozenset(pairs))


def _with_halves(names: Iterable[str], text: str) -> set[str]:
    """The names, and each half of one with a hyphen."""
    kept = set(names)
    return kept | {p for token in _tokens(text) if token.norm in kept for p in token.parts}


def _name_at(text: str, start: int) -> list[str]:
    """The words of a name that begins here."""
    cased = any(c.isupper() for c in text[1:])
    found: list[str] = []
    end = start
    for token in _tokens(text[start:]):
        between = text[end : start + token.start]
        if between.strip() or token.possessive or len(found) == _NAME_LENGTH:
            break
        if token.norm in _NOT_A_NAME or not token.norm or len(token.norm) == 1:
            break
        if token.norm.endswith("ing") or (cased and not token.capital):
            break
        found.append(token.norm)
        end = start + token.end
    return found


def _whole_answer(text: str, lawyers: _Lawyers) -> set[str]:
    """The answer to "what is your name": a sentence that is nothing but a name, in two words or
    spelled out. One word alone could as well be the answer to "which lawyer"."""
    letters = _spelled(text)
    cased = any(c.isupper() for c in text[1:])
    found: set[str] = set()
    for sentence in re.split(r"[.?!;]", _SPELLED.sub(" ", text)):
        tokens = [token for token in _tokens(sentence) if token.norm]
        while tokens and tokens[0].norm in _FILLERS:
            del tokens[0]
        names = [token.norm for token in tokens]
        if not names or len(names) > _NAME_LENGTH or not _NOT_A_NAME.isdisjoint(names):
            continue
        if any(t.norm.endswith("ing") or (cased and not t.capital) for t in tokens):
            continue
        if (names[0], names[-1]) in lawyers.full or (len(names) == 1 and names[0] not in letters):
            continue
        found |= set(names)
    return found


def _with_another_name(text: str, lawyers: _Lawyers) -> set[str]:
    """ "Bruno Osgood" and "City Hall" are not lawyers, though Bruno and Hall are."""
    found: set[str] = set()
    tokens = _tokens(text)
    for a, b in zip(tokens, tokens[1:], strict=False):
        apart = _plain(text)[a.end : b.start].strip()
        if apart or a.possessive or (a.norm, b.norm) in lawyers.full:
            continue
        if not (a.capital and b.capital) or {a.norm, b.norm} & (_NOT_A_NAME | _VOCABULARY):
            continue
        if a.norm in lawyers.firsts and not a.title:
            found.add(a.norm)
        if b.norm in lawyers.lasts and not a.first and a.norm not in lawyers.words:
            found.add(b.norm)
    return found | _places(text)


def _places(text: str) -> set[str]:
    return {"hall"} if re.search(r"\b(?:city|town) hall\b", text, re.IGNORECASE) else set()
