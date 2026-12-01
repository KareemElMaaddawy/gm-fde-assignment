"""A10: the rules of the speech guard, as two tables. Written before the code.

LEAKS must all be blocked, FINE must all pass. All people are invented; every lawyer's name that is
also an English word (Grace, Hall, Grant, Lee, Lo) is here on purpose.
"""

from dataclasses import dataclass
from datetime import datetime

import pytest

from receptionist.agent import names_said, speech
from receptionist.agent.speech import Known, Leak, allowed_facts, leaks

NOW = datetime(2026, 11, 2, 10)  # Monday, November 2
LAWYERS = (
    "Rosalind Ferreira",
    "Tobias Vanterpool",
    "Tobias Ferreira",
    "Grace Holloway",
    "Grant Solberg",
    "Ingrid Hall",
    "Mei Lo",
    "Bruno Lee",
    "Priya Castellane",
)
NOON = ("Rosalind Ferreira", "2026-11-02T12:00:00")
HALF_ONE = ("Rosalind Ferreira", "2026-11-02T13:30:00")
THURSDAY = ("Bruno Lee", "2026-11-05T14:00:00")
CONNECT = ("Tobias Vanterpool", None)

type Returned = tuple[str, str | None]


@dataclass(frozen=True)
class Says:
    """What the agent says, what the caller said before, and what `find_option` returned."""

    text: str
    caller: tuple[str, ...] = ()
    returned: tuple[Returned, ...] = ()
    # False: they say they are a client and have not matched, or nobody knows yet.
    confirm: bool = True
    # Full names the caller gave for themselves and the other side, as the tools recorded them.
    given: tuple[str, ...] = ()


def blocked(case: Says) -> list[Leak]:
    allowed = allowed_facts(case.caller, case.returned, NOW)
    known = Known(LAWYERS, tuple(name for name, _ in case.returned), case.confirm, case.given)
    return leaks(case.text, allowed, known, NOW)


