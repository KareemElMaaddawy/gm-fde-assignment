"""A7: one request combines tools, reasoning effort and `require_parameters`."""

import pytest
from langchain_core.tools import tool

from receptionist.agent.model import build_model
from receptionist.settings import Effort, get_settings

pytestmark = pytest.mark.live


@tool
def lookup(name: str) -> str:
    """Look up a caller's file by name."""
    return "found"


@pytest.mark.parametrize("effort", ["low", "none"])
async def test_tools_and_effort_in_one_request(effort: Effort) -> None:
    model = build_model(get_settings(), effort).bind_tools([lookup])

    reply = await model.ainvoke("Use the lookup tool to find the file for Sam Lee.")

    print(f"effort={effort} tool_calls={reply.tool_calls} usage={reply.usage_metadata}")
    assert [c["name"] for c in reply.tool_calls] == ["lookup"]
