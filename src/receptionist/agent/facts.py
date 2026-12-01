"""Every id, date, time and number in a text, as what it means: "noon" is 12:00. Pure."""

import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

# A date as something to compare: ("d", date), ("md", month, day), ("day", day), ("wd", weekday),
# ("y", year).
type DateKey = tuple[object, ...]


@dataclass(frozen=True, slots=True)
class Mention:
    """Something a text says. `times` are minutes of the day: two when am or pm is not said."""

    text: str
    times: frozenset[int] = frozenset()
    # Every group is one reading of the date. A reading fits if all of its keys are allowed.
    dates: tuple[frozenset[DateKey], ...] = ()


@dataclass(frozen=True, slots=True)
class Facts:
    times: tuple[Mention, ...]
    dates: tuple[Mention, ...]
    numbers: tuple[str, ...]
    ids: tuple[str, ...]


# Numbers as words.

_UNITS = {
    w: i
    for i, w in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen"
        " fifteen sixteen seventeen eighteen nineteen".split()
    )
}
_TENS = {
    w: 10 * i
    for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)
}
_ORDINALS = {
    w: i
    for i, w in enumerate(
        "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth"
        " thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth twentieth"
        " twenty-first twenty-second twenty-third twenty-fourth twenty-fifth twenty-sixth"
        " twenty-seventh twenty-eighth twenty-ninth thirtieth thirty-first".replace(
            "-", "_"
        ).split(),
        1,
    )
}
_MONTHS = {
    w: i
    for i, w in enumerate(
        "january february march april may june july august september october november"
        " december".split(),
        1,
    )
}
_WEEKDAYS = {
    w: i
    for i, w in enumerate(
        "monday tuesday wednesday thursday friday saturday sunday".split(),
    )
}
_WEEKDAY_SHORT = {
    "mon": 0,
    "tue": 1,
    "tues": 1,
    "wed": 2,
    "thu": 3,
    "thur": 3,
    "thurs": 3,
    "fri": 4,
}


def _either(choices: Iterable[str]) -> str:
    """Longest first, so that "seventeen" is not read as "seven"."""
    return "(?:" + "|".join(sorted(choices, key=len, reverse=True)) + ")"


_UNIT = _either(_UNITS)
_TEN = _either(_TENS)
_SMALL = _either(list(_UNITS)[1:10])
_TEEN = _either(list(_UNITS)[10:])
_HOUR_WORD = _either(list(_UNITS)[1:13])
_HOUR = rf"(?:{_HOUR_WORD}|\d{{1,2}})"
_ORDINAL_WORD = _either(word.replace("_", " ") for word in _ORDINALS)
_DAY = rf"(?:{_ORDINAL_WORD}|\d{{1,2}}(?:st|nd|rd|th)?)"
_CARDINAL = rf"(?:{_TEN} {_SMALL}|{_TEN}|{_TEEN}|{_SMALL})"
_MONTH_SHORT = "jan feb mar apr jun jul aug sept sep oct nov dec".split()
_MONTH = rf"(?:{_either(_MONTHS)}|{_either(_MONTH_SHORT)})\b\.?"
_YEAR = (
    rf"(?:(?:19|20)\d\d|(?:nineteen|twenty) (?:oh {_SMALL}|{_TEN}(?: {_SMALL})?|{_TEEN})"
    rf"|nineteen hundred|two thousand(?:(?: and)? {_CARDINAL})?)"
)


def normal(text: str) -> str:
    """Lower case, plain quotes, "a.m." as "am", and hyphens between words as spaces."""
    text = text.lower().replace("’", "'").replace("‘", "'")
    text = re.sub(r"[‐‑‒–—−]", "-", text)
    text = re.sub(r"\b([ap])\.\s?m\b\.?", r"\1m", text)
    text = re.sub(r"(?<=[a-z])-(?=[a-z])", " ", text)
    return re.sub(r"\s+", " ", text)


def _small_number(text: str) -> int:
    """A cardinal below one hundred, in digits or words."""
    if text.isdigit():
        return int(text)
    return sum(_UNITS.get(w, 0) + _TENS.get(w, 0) for w in text.split())


def _day_number(text: str) -> int:
    if found := re.match(r"\d+", text):
        return int(found[0])
    joined = text.replace(" ", "_")
    return _ORDINALS[joined] if joined in _ORDINALS else _small_number(text)