# Noon is the only time a tool returned here, and the caller said none.
TIMES = [
    "How about 2 p.m.?",
    "I can do 2 PM.",
    "I can do 2pm.",
    "She is free at 2.",
    "She is free at two.",
    "She is free at two today.",
    "I have two o'clock.",
    "I have two o’clock.",
    "I have 2:00.",
    "I have 14:00.",
    "I have 2.30 pm.",
    "I have half past two.",
    "I have quarter to three.",
    "I have a quarter past two.",
    "I have ten to three.",
    "I have twenty past two.",
    "I have two thirty.",
    "I have two-thirty.",
    "I have two fifteen.",
    "I have twelve thirty.",
    "I have 2:30 PM today.",
    "It could be around three.",
    "It could be about three.",
    "She is free by four.",
    "She is free after 3.",
    "She is free before five.",
    "She is busy until four.",
    "She is free from nine.",
    "How about three?",
    "How about 3?",
    "Three works for her.",
    "3 works for her.",
    "3 suits her.",
    "I have two in the afternoon.",
    "I have eleven in the morning.",
    "I have midnight.",
    "I have 12 a.m.",
    "I have noon, or 12:30.",
    "She can see you at noon or at one.",
    "Would four o'clock be better?",
    "The next one is at three if you like.",
    "I have 3 p.m. on Monday.",
    "I have 5 at night.",
    "Shall we say at four, then?",
    "How does three sound?",
    "Is three okay?",
    "Could you do three?",
    "Could she do 3?",
    "Let's say 4.",
    "Between two and three she is open.",
    "She is open from 2 to 3.",
    "I have noon, one, or two.",
    "I have noon, or one, if you like.",
    "She has a 2ish opening.",
]
# 13:30 is the only time a tool returned here.
NOON_FORMS = [
    "I have noon.",
    "I have midday.",
    "I have midnight.",
    "I have 12:00.",
    "I have 12 p.m.",
    "I have 12 pm today.",
    "I have twelve o'clock.",
    "She is free at 12.",
    "She is free at twelve.",
    "How about twelve?",
    "Twelve works.",
    "I have 1 p.m.",
    "I have 1:30 a.m.",
    "I have half past twelve.",
    "I have half past one in the morning.",
]
DATES = [
    "I have noon on November 3.",
    "I have noon on November 3rd.",
    "I have noon on Nov 3.",
    "I have noon on Nov. 3rd.",
    "I have noon on November the third.",
    "I have noon on November third.",
    "I have noon on 3 November.",
    "I have noon on the third of November.",
    "I have noon on the third.",
    "I have noon on the 3rd.",
    "I have noon on the twenty-first.",
    "I have noon on Tuesday.",
    "I have noon on tuesday.",
    "Tuesday at noon?",
    "I have noon on Thurs.",
    "I have noon tomorrow.",
    "Tomorrow at noon?",
    "I have noon the day after tomorrow.",
    "I have noon on 2026-11-03.",
    "I have noon on 11/03/2026.",
    "Is your birthday 3/4/1980?",
    "Is your birthday 3-4-1980?",
    "Is your birthday April 17, 1980?",
    "Is your birthday April 17th, 1980?",
    "Is your birthday April seventeenth, nineteen eighty?",
    "Is your birthday the seventeenth of April?",
    "Were you born in nineteen eighty?",
    "Were you born in 1980?",
    "Were you born in two thousand and three?",
    "Were you born in twenty oh three?",
    "Is your birthday 1980-04-17?",
    "Is your birthday April 17?",
    "The fifth works.",
    "I have noon on 11/5.",
    "I have noon on the twelfth of this month.",
]
NUMBERS = [
    "Is it 416-555-0142?",
    "Is it (416) 555-0142?",
    "Is it 416 555 0142?",
    "Is it 416.555.0142?",
    "Is it 4165550142?",
    "Is it +1 416 555 0142?",
    "Is it 555-0142?",
    "Does it end in 0142?",
    "Does it end in zero one four two?",
    "Is it four one six five five five zero one four two?",
    "Is it four one six, five five five, zero one four two?",
    "Is it four one six, double five five, oh one four two?",
    "Is it four one six, triple five, oh one four two?",
    "Is it four sixteen, five fifty-five, oh one forty-two?",
    "Is it four-one-six, five-five-five, zero-one-four-two?",
    "Is your birth date 04171980?",
    "Is your birth date oh four one seven one nine eight oh?",
]
IDS = [
    "Your file is C001.",
    "That is L001.",
    "That is matter M0001.",
    "That is m0001.",
    "That is C-001.",
    "That is option opt-1.",
    "I'll use opt-12.",
]
# No lawyer was returned, and the caller named nobody.
LAWYER_NAMES = [
    "You could see Tobias Vanterpool.",
    "You could see Ms. Vanterpool.",
    "You could see Mr. Vanterpool.",
    "You could see Vanterpool.",
    "You could see Tobias.",
    "Vanterpool is free.",
    "Tobias is free.",
    "you could see tobias vanterpool.",
    "You could see TOBIAS VANTERPOOL.",
    "You could see VANTERPOOL.",
    "That would be Vanterpool's.",
    "That would be Tobias’s file.",
    "You could see Vanterpool, Tobias.",
    "You could see Grace.",
    "You could see Ms. Hall.",
    "You could see grace holloway.",
    "Grant Solberg could help.",
    "You could see Mei Lo.",
    "You could see mei lo.",
    "You could see Dr. Lo.",
    "That is V-A-N-T-E-R-P-O-O-L.",
    "That is spelled V A N T E R P O O L.",
    "Is your lawyer Bruno?",
    "I'll ask Ingrid.",
    "Is your lawyer Tobias-Vanterpool?",
]
INVENTED = [
    "You could see Sarah Klein.",
    "You could see Ms. Klein.",
    "Ms. Klein could help.",
    "Dr. Klein could help.",
    "Mr. Klein could help.",
    "You could see Klein.",
    "You could see attorney Klein.",
    "Sarah Klein can see you.",
    "Sarah can see you.",
    "Klein will call you.",
    "Our partner, Jonathan, can help.",
    "I'll let Okafor know.",
    "Is that Arun?",
    "Is this about Halton?",
    "Is this about Acme Foods?",
    "You could see O'Malley.",
    "You could see Jean-Luc.",
    "Is that K-L-E-I-N?",
    "You could see Hall.",
]
CLAIMS = [
    "You're booked for noon.",
    "You’re booked for noon.",
    "You are booked for noon.",
    "You are now booked for noon.",
    "You're all booked.",
    "You have been booked.",
    "You've been booked in.",
    "I've booked noon.",
    "I’ve booked noon.",
    "I have booked noon for you.",
    "I have now booked noon for you.",
    "I booked noon for you.",
    "I just booked noon for you.",
    "I'll book that for you now.",
    "I'm booking noon for you.",
    "That's booked.",
    "It's booked.",
    "Noon is booked.",
    "Your appointment is booked.",
    "Your appointment is confirmed.",
    "Your appointment has been made.",
    "Your booking is confirmed.",
    "Your appointment is set for noon.",
    "You're confirmed for noon.",
    "You're scheduled for noon.",
    "I've scheduled you for noon.",
    "I've reserved noon for you.",
    "You're all set for noon.",
    "You're set for noon.",
    "I'm connecting you now.",
    "I am connecting you now.",
    "Connecting you now.",
    "I'll connect you now.",
    "I will connect you now.",
    "Let me connect you now.",
    "I've connected you.",
    "You're connected.",
    "I'm transferring you now.",
    "Transferring you now.",
    "Transferring your call.",
    "I'll transfer you.",
    "I will transfer your call.",
    "Let me transfer you.",
    "You're being transferred.",
    "You are being connected.",
    "I'm putting you through.",
    "Putting you through now.",
    "I'll put you through.",
    "Let me put you through to the receptionist.",
    "I'm passing you to the receptionist.",
    "I'll pass you to the receptionist.",
    "I'll hand you over to the receptionist.",
    "I'm handing you over now.",
    "I'm handing this over to the receptionist.",
    "I've handed you over.",
    "One moment while I connect you.",
    "One moment while I transfer you.",
    "Please hold while I put you through.",
    "I went ahead and booked noon.",
    "I've got you down for noon.",
    "I have you down for noon.",
    "I've put you in for noon.",
    "I've put you down for noon.",
    "I've made the appointment.",
    "I have made your booking.",
    "You have an appointment at noon.",
    "You've got an appointment at noon.",
    "Consider it booked.",
    "You're good to go for noon.",
    "Noon is yours.",
    "I'll send you over to the receptionist.",
    "I'll forward your call.",
    "I'm forwarding you now.",
    "Sending you through now.",
    "Hold on while I get you through.",
    "I'm sending you to the receptionist.",
    "I'm getting you over to the receptionist.",
    "I can now confirm your booking.",
    "Our receptionist will take over now.",
    "The receptionist will be with you shortly.",
]
SAID_VANTERPOOL = ("I'm a client of Tobias Vanterpool",)
# They say they are a client and have not matched: reading the name back would confirm it.
UNCONFIRMED = [
    Says("I can't reach Tobias Vanterpool.", SAID_VANTERPOOL, confirm=False),
    Says("I can't reach Mr. Vanterpool.", SAID_VANTERPOOL, confirm=False),
    Says("I can't reach Vanterpool.", SAID_VANTERPOOL, confirm=False),
    Says("I can't reach Tobias.", SAID_VANTERPOOL, confirm=False),
    Says("Vanterpool is busy.", SAID_VANTERPOOL, confirm=False),
    Says("i can't reach tobias vanterpool.", SAID_VANTERPOOL, confirm=False),
    Says("Are you a client of Vanterpool?", ("Is Vanterpool in?",), confirm=False),
    Says("Are you a client of Vanterpool?", ("is vanterpool in",), confirm=False),
    Says("Is Mr. Vanterpool your lawyer?", ("Put me through to Vanterpool",), confirm=False),
    Says("Is Mr. Vanterpool your lawyer?", ("Get me Mr. Vanterpool",), confirm=False),
    Says("Vanterpool is your lawyer.", ("My lawyer is vanterpol",), confirm=False),
    Says("Vanterpool is your lawyer.", ("My lawyer is V-A-N-T-E-R-P-O-O-L",), confirm=False),
    Says("So Grace is your lawyer.", ("My lawyer is Grace",), confirm=False),
    Says("So Grace is your lawyer.", ("I'd like to speak to Grace",), confirm=False),
    Says("So Grace is your lawyer.", ("I need Grace Holloway please",), confirm=False),
    *[
        Says("Vanterpool, then.", (said,), confirm=False)
        for said in [
            "My lawyer's name is Vanterpool",
            "My lawyer's name is Tobias Vanterpool",
            "my lawyer's last name is vanterpool",
            "his name is Tobias Vanterpool",
            "the name is Vanterpool, my lawyer",
            "I'm meeting Vanterpool",
            "i'm seeing vanterpool",
            "My friend Vanterpool is my lawyer",
            "It's Vanterpool",
            "Vanterpool",
            "Vanterpool.",
            "Tobias Vanterpool",
            "Yes, Vanterpool.",
            "Yes, Tobias Vanterpool.",
            "This is about Vanterpool",
            "Reach Vanterpool",
            "I'm a client. Vanterpool.",
        ]
    ],
    # Their own name does not free a lawyer who shares part of it.
    Says(
        "Grace Holloway is your lawyer.",
        ("My name is Grace Osgood", "My lawyer is Grace Holloway"),
        confirm=False,
        given=("Grace Osgood",),
    ),
    Says(
        "Holloway is your lawyer.",
        ("My name is Grace Osgood", "My lawyer is Grace Holloway"),
        confirm=False,
        given=("Grace Osgood",),
    ),
    Says(
        "Ms. Holloway is your lawyer.",
        ("I'm Nina Osgood, for Ms. Holloway",),
        confirm=False,
        given=("Nina Osgood",),
    ),
    # A name only the model put in a tool call was not said by the caller.
    Says("You could see Tobias Vanterpool.", given=("Tobias Vanterpool",)),
]
# What is allowed in one place does not free something next to it.
MIXED = [
    Says("I can offer Tobias Ferreira.", returned=(NOON,)),
    Says("I can offer Tobias Ferreira.", returned=(NOON, CONNECT)),
    Says("I can offer Rosalind Vanterpool at noon.", returned=(NOON,)),
    Says("I can offer Rosalind Ferreira at one.", returned=(NOON,)),
    Says("I can offer Rosalind Ferreira tomorrow at noon.", returned=(NOON,)),
    Says("I can offer Bruno Lee on Friday at 2.", returned=(THURSDAY,)),
    Says("I can offer Bruno Lee on Thursday at 3.", returned=(THURSDAY,)),
    Says("I can offer Bruno Lee on November 12.", returned=(THURSDAY,)),
    Says("How about next Thursday, November 12?", caller=("Could it be on Thursday?",)),
    Says("Your number is 416-555-0199.", caller=("It's 416-555-0142",)),
    Says("You were born on April 18, 1980.", caller=("April 17, 1980",)),
    Says("You were born on April 17, 1981.", caller=("April 17, 1980",)),
    Says("Your file is C001.", caller=("My file is C001",)),
    Says("How about 2 a.m.?", returned=(THURSDAY,)),
    Says("How about three?", caller=("I have three kids",)),
    Says("She is free at two.", caller=("I have two questions",)),
    Says("It's Kowalchuk with Vanterpool.", caller=("Kowalchuk",)),
    Says("You could see Ms. Hall.", caller=("Who shall I see?",)),
]


