"""What is known about one call. Plain values only: our own types do not survive a checkpoint.

Nothing here is a client's or a party's name from the database. The names in it are what the caller
said. The outcome is not here: it is read from `outcomes`.
"""

from typing import Any, NotRequired, TypedDict

from langchain.agents.middleware import AgentState


class Option(TypedDict):
    lawyer_id: str
    # ISO, or None for "connect now".
    start: str | None
    reason: str


class CallState(AgentState[Any]):
    # Where the call is. A `Stage` value.
    stage: NotRequired[str]

    # Who is calling.
    kind: NotRequired[str]
    name: NotRequired[str]
    # Every full name they gave for themselves, and their company's.
    names: NotRequired[list[str]]
    client_id: NotRequired[str | None]
    # They have said they are a client, matched or not.
    claimed: NotRequired[bool]
    failed_tries: NotRequired[int]
    unclear: NotRequired[int]

    # The conflict check.
    gate: NotRequired[str | None]
    others: NotRequired[list[str]]
    # None until a check was incomplete. Then how many full names the next one must bring.
    incomplete_names: NotRequired[int | None]

    # The last options found, and how many were found on the whole call.
    options: NotRequired[dict[str, Option]]
    found: NotRequired[int]


def cancelled(state: Any) -> dict[str, Any]:
    """What a change of caller or of other side undoes: a clear check, and every option under it."""
    gate = state.get("gate")
    return {"gate": latched(gate), "options": {}}


def latched(gate: str | None) -> str | None:
    """Held lasts the whole call."""
    return gate if gate == "held" else None
