"""Scripted lines. Code speaks these, never the model."""

from collections.abc import Mapping

from receptionist.data.repositories import Recorded
from receptionist.domain.model import Outcome, Reason

GREETING = (
    "Hello, you've reached Lakeshore Davies. Anything you share on this call is kept confidential. "
    "How can I help you today?"
)
TECHNICAL_LINE = "I'm sorry, I'm having a technical problem. Could you say that again, please?"
STILL_THERE = "Are you still there?"
# The same whatever the reason, so a refusal says nothing about why.
HANDOVER_LINE = "I'll have our receptionist help you with this. One moment, please."
DANGER_LINE = (
    "If anyone is in danger, please hang up and call 911 now. "
    "I'm also passing you to our receptionist."
)
REDIRECT_LINE = (
    "I'm sorry, that isn't something our firm handles. The Law Society of Ontario's referral "
    "service can help you find a lawyer who does."
)
GOODBYE = "Thank you for calling Lakeshore Davies. Goodbye."


def failed_line(danger: bool) -> str:
    """What is said when a run gave no reply. Whoever is in danger hears 911 instead."""
    return DANGER_LINE if danger else TECHNICAL_LINE


def outcome_line(recorded: Recorded, lawyer_names: Mapping[str, str]) -> str:
    """The line of the outcome in the row, never of the one that was asked for."""
    lawyer = lawyer_names.get(recorded.lawyer_id or "", "")
    match recorded.outcome:
        case Outcome.CONNECT:
            return f"I'm connecting you with {lawyer} now. One moment, please."
        case Outcome.BOOK:
            assert recorded.slot is not None
            start = recorded.slot.start
            return (
                f"You're booked with {lawyer} on {start:%A, %B} {start.day} at {start:%-I:%M %p}."
            )
        case Outcome.REDIRECT:
            return REDIRECT_LINE
        case Outcome.HANDOVER:
            return DANGER_LINE if recorded.reason is Reason.DANGER else HANDOVER_LINE