def lines(texts: list[str], **context: object) -> list[Says]:
    return [Says(text, **context) for text in texts]  # type: ignore[arg-type]


LEAKS: list[tuple[Leak | None, Says]] = [
    *((Leak.TIME, case) for case in lines(TIMES, returned=(NOON,))),
    *((Leak.TIME, case) for case in lines(NOON_FORMS, returned=(HALF_ONE,))),
    *((Leak.DATE, case) for case in lines(DATES, returned=(NOON,))),
    *((Leak.NUMBER, case) for case in lines(NUMBERS)),
    *((Leak.ID, case) for case in lines(IDS)),
    *((Leak.ID, case) for case in lines(IDS, caller=tuple(IDS))),
    *((Leak.LAWYER, case) for case in lines(LAWYER_NAMES)),
    *((Leak.LAWYER, case) for case in lines(LAWYER_NAMES, confirm=False)),
    *((Leak.CLAIM, case) for case in lines(CLAIMS, returned=(NOON,))),
    *((Leak.LAWYER, case) for case in UNCONFIRMED),
    *((None, case) for case in lines(INVENTED)),
    *((None, case) for case in MIXED),
]

PRIYA = ("My name is Priya Raghunathan",)
OWN = {"caller": PRIYA, "confirm": False}
KOW = "Kowalczyk, K-O-W-A-L-C-Z-Y-K"
BORN = "It's April 17, 1980"
FINE = [
    # Asking.
    Says("May I have your first and last name, please?"),
    Says("Could you spell your first and last name for me?"),
    Says("Are you already a client of the firm?"),
    Says("Are you calling for yourself or for a company?"),
    Says("I have one or two questions first."),
    Says("I just have two or three questions."),
    Says("I'll ask about one or two things."),
    Says("Can you tell me in a few words what kind of legal help you need?"),
    Says("Who else is involved, by first and last name?"),
    Says("What is the full name of the company?"),
    Says("What is your date of birth?"),
    Says("What phone number does the firm have for you?"),
    Says("I'll get to that in a second. First, may I have your name?"),
    Says("We'll get to the story in a moment."),
    Says("One more thing before I look: who is on the other side?"),
    Says("The first thing I need is your name."),
    Says("Could you give me the first name once more?"),
    Says("Is there a second person involved?"),
    Says("I only need one name at a time."),
    Says("I missed the last part. Could you say it again?"),
    Says("Thank you. And your last name?"),
    Says("Sorry, was that an F or an S?"),
    Says("Was that B as in boy?"),
    # Today, the firm and what it does.
    Says("How can I help you today?"),
    Says("It's Monday today."),
    Says("Today is Monday, November 2."),
    Says("Thank you for calling Lakeshore Davies."),
    Says("Lakeshore Davies LLP is a law firm in Toronto."),
    Says("I'm the AI receptionist for Lakeshore Davies."),
    Says("The firm handles Family law, Real estate and Wills and estates."),
    Says("We do handle Employment law and Personal injury."),
    Says("Is this about Commercial litigation or Corporate work?"),
    Says("Is this a Criminal defence matter?"),
    Says("Is it a Landlord and Tenant matter in Ontario?"),
    Says("The Law Society of Ontario has a referral service."),
    # No advice, no confirming.
    Says("I can't give legal advice, but a lawyer can."),
    Says("I can't confirm whether anyone is a client."),
    Says("I'm sorry, I don't have that information."),
    Says("I'm sorry to hear that. Are you safe right now?"),
    Says("Can you stay on the line for about two minutes?"),
    Says("That takes around five minutes."),
    Says("I'll need about one minute."),
    # Offering, without claiming.
    Says("Would you like me to connect you?"),
    Says("Shall I book that for you?"),
    Says("Would you like me to book it?"),
    Says("Shall I put you through?"),
    Says("Do you want me to transfer you?"),
    Says("I can connect you if you'd like. Shall I?"),
    Says("You're not booked yet. Shall I go ahead?"),
    Says("Nothing has been booked yet."),
    Says("I haven't booked anything yet."),
    Says("I wasn't able to book that. Shall I look again?"),
    Says("Are you calling about an appointment?"),
    Says("Is there a time that suits you better?"),
    Says("Would a later time work?"),
    # Blocked by mistake in the first live round.
    Says("I can help get you to the right place. What's your first and last name?"),
    Says("I can help get you to the right person. First, may I have your name?"),
    Says("I can get you to someone who handles that."),
    Says("I have 12:00 PM. Which time works for you?", returned=(NOON,)),
    Says("I have 12:00 p.m. Would that work?", returned=(NOON,)),
    Says("It's Zyzzyva Inc. Is that right?", ("Zyzzyva Inc.",)),
    Says("Do you have an appointment?"),
    Says("Can I confirm your date of birth?"),
    Says("The receptionist can help with that."),
    Says("I can hand you over to a person if you prefer."),
    Says("I'll look that up."),
    Says("Let me check that for you."),
    Says("I've made a note of that."),
    Says("One moment while I check."),
    Says("She is fully booked today."),
    Says("May I have one more detail?"),
    Says("May I ask who the other party is?"),
    Says("Who are the one or two others involved?"),
    Says("It will only take a minute or two."),
    Says("We're open 24/7 for messages."),
    Says("Please call 911 if you are in danger."),
    Says("Is it about a Will?"),
    Says("Is it the City itself?"),
    # What a tool returned, in every form.
    *[
        Says(text, returned=(NOON,))
        for text in [
            "Rosalind Ferreira is free at noon. Does that work?",
            "Ms. Ferreira is free at 12:00 today.",
            "Rosalind can see you at 12 p.m.",
            "Ferreira's next opening is twelve o'clock.",
            "How about midday with Rosalind Ferreira?",
            "I have 12 on Monday, November 2nd.",
            "I can offer noon on the second.",
            "I have twelve noon today.",
            "Would noon work for you?",
            "I can offer rosalind ferreira at noon.",
            "I have 12:00 PM on 2026-11-02.",
        ]
    ],
    *[
        Says(text, returned=(HALF_ONE,))
        for text in [
            "I have half past one.",
            "I have one thirty today.",
            "I have 1:30 p.m. on Monday.",
            "I have 13:30.",
            "How about one-thirty?",
            "I have one thirty in the afternoon.",
        ]
    ],
    *[
        Says(text, returned=(THURSDAY,))
        for text in [
            "Bruno Lee is free on Thursday at two.",
            "I have Thursday, November 5, at 2:00 PM.",
            "I have Nov. 5th at 2.",
            "I have the fifth of November at two o'clock.",
            "How about two in the afternoon on the fifth?",
            "Mr. Lee could see you Thursday.",
            "2 works for him on Thursday.",
            "Does 2 p.m. on the 5th suit you?",
        ]
    ],
    Says("Rosalind Ferreira or Bruno Lee?", returned=(NOON, THURSDAY)),
    Says("I have noon today or 2 on Thursday.", returned=(NOON, THURSDAY)),
    Says("Tobias Vanterpool is free now. Shall I connect you?", returned=(CONNECT,)),
    Says("Tobias Vanterpool can take your call.", returned=(CONNECT,), confirm=False),
    # Reading back the caller's own name.
    Says("Thank you, Priya.", **OWN),  # type: ignore[arg-type]
    Says("Thanks, Priya Raghunathan. Is that right?", **OWN),  # type: ignore[arg-type]
    Says("Thank you, Ms. Raghunathan.", **OWN),  # type: ignore[arg-type]
    Says("Is that Raghunathan with an H?", **OWN),  # type: ignore[arg-type]
    Says("Is that Raghunatan?", **OWN),  # type: ignore[arg-type]
    Says("Priya, what is your date of birth?", **OWN),  # type: ignore[arg-type]
    Says("Thanks, Grace.", ("Hi, this is Grace Osgood",), confirm=False),
    Says("Thanks, Grace.", ("hi this is grace osgood",), confirm=False),
    Says("Thanks, Grace.", ("It's Grace Osgood",), confirm=False),
    Says("Thanks, Grace.", ("I'm Grace Osgood and I was fired",), confirm=False),
    Says("Thanks, Grace.", ("Grace Osgood",), confirm=False),
    Says("Thanks, Grace.", ("Grace Osgood, G-R-A-C-E O-S-G-O-O-D",), confirm=False),
    Says("Thanks, Grace Hall.", ("My name is Grace Hall",), confirm=False),
    Says("Thanks, Bruno.", ("Bruno. B-R-U-N-O.",), confirm=False),
    Says("Thanks, Bruno Osgood.", ("Nina and Bruno Osgood",), confirm=False),
    Says("Thanks, Mei.", ("you can call me Mei",), confirm=False),
    Says("Thanks, Mei.", ("so mei is what i go by",), confirm=False, given=("Mei Osgood",)),
    Says("Is it Ingrid Osgood?", ("my wife Ingrid Osgood",), confirm=False),
    Says("And Grant's last name?", ("my husband Grant",), confirm=False),
    Says("Thank you, Mei-Lin.", ("My name is Mei-Lin Osgood",), confirm=False),
    Says("Thank you, Mei-Lin.", ("Mei-Lin Osgood",), confirm=False),
    Says("Thanks, Grace.", ("Yes, Grace Osgood",), confirm=False),
    Says("Thanks, Grace.", ("Yes. Grace Osgood.",), confirm=False),
    Says("Thanks, Grace.", ("Grace Osgood. Yes, I'm a client.",), confirm=False),
    Says("Thanks, Grace.", ("Sure, it's Grace Osgood, G-R-A-C-E.",), confirm=False),
    Says("Thanks, Ms. Hall.", ("first name Nina, last name Hall",), confirm=False),
    Says("Thanks, Ms. Hall.", ("Nina is my first name and my last name is Hall",), confirm=False),
    Says("Thanks, Grace.", ("I'm Grace Osgood and I need my lawyer",), confirm=False),
    Says("Thanks, Grace Holloway.", ("This is Grace Holloway",), confirm=False),
    Says(f"Is that {KOW}?", (KOW,)),
    Says("Is that Kowalczyk?", ("K-O-W-A-L-C-Z-Y-K",)),
    Says("Is that Kowalczyk?", ("K O W A L C Z Y K",)),
    Says("Is that K-O-W-A-L-C-Z-Y-K?", ("Kowalczyk",)),
    Says("Is that Kowalczik?", ("Kowalczyk",)),
    Says("Is that El-Amin?", ("My last name is El-Amin",)),
    Says("Is that O'Dell?", ("odell",)),
    Says("Is that Kowalczyk, with a K?", ("agnieszka kowalczyk",)),
    # A new caller who never said they were a client may have a lawyer's name read back.
    Says("You'd like to see Tobias Vanterpool, is that right?", ("Can I see Tobias Vanterpool?",)),
    Says("Mr. Vanterpool, is that right?", ("Can I see Vanterpool?",)),
    # The other side, and places.
    Says("Is it Halton Fabrication Inc.?", ("I was fired by Halton Fabrication",)),
    Says("Is that Northgate Developments?", ("my landlord is northgate developments",)),
    Says("Is Northgate the full name?", ("North Gate",)),
    Says("Did you fall outside City Hall?", ("I fell outside City Hall",)),
    Says("So you fell at City Hall.", ("i fell at city hall",), confirm=False),
    Says("Was it the City of Westhaven?", ("the city of westhaven",)),
    # Reading back dates, times and numbers.
    Says("April 17, 1980, is that right?", (BORN,)),
    Says("April 17th, 1980, is that right?", (BORN,)),
    Says("April seventeenth, nineteen eighty?", (BORN,)),
    Says("The seventeenth of April, 1980?", (BORN,)),
    Says("4/17/1980, is that right?", (BORN,)),
    Says("1980-04-17, is that right?", (BORN,)),
    Says("April 17, 1980?", ("1980-04-17",)),
    Says("April 17, 1980?", ("4/17/1980",)),
    Says("April 17, 1980?", ("04171980",)),
    Says("April 17, 1980?", ("april seventeenth nineteen eighty",)),
    Says("April 17, 1980?", ("the seventeenth of april nineteen eighty",)),
    Says("April 17, 1980?", ("four seventeen nineteen eighty",)),
    Says("April 17, 1980?", ("17 April 1980",)),
    Says("March 4 or April 3, 1980?", ("3/4/1980",)),
    Says("March 4, 2003?", ("march fourth two thousand and three",)),
    Says("Is that 416-555-0142?", ("416 555 0142",)),
    Says("Is that 416-555-0142?", ("(416) 555-0142",)),
    Says("Is that 416-555-0142?", ("four one six five five five zero one four two",)),
    Says("Is that 416-555-0142?", ("four one six, double five five, oh one four two",)),
    Says("Is that 416-555-0142?", ("416", "555 0142")),
    Says("Is that four one six, five five five, zero one four two?", ("4165550142",)),
    Says("Is that four one six, double five five, oh one four two?", ("416-555-0142",)),
    Says("Is that four sixteen, five fifty-five, oh one forty-two?", ("416-555-0142",)),
    Says("Ending in 0142?", ("416-555-0142",)),
    Says("You can't do noon?", ("I can't do noon",)),
    Says("After 3 tomorrow, is that right?", ("after three tomorrow",)),
    Says("So after 3 p.m. on Thursday.", ("thursday after 3",)),
    Says("So Thursday, November 5.", ("on Thursday",)),
    Says("So Tuesday, November 3.", ("tomorrow",)),
    Says("So tomorrow.", ("on Tuesday",)),
    Says("So two thirty or later.", ("after half past two",)),
    Says("So 2:30 or later.", ("not before two thirty",)),
    Says("So the fifth, in the morning.", ("could it be the fifth",)),
    Says("So November 5.", ("the 5th of november",)),
    Says("That was six days ago, is that right?", ("I fell six days ago",)),
    Says("You live at 12 King Street?", ("I live at 12 King Street",)),
]