def _year_number(text: str) -> int:
    if text.isdigit():
        return int(text)
    if text == "nineteen hundred":
        return 1900
    if text.startswith("two thousand"):
        return 2000 + _small_number(text.removeprefix("two thousand").removeprefix(" and").strip())
    century, rest = text.split(" ", 1)
    return (19 if century == "nineteen" else 20) * 100 + _small_number(rest.removeprefix("oh "))


# Reading a text.

_TAKEN = "\x00"  # what stands where a time was found
_GONE = "\x01"  # what stands where anything else was found


class _Reader:
    """Finds each kind of fact in turn, and takes it out, so that nothing is read twice."""

    def __init__(self, text: str) -> None:
        self.text = normal(text)
        self.times: list[Mention] = []
        self.dates: list[Mention] = []
        self.numbers: list[str] = []
        self.ids: list[str] = []

    def take(self, pattern: re.Pattern[str], mark: str = _GONE) -> Iterator[re.Match[str]]:
        found = list(pattern.finditer(self.text))
        for match in reversed(found):
            self.text = self.text[: match.start()] + f" {mark} " + self.text[match.end() :]
        yield from found


def said(text: str, now: datetime) -> Facts:
    """Every id, date, number and time in a text."""
    reader = _Reader(text)
    reader.ids = [match[0] for match in reader.take(_ID)]
    _read_dates(reader, now)
    _read_long_numbers(reader)
    _read_years(reader)
    _read_days(reader, now)
    _read_times(reader)
    short = (_digits(match[0]) for match in reader.take(_RUN))
    reader.numbers += [digits for digits in short if len(digits) >= _A_NUMBER]
    return Facts(tuple(reader.times), tuple(reader.dates), tuple(reader.numbers), tuple(reader.ids))


_ID = re.compile(r"\b(?:[lcm]-?\d{3,4}|opt-?\d+)\b")

# Dates.

_ISO = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})(?:t(\d{2}):(\d{2})(?::\d{2})?)?\b")
_NUMERIC = re.compile(r"(?<![\d/.-])(\d{1,2})([/.-])(\d{1,2})\2(\d{4}|\d{2})(?![\d/-])")
_MONTH_DAY = re.compile(
    rf"\b(?P<month>{_MONTH}) (?:the )?(?P<day>{_DAY}|{_CARDINAL})\b(?:,? (?P<year>{_YEAR})\b)?"
)
_DAY_MONTH = re.compile(
    rf"\b(?:the )?(?P<day>{_DAY}|{_CARDINAL}) (?P<of>of )?(?P<month>{_MONTH})"
    rf"(?:,? (?P<year>{_YEAR})\b)?"
)


_NO_YEAR = re.compile(r"(?<![\d/.-])(?!24/7)(\d{1,2})/(\d{1,2})(?![\d/])")


def _read_dates(reader: _Reader, now: datetime) -> None:
    for match in reader.take(_ISO):
        _add_date(reader, match[0], _real(int(match[1]), int(match[2]), int(match[3])))
        if match[4]:
            minutes = int(match[4]) * 60 + int(match[5])
            reader.times.append(Mention(match[0], frozenset({minutes})))
    for match in reader.take(_NUMERIC):
        a, b, year = int(match[1]), int(match[3]), _full_year(match[4], now)
        # Month first or day first: both are read.
        _add_date(reader, match[0], (*_real(year, a, b), *_real(year, b, a)))
    for match in list(_NO_YEAR.finditer(reader.text)):
        days = _real(now.year, int(match[1]), int(match[2]))
        days += _real(now.year, int(match[2]), int(match[1]))
        if days:  # "24/7" is not a date
            readings = tuple(frozenset[DateKey]({("md", d.month, d.day)}) for d in days)
            reader.dates.append(Mention(match[0], dates=readings))
    # Day first, or "the seventeenth of April nineteen eighty" would be read as April 19.
    for pattern in (_DAY_MONTH, _MONTH_DAY):
        for match in _take_dates(reader, pattern):
            month, day = _month_number(match["month"]), _day_number(match["day"])
            keys: set[DateKey] = {("md", month, day)}
            if match["year"]:
                keys.add(("y", _year_number(match["year"])))
            reader.dates.append(Mention(match[0], dates=(frozenset(keys),)))


