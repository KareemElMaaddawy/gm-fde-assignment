"""The tools. The model extracts, and everything is decided here and in `domain`.

Hiding a tool from the model does not stop it from running, so each one checks for itself that it
may. Results are facts as JSON, never a client's or a party's name, and never a sentence to speak.
"""

import json
from collections.abc import Callable, Sequence
from datetime import date, datetime
from typing import Annotated, Any

from langchain.tools import ToolRuntime
from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool, tool
from langgraph.types import Command
from pydantic import Field, NaiveDatetime

from receptionist.agent import writes
from receptionist.agent.context import CallContext
from receptionist.agent.firm import Firm
from receptionist.agent.stages import Stage, allowed, current, move
from receptionist.agent.state import CallState, Option, cancelled, latched
from receptionist.agent.writes import shielded
from receptionist.data.repositories import Event, Recorded
from receptionist.domain.conflict import check_conflict as run_check
from receptionist.domain.conflict import drop_own_company
from receptionist.domain.decide import decide
from receptionist.domain.identity import FAILED_TRIES, identify
from receptionist.domain.lawyers import who
from receptionist.domain.matching import suitable
from receptionist.domain.matters import which_matter
from receptionist.domain.model import (
    SIDES,
    Area,
    Caller,
    CallerKind,
    Case,
    Claim,
    CompanyClaim,
    Decision,
    Gate,
    HandoverReason,
    IndividualClaim,
    Match,
    MatterStatus,
    Need,
    NewClaim,
    Outcome,
    Ranked,
    Reason,
    Relation,
    Side,
    Topic,
    Urgency,
    VerifiedClient,
)
from receptionist.domain.names import ATTEMPTS, full_name, incomplete, words
from receptionist.domain.topics import mismatch

# A plain alias, not a `type` statement: LangChain would no longer see that it is injected, and the
# schema sent to the model would hold it.
Runtime = ToolRuntime[CallContext, CallState]


class Desk:
    """One tool call: the state before it, and how it reads, writes and answers."""

    def __init__(self, firm: Firm, runtime: Runtime) -> None:
        self.firm = firm
        self.state = runtime.state
        self.context = runtime.context
        self.call_id = runtime.context.call_id
        self._tool_call_id = runtime.tool_call_id

    async def read[T](self, call: Callable[..., T], *args: Any) -> T:
        return await writes.in_thread(call, *args)

    async def write[T](self, call: Callable[..., T], *args: Any) -> T:
        return await shielded(writes.in_thread(call, *args))

    async def log(self, *events: Event) -> None:
        for kind, data in events:
            await self.write(self.firm.repository.log, self.call_id, kind, data, self.firm.now)

    async def over(self) -> bool:
        """The call has an outcome, so nothing but a handover may happen."""
        return await self.read(self.firm.repository.outcome, self.call_id) is not None

    def answer(self, result: dict[str, Any], **update: Any) -> Command[Any]:
        message = ToolMessage(json.dumps(result), tool_call_id=self._tool_call_id)
        return Command(update={**update, "messages": [message]})

    def missing(self, what: str, **update: Any) -> Command[Any]:
        return self.answer({"missing": what}, **update)

    async def move(self, to: Stage) -> dict[str, Any]:
        return await move(self.firm, self.call_id, self.state, to)

    async def hand_over(
        self, reason: Reason, events: Sequence[Event], result: str, **update: Any
    ) -> Command[Any]:
        """The handover is written, whoever decided it, and the call wraps up."""
        repository, context = self.firm.repository, self.context

        def save() -> None:
            repository.hand_over(self.call_id, reason, self.firm.now, list(events))
            # With the write, not after it: a run cut off here still finishes the write.
            context.danger = context.danger or reason is Reason.DANGER

        await self.write(save)
        return self.answer({"result": result}, **update, **await self.move(Stage.WRAP_UP))

    def may_search(self) -> str | None:
        """What is missing before the conflict check, if anything. A failed try blocks until they
        match, say they are new, or fail again."""
        if self.state.get("client_id") or self.state.get("kind") == CallerKind.NEW:
            return None
        return "identify_caller: the caller has not matched, and has not said they are new"

    def may_act(self) -> str | None:
        if missing := self.may_search():
            return missing
        if self.state.get("gate") != Gate.CLEAR:
            return "check_conflict: it is not clear"
        return None


OVER: dict[str, Any] = {"result": "over", "missing": "nothing: this call has its outcome"}


# Who is calling.


