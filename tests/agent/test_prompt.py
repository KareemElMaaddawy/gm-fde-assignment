"""A14: the system prompt is the spec's, filled in, with nobody's name in it."""

import re
from datetime import datetime
from pathlib import Path

import pytest

from receptionist.agent.prompt import PROMPT, system_prompt
from receptionist.domain.model import Area
from tests.agent.firm import CLIENTS, LAWYERS, MATTERS, NOW, Talk

SPEC = Path(__file__).parents[2] / "docs" / "spec.md"


def test_it_is_word_for_word_the_spec() -> None:
    section = SPEC.read_text().split("### 6.3 System prompt", 1)[1]
    block = re.search(r"```\n(.*?)```", section, re.DOTALL)
    assert block is not None
    assert block[1] == PROMPT


def test_the_moment_is_the_frozen_one() -> None:
    prompt = system_prompt(datetime(2026, 11, 2, 10), [Area.FAMILY])
    assert "It is Monday, November 2, 2026, 10:00 AM." in prompt
    assert "Tuesday, November 3, 2026, 2:30 PM" in system_prompt(
        datetime(2026, 11, 3, 14, 30), [Area.FAMILY]
    )


async def test_the_model_gets_the_moment_and_the_areas_of_active_lawyers(talk: Talk) -> None:
    await talk.say("Hello", "How can I help?")
    prompt = talk.model.requests[0][0].text
    assert "It is Monday, November 2, 2026, 10:00 AM." in prompt
    # Esme Ostrander, the only criminal lawyer, is on leave.
    assert "The firm handles only: Employment law, Family law, Wills and estates." in prompt
    assert "Criminal" not in prompt
    assert "{" not in prompt


async def test_it_holds_no_client_or_lawyer_name(talk: Talk) -> None:
    await talk.say("Hello", "How can I help?")
    prompt = talk.model.requests[0][0].text.lower()
    names = [row[1] for row in LAWYERS] + [row[1] for row in CLIENTS] + [row[-1] for row in MATTERS]
    names += [row[4] for row in CLIENTS if row[4]]
    words = {word for name in names for word in name.lower().strip(".").split() if len(word) > 3}
    assert [word for word in words if word in prompt] == []


@pytest.mark.parametrize("when", [NOW, datetime(2026, 11, 13, 16, 59)])
def test_it_does_not_grow_with_the_firm(when: datetime) -> None:
    assert len(system_prompt(when, list(Area))) < 2_500