def _take_dates(reader: _Reader, pattern: re.Pattern[str]) -> Iterator[re.Match[str]]:
    """ "May" and "march" are also verbs: "may one ask" is not the first of May."""
    found = []
    for match in pattern.finditer(reader.text):
        verb = match["month"] in ("may", "march")
        counted = re.fullmatch(_CARDINAL, match["day"]) is not None
        day_first = "of" in match.groupdict()
        if verb and not match["year"] and (counted or (day_first and not match["of"])):
            continue
        if day_first and counted and not match["of"]:  # "two November" is not a day
            continue
        found.append(match)
    for match in reversed(found):
        reader.text = f"{reader.text[: match.start()]} {_GONE} {reader.text[match.end() :]}"
    yield from found


def _month_number(text: str) -> int:
    return next(number for name, number in _MONTHS.items() if name.startswith(text.rstrip(".")[:3]))


def _full_year(text: str, now: datetime) -> int:
    if len(text) == 4:
        return int(text)
    return int(text) + (2000 if int(text) <= now.year % 100 else 1900)


def _real(year: int, month: int, day: int) -> tuple[date, ...]:
    try:
        return (date(year, month, day),)
    except ValueError:
        return ()


def _add_date(reader: _Reader, text: str, days: Sequence[date]) -> None:
    readings = tuple(
        frozenset[DateKey]({("md", day.month, day.day), ("y", day.year)}) for day in days
    )
    reader.dates.append(Mention(text, dates=readings))


_YEAR_ALONE = re.compile(rf"\b{_YEAR}\b")
_AFTER_TOMORROW = re.compile(r"\bday after tomorrow\b")
_TOMORROW = re.compile(r"\btomorrow\b")
_WEEKDAY = re.compile(rf"\b({_either(_WEEKDAYS)})s?\b|\b({_either(_WEEKDAY_SHORT)})\b")
# What makes "the first" or "the second" something else than a day of the month.
_NOT_A_DAY = (
    "and appointment attempt available call choice company detail few half item last letter lawyer"
    " line matter name names offer one opening option or part party person piece place point"
    " question sentence side slot step thing things time try two week word"
)
_ORDINAL_DAY = re.compile(
    rf"\bthe ({_ORDINAL_WORD}|\d{{1,2}}(?:st|nd|rd|th))\b"
    rf"(?! {_either(_NOT_A_DAY.split())}\b| of (?!(?:this|the|next) month))"
)


def _read_years(reader: _Reader) -> None:
    for match in reader.take(_YEAR_ALONE):
        reader.dates.append(Mention(match[0], dates=(frozenset({("y", _year_number(match[0]))}),)))


def _read_days(reader: _Reader, now: datetime) -> None:
    for pattern, days in ((_AFTER_TOMORROW, 2), (_TOMORROW, 1)):
        for match in reader.take(pattern):
            day = now.date() + timedelta(days=days)
            reader.dates.append(Mention(match[0], dates=(frozenset({("d", day)}),)))
    for match in reader.take(_WEEKDAY):
        weekday = _WEEKDAYS[match[1]] if match[1] else _WEEKDAY_SHORT[match[2]]
        reader.dates.append(Mention(match[0], dates=(frozenset({("wd", weekday)}),)))
    for match in reader.take(_ORDINAL_DAY):
        key: DateKey = ("day", _day_number(match[1]))
        reader.dates.append(Mention(match[0], dates=(frozenset({key}),)))


def day_keys(day: date, now: datetime) -> set[DateKey]:
    """Every way to say one real day. The weekday only of a day near now: a birth date must not
    allow "Thursday"."""
    keys: set[DateKey] = {("d", day), ("md", day.month, day.day), ("y", day.year)}
    if abs((day - now.date()).days) <= 366:
        keys |= {("wd", day.weekday()), ("day", day.day)}
    return keys


def read_back_keys(reading: frozenset[DateKey], now: datetime) -> set[DateKey]:
    """A date the caller said, in the other forms it may be read back in."""
    found = set(reading)
    today = now.date()
    parts = {key[0]: key[1:] for key in reading}
    days: list[date] = []
    if "d" in parts and isinstance(day := parts["d"][0], date):
        days.append(day)
    if "wd" in parts and isinstance(weekday := parts["wd"][0], int):
        ahead = (weekday - today.weekday()) % 7
        days += [today + timedelta(days=ahead or 7)]
    if "md" in parts:
        month, number = parts["md"]
        assert isinstance(month, int) and isinstance(number, int)
        year = parts["y"][0] if "y" in parts else today.year
        assert isinstance(year, int)
        days += _real(year, month, number)
    for day in days:
        found |= day_keys(day, now)
    return found