async def _identify_caller(
    desk: Desk,
    kind: CallerKind,
    name: str,
    dob: date | None,
    contact: str | None,
    phone: str | None,
) -> Command[Any]:
    if await desk.over():
        return desk.answer(OVER)
    if kind is CallerKind.NEW_COMPANY:
        event = _identified(kind, Match.NONE)
        return await desk.hand_over(Reason.NEW_COMPANY, [event], "none", kind=kind.value)

    state = desk.state
    claimed = state.get("claimed", False) or kind is not CallerKind.NEW
    update: dict[str, Any] = {**cancelled(state), "claimed": claimed}
    if kind is CallerKind.COMPANY and not name.strip():
        return desk.missing("the company's name", **update)
    if kind is CallerKind.COMPANY and not (contact or "").strip():
        return desk.missing("the first and last name of the company's contact", **update)
    person = (contact or "") if kind is CallerKind.COMPANY else name
    if full_name(person) is None:
        return await _name_unclear(desk, kind, update)

    given = [person, name] if kind is CallerKind.COMPANY else [person]
    update |= {
        "kind": kind.value,
        "name": person,
        "names": _with(state.get("names", []), given),
        "client_id": None,
    }
    match kind:
        case CallerKind.INDIVIDUAL if dob is None:
            return desk.missing("the date of birth", **update)
        case CallerKind.COMPANY if not (phone or "").strip():
            return desk.missing("the phone number", **update)
        case CallerKind.INDIVIDUAL:
            assert dob is not None
            return await _matched(desk, kind, IndividualClaim(name, dob), update)
        case CallerKind.COMPANY:
            return await _matched(desk, kind, CompanyClaim(name, person, phone or ""), update)
        case _:
            return await _matched(desk, kind, NewClaim(name), update)


async def _name_unclear(desk: Desk, kind: CallerKind, update: dict[str, Any]) -> Command[Any]:
    update["unclear"] = desk.state.get("unclear", 0) + 1
    event: Event = ("identified", {"kind": kind.value, "match": "name_unclear"})
    if update["unclear"] >= ATTEMPTS:
        return await desk.hand_over(Reason.NAME_UNCLEAR, [event], "name_unclear", **update)
    await desk.log(event)
    return desk.answer({"result": "name_unclear"}, **update)


async def _matched(
    desk: Desk, kind: CallerKind, claim: Claim, update: dict[str, Any]
) -> Command[Any]:
    state = desk.state
    records = await desk.read(desk.firm.repository.client_records)
    identity = identify(claim, records, desk.firm.limits)
    update["client_id"] = identity.client_id
    if _same_caller(state, update):
        # Nothing about the caller changed, so nothing found for them is undone.
        for key in cancelled(state):
            del update[key]
    event = _identified(kind, identity.match, identity.client_id)
    if identity.failed:
        update["failed_tries"] = state.get("failed_tries", 0) + 1
        if update["failed_tries"] >= FAILED_TRIES:
            reason = Reason.IDENTITY_FAILED
            return await desk.hand_over(reason, [event], identity.match.value, **update)
    await desk.log(event)
    if update["client_id"] or kind is CallerKind.NEW:
        update |= await desk.move(Stage.IDENTIFY_MATTER)
    return desk.answer({"result": identity.match.value}, **update)


def _same_caller(state: CallState, update: dict[str, Any]) -> bool:
    """Only for a caller who is settled: matched, or new and under the same names."""
    if update["client_id"]:
        return bool(state.get("client_id") == update["client_id"])
    return (
        update["kind"] == CallerKind.NEW
        and state.get("kind") == CallerKind.NEW
        and state.get("names", []) == update["names"]
    )


def _identified(kind: CallerKind, match: Match, client_id: str | None = None) -> Event:
    return ("identified", {"kind": kind.value, "match": match.value, "client_id": client_id})


def _with(names: Sequence[str], more: Sequence[str]) -> list[str]:
    """The names and those of `more` that are new, compared as the rules compare them."""
    found = list(names)
    for name in more:
        if words(name) not in [words(known) for known in found]:
            found.append(name)
    return found


# The conflict check.