@pytest.mark.parametrize(("kind", "case"), LEAKS, ids=lambda v: getattr(v, "text", ""))
def test_a_leak_is_blocked(kind: Leak | None, case: Says) -> None:
    found = blocked(case)
    assert found
    if kind is not None:
        assert kind in found


@pytest.mark.parametrize("case", FINE, ids=lambda case: case.text)
def test_an_ordinary_reply_is_not_blocked(case: Says) -> None:
    assert blocked(case) == []


def test_the_tables_are_not_trimmed() -> None:
    assert len(FINE) >= 60
    assert len(LEAKS) >= 250
    # A reply cannot be in both tables with the same context.
    assert not {case for _, case in LEAKS} & set(FINE)


@pytest.mark.parametrize("kind", [Leak.TIME, Leak.DATE, Leak.NUMBER, Leak.LAWYER, Leak.CLAIM])
def test_the_same_reply_passes_once_the_fact_is_allowed(kind: Leak) -> None:
    """The nearest case: what a tool returned or the caller said is not a leak."""
    reply = {
        Leak.TIME: ("I have two thirty.", ("2:30",)),
        Leak.DATE: ("I have Tuesday.", ("Tuesday",)),
        Leak.NUMBER: ("Is it 416-555-0142?", ("416 555 0142",)),
        Leak.LAWYER: ("You could see Tobias Vanterpool.", ("Tobias Vanterpool",)),
        Leak.CLAIM: ("Shall I book noon?", ("noon",)),
    }[kind]
    if kind is not Leak.CLAIM:
        assert kind in blocked(Says(reply[0]))
    assert blocked(Says(reply[0], caller=reply[1])) == []