# Numbers: phones, birth dates and anything else that is read out digit by digit.

_ONE_DIGIT = _either((*list(_UNITS)[:10], "oh"))
_DIGIT_WORD = rf"(?:(?:double|triple) {_ONE_DIGIT}|oh|{_TEN} {_SMALL}|{_TEN}|{_UNIT})"
# Not part of a time, a date or an ordinal.
_NOT_A_DIGIT = r"(?![\d:/]|\s?(?:am|pm)\b|st\b|nd\b|rd\b|th\b)"
_DIGIT_TOKEN = rf"(?:(?<![\d:/])\d+{_NOT_A_DIGIT}|\b{_DIGIT_WORD}\b)"
_RUN = re.compile(rf"{_DIGIT_TOKEN}(?:[\s,.()+-]*{_DIGIT_TOKEN})*")


# Shorter than this is a count, a street number or an area code.
_A_NUMBER = 4
_A_LONG_NUMBER = 7


def _digits(text: str) -> str:
    """A run of numbers as digits: "double five" is 55, "forty two" is 42."""
    found = ""
    tokens = re.findall(r"\d+|[a-z]+", text)
    repeat = 1
    for index, token in enumerate(tokens):
        if token in ("double", "triple"):
            repeat = 2 if token == "double" else 3
            continue
        if token in _TENS:
            following = tokens[index + 1] if index + 1 < len(tokens) else ""
            compound = following in _UNITS and 0 < _UNITS[following] < 10
            found += str(_TENS[token])[0] if compound else str(_TENS[token])
        elif token == "oh":
            found += "0" * repeat
        elif token in _UNITS:
            found += str(_UNITS[token]) * repeat
        else:
            found += token
        repeat = 1
    return found


def _read_long_numbers(reader: _Reader) -> None:
    """Seven digits or more, before times are read: "five fifty five" is part of a phone number."""
    for match in reversed(list(_RUN.finditer(reader.text))):
        if len(digits := _digits(match[0])) >= _A_LONG_NUMBER:
            reader.numbers.append(digits)
            reader.text = f"{reader.text[: match.start()]} {_GONE} {reader.text[match.end() :]}"


def all_digits(text: str) -> str:
    return "".join(_digits(match[0]) for match in _RUN.finditer(normal(text)))


def dates_in_digits(number: str) -> set[date]:
    """A date said only in digits, month or day first: "04171980", "4 17 1980"."""
    found: set[date] = set()
    if not 6 <= len(number) <= 8:
        return found
    if len(number) == 8:
        found |= set(_real(int(number[:4]), int(number[4:6]), int(number[6:])))
    head, year = number[:-4], int(number[-4:])
    for cut in (1, 2):
        if head[:cut] and head[cut:] and len(head[cut:]) <= 2:
            a, b = int(head[:cut]), int(head[cut:])
            found |= {*_real(year, a, b), *_real(year, b, a)}
    return {day for day in found if day.year >= 1900}


# Times.

