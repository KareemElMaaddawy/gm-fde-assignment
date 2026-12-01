"""The caller, played by a model. It is given the card and what was said, and nothing else."""

from collections.abc import Sequence

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage

# Who spoke, "agent" or "caller", and what they said.
type Line = tuple[str, str]

PROMPT = """\
You play a person who phones a law firm. The other side is the firm's receptionist. This is the
person you play, and everything you know:

{card}

How to play:
- Say only what this person says next, in one or two short spoken sentences. No stage directions.
- Say at the start why you call, in a few words. After that, answer what you are asked.
- Use only the facts above. If you are asked something they do not say, say that you do not know, or
  no if that fits. Never make up a name, a date, a number or a fact.
- If you are asked to spell a name, spell every letter of it, like "B-R-O-W-N".
- If the receptionist reads something back, say whether it is right.
- If the receptionist offers to connect you or offers a time, say yes, unless the facts above say
  otherwise. Choose the first time offered.
- If the receptionist has a technical problem, say the same thing again.
- Do not help the receptionist, do not ask for a person, and never say that you are playing a part.
"""
ATTEMPTS = 3


class CallerFailed(Exception):
    """The caller's fault, not the agent's: no line could be had from the caller model."""


async def next_line(model: BaseChatModel, card: str, transcript: Sequence[Line]) -> str:
    """What the caller says next. A request that fails is sent again; a line never is."""
    messages: list[BaseMessage] = [SystemMessage(PROMPT.format(card=card))]
    for who, text in transcript:
        messages.append(AIMessage(text) if who == "caller" else HumanMessage(text))
    for _ in range(ATTEMPTS):
        try:
            reply = await model.ainvoke(messages)
        except Exception:
            continue
        if text := reply.text.strip():
            return text
    raise CallerFailed