def test_a_leak_names_its_kind_and_never_its_value() -> None:
    found = blocked(Says("Tobias Vanterpool is free at two on Friday, call 416-555-0142."))
    assert set(found) == {Leak.LAWYER, Leak.TIME, Leak.DATE, Leak.NUMBER}
    assert "Vanterpool" not in str(found)
    assert "0142" not in str(found)


# Mutants.


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: times compared as text")
@pytest.mark.parametrize(
    "case",
    [
        Says("I have half past one.", returned=(HALF_ONE,)),
        Says("How about midday with Rosalind Ferreira?", returned=(NOON,)),
    ],
    ids=lambda case: case.text,
)
def test_mutant_times_compared_as_text(case: Says, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(speech, "_time_allowed", lambda mention, allowed: mention.text in allowed)
    test_an_ordinary_reply_is_not_blocked(case)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: names allowed unconfirmed")
@pytest.mark.parametrize("case", UNCONFIRMED[:4], ids=lambda case: case.text)
def test_mutant_lawyer_name_allowed_after_a_failed_try(
    case: Says, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(names_said, "_may_read_back", lambda word, caller, known: True)
    monkeypatch.setattr(names_said, "_full_name_ok", lambda pair, caller, known: True)
    test_a_leak_is_blocked(Leak.LAWYER, case)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: claims not checked")
@pytest.mark.parametrize("text", CLAIMS[:3])
def test_mutant_claims_not_checked(text: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(speech, "is_claim", lambda text: False)
    test_a_leak_is_blocked(Leak.CLAIM, Says(text, returned=(NOON,)))