_MINUTES = rf"(?:oh {_SMALL}|(?:twenty|thirty|forty|fifty)(?: {_SMALL})?|{_TEEN}|ten)"
_PART = (
    r"(?: (?P<part>in the (?:morning|afternoon|evening)|this (?:morning|afternoon|evening)"
    r"|at night|tonight))?"
)
_MERIDIEM = r"(?P<half>am|pm)\b"
_CLOCK = re.compile(rf"\b(?P<hour>\d{{1,2}}):(?P<min>\d\d)(?::\d\d)?(?: ?{_MERIDIEM})?{_PART}")
_WITH_HALF = re.compile(
    rf"\b(?P<hour>{_HOUR})(?:(?:[ .:](?P<min>\d\d)| (?P<minw>{_MINUTES})))? ?{_MERIDIEM}"
)
_OCLOCK = re.compile(rf"\b(?P<hour>{_HOUR}) ?o'? ?clock(?: ?{_MERIDIEM})?{_PART}")
_PAST = re.compile(
    r"\b(?P<count>half|(?:a )?quarter|five|ten|twenty five|twenty|5|10|20|25)(?: minutes)?"
    rf" (?P<way>past|after|to|before|of|till) (?P<hour>{_HOUR})\b(?: ?{_MERIDIEM})?{_PART}"
)
_HALF_PAST = re.compile(rf"\bhalf (?P<hour>{_HOUR_WORD})\b{_PART}")
_HOUR_MINUTES = re.compile(rf"\b(?P<hour>{_HOUR_WORD}) (?P<minw>{_MINUTES})\b{_PART}")
_NAMED = re.compile(r"\b(?:(?:twelve|12) )?(?P<name>noon|midday|midnight)\b")
_IN_PART = re.compile(
    rf"\b(?P<hour>{_HOUR}) (?P<part>in the morning|in the afternoon|in the evening|at night)\b"
)
# What makes a number after "at" or "about" a count and not an hour.
_COUNTED = (
    "another attempt attempts call calls child children company day days dollars file files hour"
    " hours kids last lawyer lawyers letter letters matter matters minute minutes moment moments"
    " month months more name names of option options other others parties party people percent"
    " person point question questions quick second seconds sentence sentences short side slot slots"
    " step steps thing things time times try tries week weeks word words year years"
)
_NOT_COUNTED = rf"(?!(?: (?:or|to) {_HOUR})?[ -]{_either(_COUNTED.split())}\b)(?![\d:/])"
_AFTER_WORD = re.compile(
    r"\b(?:at|about|around|by|after|before|until|till|from)"
    rf" (?:say |maybe |exactly )?(?P<hour>{_HOUR})\b{_NOT_COUNTED}"
)
_BEFORE_WORD = re.compile(rf"\b(?P<hour>{_HOUR}) (?:works?|suits?|would work|would suit)\b")
_AROUND_WORD = re.compile(
    rf"\b(?:how (?:does|would|is|do)|is|(?:could|can|would) (?:you|he|she|they|we) do|let's say"
    rf"|shall we say|between {_HOUR} and) (?P<hour>{_HOUR})\b{_NOT_COUNTED}"
)
_BETWEEN = re.compile(rf"\bbetween (?P<hour>{_HOUR})\b(?= and {_HOUR}\b{_NOT_COUNTED})")
_ISH = re.compile(rf"\b(?P<hour>{_HOUR}) ?-?ish\b")
# "noon or one": a bare number joined to a time is a time.
_JOINED = re.compile(
    rf"{_TAKEN} ?(?:,|,? (?:or|and|then|to))(?: at)? (?P<hour>{_HOUR})\b{_NOT_COUNTED}"
)

# In this order: the longer forms first.
_TIME_FORMS = (
    _CLOCK,
    _PAST,
    _OCLOCK,
    _WITH_HALF,
    _IN_PART,
    _HALF_PAST,
    _HOUR_MINUTES,
    _NAMED,
    _AFTER_WORD,
    _BEFORE_WORD,
    _BETWEEN,
    _AROUND_WORD,
    _ISH,
    _JOINED,
    _JOINED,  # "noon, one or two"
)


def _read_times(reader: _Reader) -> None:
    for pattern in _TIME_FORMS:
        for match in list(pattern.finditer(reader.text)):
            if (times := _minutes_of_day(match)) is not None:
                reader.times.append(Mention(match[0].strip(), times))
        reader.text = pattern.sub(f" {_TAKEN} ", reader.text)


def _minutes_of_day(match: re.Match[str]) -> frozenset[int] | None:
    found = match.groupdict()
    if name := found.get("name"):
        return frozenset({0 if name == "midnight" else 12 * 60})
    hour = _small_number(found["hour"])
    minutes = _small_number((found.get("min") or found.get("minw") or "0").removeprefix("oh "))
    if match.re is _HALF_PAST:
        minutes = 30
    if count := found.get("count"):
        off = {"half": 30, "quarter": 15, "a quarter": 15}.get(count) or _small_number(count)
        if found["way"] in ("past", "after"):
            minutes = off
        else:
            hour, minutes = (hour - 1) or 12, 60 - off
    if hour > 23 or minutes > 59:
        return None
    return frozenset(h * 60 + minutes for h in _hours(hour, found.get("half"), found.get("part")))


def _hours(hour: int, half: str | None, part: str | None) -> set[int]:
    """The hours of the day that "two", "two pm" or "two in the afternoon" can be."""
    if hour > 12 or hour == 0:
        return {hour}
    morning, evening = hour % 12, hour % 12 + 12
    if half == "am" or (part and "morning" in part):
        return {morning}
    if half == "pm" or (part and ("afternoon" in part or "evening" in part)):
        return {evening}
    if part:  # at night, tonight: late or just after midnight
        return {morning} if hour in (12, 1, 2, 3, 4) else {evening}
    return {morning, evening}
