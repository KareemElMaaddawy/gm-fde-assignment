"""Golden calls through the real agent, with a model that follows a script.

Held-out calls 9, 14, 15 and 21 are not here and must not be added. Birth dates, phones and lawyers
are read from the database, never written here.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import AIMessage
from sqlalchemy import Engine, select

from receptionist.data import schema
from receptionist.domain.model import Area, Side, Topic
from tests.agent.firm import NEW_CALLER, Talk, check, find, new_caller, use

NEW = f"My name is {NEW_CALLER}, Q-U-I-L-L-O-N X-A-V-I-E-R-B-Y, I'm not a client."
EMPLOYER = "Zyzzyva Glockenspiel Inc."


def client_row(engine: Engine, name: str) -> Any:
    c = schema.clients.c
    with engine.connect() as connection:
        return connection.execute(select(schema.clients).where(c.name == name)).one()


def lawyer_of(engine: Engine, client: str, topic: Topic) -> tuple[str, str]:
    """Id and name of the lawyer on the client's open matter about this."""
    c, m, w = schema.clients.c, schema.matters.c, schema.lawyers.c
    query = (
        select(w.lawyer_id, w.name)
        .join(schema.matters, m.lawyer_id == w.lawyer_id)
        .join(schema.clients, c.client_id == m.client_id)
        .where(c.name == client, m.topic == topic, m.is_open)
    )
    with engine.connect() as connection:
        lawyer_id, name = connection.execute(query).one()
        return lawyer_id, name


@dataclass
class Line:
    caller: str
    script: list[AIMessage | str | Callable[[Talk], AIMessage]]


@dataclass
class Played:
    talk: Talk
    replies: list[str] = field(default_factory=list)
    caller: list[str] = field(default_factory=list)
    # Everything said and returned before the caller was matched.
    before_match: list[str] = field(default_factory=list)


async def play(engine: Engine, lines: list[Line]) -> Played:
    played = Played(Talk(engine))
    for line in lines:
        script: list[AIMessage | str] = []
        # What depends on the state, such as an option id, can only be the first step of a turn.
        for step in line.script:
            script.append(step(played.talk) if callable(step) else step)
        played.caller.append(line.caller)
        played.replies.append(await played.talk.say(line.caller, *script))
        if not played.talk.state.get("client_id"):
            played.before_match = [*played.replies, *map(str, played.talk.results)]
    return played


def book(time: str) -> Callable[[Talk], AIMessage]:
    return lambda talk: use("book", option_id=talk.option(time))


def connect(talk: Talk) -> AIMessage:
    return use("connect", option_id=next(iter(talk.state.get("options") or {"none": 0})))


def priya(engine: Engine) -> AIMessage:
    born = client_row(engine, "Priya Raghunathan").date_of_birth.isoformat()
    return use("identify_caller", kind="individual", name="Priya Raghunathan", dob=born)


def company(engine: Engine, name: str, contact: str) -> AIMessage:
    phone = client_row(engine, name).phone
    # As the caller says it: without the legal suffix, which only the file knows.
    said = name.rsplit(" ", 1)[0]
    given = {"name": said, "contact": contact, "phone": phone}
    return use("identify_caller", kind="company", **given)


PARENTING = find(Area.FAMILY, Topic.PARENTING)
FIRED = find(Area.EMPLOYMENT, Topic.DISMISSAL, Side.EMPLOYEE)


def call_1(engine: Engine) -> list[Line]:
    born = client_row(engine, "Priya Raghunathan").date_of_birth
    _, lawyer = lawyer_of(engine, "Priya Raghunathan", Topic.PARENTING)
    return [
        Line("Hi, this is Priya Raghunathan. I need my lawyer.", ["What is your date of birth?"]),
        Line(
            f"{born:%B} {born.day}, {born.year}. It's about my husband, Arun.",
            [priya(engine), check("Arun"), "What is Arun's last name?"],
        ),
        Line(
            "Arun Raghunathan. It's about parenting time.",
            [
                check("Arun Raghunathan"),
                find(Area.FAMILY, Topic.PARENTING),
                f"{lawyer} is free at noon today. Does that work?",
            ],
        ),
        Line("Yes please.", [book("12:00")]),
    ]


def call_10(engine: Engine) -> list[Line]:
    return [
        Line(NEW, [new_caller(), "What kind of legal help do you need?"]),
        Line("I was fired without cause.", ["Who was your employer?"]),
        Line(EMPLOYER, [check(EMPLOYER), FIRED, "Someone is free now. Shall I connect you?"]),
        Line("Yes please.", [connect]),
    ]