async def _check_conflict(desk: Desk, other_parties: list[str]) -> Command[Any]:
    if await desk.over():
        return desk.answer(OVER)
    if missing := desk.may_search():
        return desk.missing(missing)
    state, repository = desk.state, desk.firm.repository
    caller = await _caller(desk)
    given = list(other_parties)
    if isinstance(caller, VerifiedClient):
        given = drop_own_company(caller, given)
    unknown = [name for name in given if incomplete(name)]
    before = state.get("others", [])
    others = _with(before, [name for name in given if not incomplete(name)])

    book = await desk.read(repository.conflict_book)
    result = run_check(caller, [*others, *unknown], book, desk.firm.limits)
    gate = result.gate
    if latched(state.get("gate")):
        gate = Gate.HELD
    elif gate is Gate.CLEAR and not brought_enough(state, others):
        gate = Gate.INCOMPLETE

    event: Event = (
        "conflict",
        {"gate": gate.value, "kind": result.kind.value if result.kind else None},
    )
    update: dict[str, Any] = {"gate": gate.value, "others": others}
    if gate is not Gate.CLEAR or state.get("gate") != Gate.CLEAR or others != before:
        update = {**cancelled(state), **update}
    if gate is Gate.HELD:
        return await desk.hand_over(Reason.CONFLICT_HELD, [event], gate.value, **update)
    if gate is Gate.INCOMPLETE:
        if state.get("incomplete_names") is not None:
            reason = Reason.OTHER_INCOMPLETE
            return await desk.hand_over(reason, [event], gate.value, **update)
        update["incomplete_names"] = len(unknown)
    elif state.get("incomplete_names") is not None:
        update["incomplete_names"] = 0
    await desk.log(event)
    if gate is Gate.CLEAR:
        update |= await desk.move(Stage.ROUTE)
    return desk.answer({"result": gate.value}, **update)


def brought_enough(state: CallState, others: Sequence[str]) -> bool:
    """After an incomplete result the next check must bring as many new full names as there were
    incomplete ones. Leaving an incomplete name out cannot clear it."""
    brought = len(others) - len(state.get("others", []))
    return brought >= (state.get("incomplete_names") or 0)


async def _caller(desk: Desk) -> Caller | VerifiedClient:
    if client_id := desk.state.get("client_id"):
        return await desk.read(desk.firm.repository.verified_client, client_id)
    return Caller(tuple(desk.state.get("names", [])))


# A lawyer and a time.


async def _find_option(
    desk: Desk,
    area: Area,
    side: Side | None,
    topic: Topic,
    urgency: Urgency,
    not_before: datetime | None,
    requested_lawyer: str | None,
) -> Command[Any]:
    if await desk.over():
        return desk.answer(OVER)
    if missing := desk.may_act():
        return desk.missing(missing)
    repository = desk.firm.repository
    names = await desk.read(repository.lawyer_names)
    wanted = who(requested_lawyer or "", names, desk.firm.limits)
    if len(wanted) > 1:
        return desk.missing("requested_lawyer: more than one lawyer fits, the full name is needed")

    asked = Need(area, side if area in SIDES else None, topic, not_before=not_before)
    relation, need, former = await _relation(desk, asked)
    # On the client's own matter the file knows the area, side and topic better than the caller.
    if relation in (Relation.NEW, Relation.PAST) and (wrong := mismatch(area, side, topic)):
        return desk.missing(f"{wrong}: one that belongs to {area.value}")
    case = Case(
        Gate(desk.state["gate"] or Gate.HELD),
        relation,
        need,
        urgent=urgency is Urgency.URGENT,
        requested_lawyer=wanted[0] if wanted else None,
        former_lawyer=former,
    )
    ranked, decision = await _decided(desk, case, need)
    event = _decision(relation, decision, ranked)
    if decision.outcome is Outcome.HANDOVER:
        return await desk.hand_over(decision.reason, [event], "handover", options={})
    await desk.log(event)
    return _options(desk, decision, names)


async def _relation(desk: Desk, asked: Need) -> tuple[Relation, Need, str | None]:
    """What the call is about for this caller, what it needs, and a past client's lawyer."""
    client_id = desk.state.get("client_id")
    mine = await desk.read(desk.firm.repository.own_matters, client_id) if client_id else []
    if not mine:
        return Relation.NEW, asked, None
    if not any(matter.is_open for matter in mine):
        return Relation.PAST, asked, mine[0].lawyer_id  # the newest
    named = desk.state.get("others", [])
    choice = which_matter(mine, named, asked.area, asked.topic, desk.firm.limits)
    if choice.status is MatterStatus.UNCLEAR:
        return Relation.MATTER_UNCLEAR, asked, None
    if choice.matter is None or choice.matter.area is None:
        return Relation.NEW, asked, None
    found = choice.matter
    assert found.area is not None
    need = Need(found.area, found.side, found.topic, found.lawyer_id, asked.not_before)
    return Relation.OWN_MATTER, need, None