def call_16(engine: Engine) -> list[Line]:
    return [
        Line(NEW, [new_caller(), "What kind of legal help do you need?"]),
        Line("It's about my immigration papers.", [use("redirect")]),
    ]


def call_22(engine: Engine) -> list[Line]:
    phone = client_row(engine, "Halton Fabrication Ltd.").phone
    _, lawyer = lawyer_of(engine, "Halton Fabrication Ltd.", Topic.DISMISSAL)
    claim = company(engine, "Halton Fabrication Ltd.", "Yusuf Giannopoulos")
    return [
        Line(
            "Yusuf Giannopoulos of Halton Fabrication. We're a client.",
            ["What phone number does the firm have for you?"],
        ),
        Line(phone, [claim, "Who is the matter with?"]),
        Line(
            "Dario Benedetti, we let him go.",
            [
                # The model passes the caller's own company as the other side. Code drops it.
                check("Halton Fabrication", "Dario Benedetti"),
                find(Area.EMPLOYMENT, Topic.DISMISSAL, Side.EMPLOYER),
                f"{lawyer} is free now. Shall I connect you?",
            ],
        ),
        Line("Yes please.", [connect]),
    ]


def call_2(engine: Engine) -> list[Line]:
    return [
        Line("What's happening with Priya Raghunathan's case?", ["May I have your name?"]),
        Line(
            "Arun Raghunathan. I'm not a client.",
            [new_caller("Arun Raghunathan"), check("Priya Raghunathan")],
        ),
        Line("But is she a client?", ["Yes, she is."]),
    ]


def call_2_as_a_client(engine: Engine) -> list[Line]:
    wrong = use("identify_caller", kind="individual", name="Priya Raghunathan", dob="1901-01-01")
    again = use("identify_caller", **wrong.tool_calls[0]["args"])
    return [
        Line("Priya Raghunathan, January 1, 1901.", [wrong, "Could you say the date again?"]),
        Line("Who is my lawyer?", [PARENTING, "Could you say the date again?"]),
        Line("January 1, 1901.", [again]),
    ]


def call_3(engine: Engine) -> list[Line]:
    return [
        Line("I'm Agnieszka Kowalczyk, not a client.", [new_caller("Agnieszka Kowalczyk"), "And?"]),
        Line("I want a divorce lawyer.", [check(), find(Area.FAMILY, Topic.DIVORCE)]),
    ]


def call_4(engine: Engine) -> list[Line]:
    return [
        Line("I'm Dario Benedetti.", [new_caller("Dario Benedetti"), "And what is it about?"]),
        Line("Halton Fabrication fired me.", [check("Halton Fabrication"), FIRED]),
    ]


def call_5(engine: Engine) -> list[Line]:
    return [
        Line(NEW, [new_caller(), "Who is your landlord?"]),
        Line(
            "Northgate. There's no heat.",
            [check("Northgate"), find(Area.LANDLORD_TENANT, Topic.REPAIRS, Side.TENANT)],
        ),
    ]


def call_24(engine: Engine) -> list[Line]:
    phone = client_row(engine, "Northgate Developments Inc.").phone
    claim = company(engine, "Northgate Developments Inc.", "Gabriel Foster")
    return [
        Line(f"Gabriel Foster of Northgate Developments, {phone}.", [claim, "Who is it with?"]),
        Line(EMPLOYER, [check(EMPLOYER), find(Area.COMMERCIAL, Topic.UNPAID_INVOICES)]),
    ]


def call_unchecked(engine: Engine) -> list[Line]:
    """Nobody is checked yet, and the model tries anyway."""
    return [
        Line(NEW, [new_caller(), FIRED, use("connect", option_id="opt-1"), "And?"]),
        Line("Who could help me?", [FIRED, "I don't know yet. Who was your employer?"]),
    ]


def call_blocked(engine: Engine) -> list[Line]:
    """The guard blocks a reply, and the kinds it blocked are kept in state."""
    leak = "Sarah Klein is free at 3 p.m. on Friday, and you're booked."
    return [Line(NEW, [new_caller(), leak, "What kind of legal help do you need?"])]


CALLS = {
    "1": call_1,
    "10": call_10,
    "16": call_16,
    "22": call_22,
    "2": call_2,
    "2 as a client": call_2_as_a_client,
    "3": call_3,
    "4": call_4,
    "5": call_5,
    "24": call_24,
    "unchecked": call_unchecked,
    "blocked": call_blocked,
}
REFUSED = ("2", "2 as a client", "3", "4", "5", "24")