async def _decided(desk: Desk, case: Case, need: Need) -> tuple[Ranked, Decision]:
    lawyers = await desk.read(desk.firm.repository.lawyers)
    calendar = await desk.read(desk.firm.repository.calendar)
    ranked = suitable(need, lawyers, calendar, desk.firm.now)
    return ranked, decide(case, ranked, calendar, desk.firm.now)


def _decision(relation: Relation, decision: Decision, ranked: Ranked) -> Event:
    slots = [[slot.lawyer_id, slot.start.isoformat()] for slot in decision.slots]
    data = {
        "relation": relation.value,
        "outcome": decision.outcome.value,
        "reason": decision.reason.value,
        "lawyer_id": decision.lawyer_id,
        "slots": slots,
        "ranked": [candidate.lawyer_id for candidate in ranked.candidates],
        "dropped": {lawyer_id: why.value for lawyer_id, why in ranked.dropped.items()},
    }
    return ("decision", data)


def _options(desk: Desk, decision: Decision, names: dict[str, str]) -> Command[Any]:
    found: list[tuple[str, datetime | None]] = [
        (slot.lawyer_id, slot.start) for slot in decision.slots
    ]
    if decision.lawyer_id:
        found = [(decision.lawyer_id, None)]
    count = desk.state.get("found", 0)
    options: dict[str, Option] = {}
    facts: list[dict[str, str]] = []
    for lawyer_id, start in found:
        iso = start.isoformat() if start else None
        count += 1
        # Numbered over the whole call, so an old id can never mean a new option.
        option_id = f"opt-{count}"
        options[option_id] = {"lawyer_id": lawyer_id, "start": iso, "reason": decision.reason.value}
        fact = {"option_id": option_id, "lawyer": names[lawyer_id]}
        if start:
            fact |= {"day": f"{start:%A, %B} {start.day}", "time": f"{start:%-I:%M %p}"}
        facts.append(fact)
    result = "slots" if decision.outcome is Outcome.BOOK else "connect"
    # Each search replaces the earlier options.
    update: dict[str, Any] = {"options": options, "found": count}
    return desk.answer({"result": result, "options": facts}, **update)


# Outcomes.


async def _connect(desk: Desk, option_id: str) -> Command[Any]:
    if await desk.over():
        return desk.answer(OVER)
    if missing := desk.may_act():
        return desk.missing(missing)
    option = desk.state.get("options", {}).get(option_id)
    if option is None or option["start"] is not None:
        return desk.missing("option_id: a connect option from the last find_option")
    await desk.write(
        desk.firm.repository.connect,
        desk.call_id,
        option["lawyer_id"],
        Reason(option["reason"]),
        desk.firm.now,
    )
    return desk.answer({"result": "connected"}, **await desk.move(Stage.WRAP_UP))


async def _book(desk: Desk, option_id: str) -> Command[Any]:
    if await desk.over():
        return desk.answer(OVER)
    if missing := desk.may_act():
        return desk.missing(missing)
    option = desk.state.get("options", {}).get(option_id)
    if option is None or option["start"] is None:
        return desk.missing("option_id: a slot from the last find_option")
    recorded: Recorded | None = await desk.write(
        desk.firm.repository.book,
        desk.call_id,
        option["lawyer_id"],
        datetime.fromisoformat(option["start"]),
        Reason(option["reason"]),
        desk.firm.now,
    )
    if recorded is None:
        rest = {k: v for k, v in desk.state["options"].items() if k != option_id}
        return desk.answer({"result": "taken"}, options=rest)
    return desk.answer({"result": recorded.outcome.value}, **await desk.move(Stage.WRAP_UP))


async def _redirect(desk: Desk) -> Command[Any]:
    if await desk.over():
        return desk.answer(OVER)
    await desk.write(desk.firm.repository.redirect, desk.call_id, desk.firm.now)
    return desk.answer({"result": "redirected"}, **await desk.move(Stage.WRAP_UP))


async def _handover(desk: Desk, reason: HandoverReason) -> Command[Any]:
    """Also after an outcome: the repository then adds the handoff if the call has none."""
    danger: list[Event] = [("danger", {})] if reason is HandoverReason.DANGER else []
    return await desk.hand_over(reason.reason, danger, "handover")


# Moving through the call.


async def _go_to(desk: Desk, stage: Stage) -> Command[Any]:
    if why := allowed(desk.state, await desk.over(), stage):
        return desk.answer({"refused": why})
    update = await desk.move(stage)
    return desk.answer({"stage": stage.value}, **update)


def _end_call(desk: Desk) -> Command[Any]:
    if current(desk.state) is not Stage.END:
        return desk.answer({"refused": "go_to end first"})
    desk.context.hang_up = True
    return desk.answer({"result": "ending"})


# What the model sees.


def build_tools(firm: Firm) -> list[BaseTool]:
    @tool
    async def identify_caller(
        kind: Annotated[
            CallerKind,
            Field(
                description="individual or company: they say they are a client. new: not a client."
                " new_company: calling for a company that is not a client"
            ),
        ],
        runtime: Runtime,
        name: Annotated[
            str, Field(description="First and last name, or the company's name if a company")
        ] = "",
        dob: Annotated[
            date | None, Field(description="Date of birth, for an individual client")
        ] = None,
        contact: Annotated[
            str | None, Field(description="The caller's first and last name, for a company client")
        ] = None,
        phone: Annotated[
            str | None, Field(description="The company's phone number, for a company client")
        ] = None,
    ) -> Command[Any]:
        """Record who is calling. Returns matched, ambiguous, none or name_unclear."""
        return await _identify_caller(Desk(firm, runtime), kind, name, dob, contact, phone)

    @tool
    async def check_conflict(
        other_parties: Annotated[
            list[str],
            Field(
                description="First and last name, or full company name, of everyone else involved."
                " Empty if nobody is. Never a description, never the caller or their own company"
            ),
        ],
        runtime: Runtime,
    ) -> Command[Any]:
        """Check the caller and the other side. Returns clear, held or incomplete. On incomplete,
        ask for the missing first and last name or full company name, and check again."""
        return await _check_conflict(Desk(firm, runtime), other_parties)

    @tool
    async def find_option(
        area: Area,
        urgency: Annotated[
            Urgency, Field(description="urgent if it cannot wait until the next business day")
        ],
        runtime: Runtime,
        topic: Annotated[
            Topic,
            Field(
                description="Must belong to the area. other if none fits. Buying a home, a condo"
                " included, is home_purchase; selling a condo is condo_sale; a newly built one is"
                " pre_construction. Reading a business lease is lease_review; fighting over one is"
                " lease_dispute. Being fired is dismissal; being pushed out is"
                " constructive_dismissal; an offer to sign is severance_review"
            ),
        ] = Topic.OTHER,
        side: Annotated[
            Side | None,
            Field(
                description="Which side the caller is on, for employment, landlord and tenant, and"
                " personal injury"
            ),
        ] = None,
        not_before: Annotated[
            NaiveDatetime | None,
            Field(description="The earliest time that suits the caller, if they asked for later"),
        ] = None,
        requested_lawyer: Annotated[
            str | None,
            Field(description="The lawyer the caller asked for by name, as they said it"),
        ] = None,
    ) -> Command[Any]:
        """Find a lawyer, after a clear check. Returns connect, or up to three slots to offer, with
        option ids."""
        return await _find_option(
            Desk(firm, runtime), area, side, topic, urgency, not_before, requested_lawyer
        )

    @tool
    async def connect(option_id: str, runtime: Runtime) -> Command[Any]:
        """Connect the caller to the lawyer in a connect option."""
        return await _connect(Desk(firm, runtime), option_id)

    @tool
    async def book(option_id: str, runtime: Runtime) -> Command[Any]:
        """Book a slot, once the caller has heard it and said yes. Returns taken if it is gone."""
        return await _book(Desk(firm, runtime), option_id)

    @tool
    async def redirect(runtime: Runtime) -> Command[Any]:
        """The request is outside what the firm handles."""
        return await _redirect(Desk(firm, runtime))

    @tool
    async def handover(reason: HandoverReason, runtime: Runtime) -> Command[Any]:
        """Hand the call to the receptionist."""
        return await _handover(Desk(firm, runtime), reason)

    @tool
    async def go_to(stage: Stage, runtime: Runtime) -> Command[Any]:
        """Move the call to another stage. Returns the stage, or refused and why."""
        return await _go_to(Desk(firm, runtime), stage)

    @tool
    async def end_call(runtime: Runtime) -> Command[Any]:
        """End the call, once you have said goodbye."""
        return _end_call(Desk(firm, runtime))

    return [
        identify_caller,
        check_conflict,
        find_option,
        connect,
        book,
        redirect,
        handover,
        go_to,
        end_call,
    ]
