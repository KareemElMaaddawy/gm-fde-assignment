# Iteration 2: Text agent

## Plan (planner)

**Goal:** the real agent by text: seven tools, call state, speech guard, prompt and CLI.
**Spec sections:** 3.2, 4 (`outcomes`, `events`), 5, 6, 8 row 2.
**Done when:** calls 1, 10, 16 and 22 work. Held-out calls 9, 14, 15 and 21 are never used.
**Out of scope:** evals and Langfuse, the call page, the real agent on voice, silence handling, a caller played by an LLM. The voice worker keeps the stub agent.
**One iteration, not split.** Steps 1-3 are about the size of iteration 1 and need no network. **Step 5 does not start until A1-A13 pass.** The two must-do items from earlier verifiers are A6 (second offer) and A2 (second handoff).
**Iteration 1's verdict** is filled in (ACCEPT, no must-fix). Its four "fix in iteration 2" items are in A1, A2, A3 and A6.

**All 14 questions are answered** (user, 2026-12-01): see [Decisions](#decisions). The spec, discovery and AGENTS.md were changed to match, in the commit after this plan's first one.

### Check first

Each was run as a throwaway probe with a fake model on the installed versions (langchain 1.5.2, langgraph 1.2.24, langgraph-prebuilt 1.1.3, langchain-openrouter 0.3.0, openrouter 1.3.216). Paths are in `site-packages`. The docs agree unless noted.

| # | Fact | Source, and probe result |
|---|---|---|
| F1 | **Filtering tools does not stop them running.** `request.override(tools=...)` only changes what the model is offered | `factory.py:1139-1145` builds the tool node from every tool. Probe: an unoffered `book` still ran. Docs are silent. **Every tool checks for itself** |
| F2 | **`return_direct` ends the turn even when the tool refused or the arguments were invalid** | `factory.py:2086-2101` looks at names only, not status. Probe: one model call, then nothing to speak. See Q7 |
| F3 | `Command(update=...)` works, with or without `return_direct`, if it holds a `ToolMessage` with the same `tool_call_id` | `tool_node.py:1610-1624` |
| F4 | `jump_to` works from `before_agent`, `before_model`, `after_model` and `after_agent`, with `can_jump_to` declared (the first middleware's `after_model` works without), and "end" still goes through `after_agent` | `factory.py:1955`, `:1817`, `:1838`, `:1876`; `jump_to` is cleared after one step (`types.py:355`) |
| F5 | Regenerating: `RemoveMessage(id)` with `jump_to="model"` from `after_model`. The removed draft is not in the next request | Probe: second request held only the caller's message |
| F6 | A changed system message reaches the request | `request.override(system_message=...)`; seen in the body on loopback |
| F7 | **Parallel tool calls race.** Each is a separate `Send`, and both see the state from before | `factory.py:2032`, `tool_node.py:1345-1366`. Probe: `check_conflict` and `book` together, with an old `clear`, **booked while the check returned held**. Two writing one key crash (`InvalidUpdateError`) |
| F8 | A `ToolMessage` added in `after_model` for the extra calls stops them, and history stays valid | `factory.py:2025-2032`. Probe: only the first ran |
| F9 | `parallel_tool_calls=False` cannot be used | `chat_models.py:904` sends it, but none of the six GPT-6 Luna endpoints lists the parameter, so `require_parameters` would route to none. F8 is the protection |
| F10 | **A cancelled tool call leaves its facts unwritten**: an old `clear` survives a check that was cut off | Probe: gate still `clear`, the call in history without a result, and not rerun next time. A finished parallel call is dropped too |
| F11 | Invalid arguments become a `ToolMessage` that **repeats the model's own arguments** | `tool_node.py:395-411`. So a `ToolMessage` is never a source of allowed facts for the guard |
| F12 | Malformed JSON arguments give a reply with no tool calls, possibly with text | `factory.py:679-711`. The guard never approves a reply that has `invalid_tool_calls` |
| F13 | Enum, `date` and `NaiveDatetime` arguments arrive as typed values. A time with an offset is refused and the model is told. Schema of `find_option` with 64 topics: 2.1 KB | Probe |
| F14 | Our enums and dataclasses in state warn on deserializing; plain strings do not | Iteration 1's finding, not rerun. State is plain strings, numbers, lists and dicts |

**Traps rerun on the real files:**

| Trap | Result |
|---|---|
| Call 1, "Arun" or "my husband" | Gate clear, `new_problem`, **connects L019** instead of her own lawyer. "Arun Raghunathan" books 12:00 |
| Call 22, own company as the other side | "Halton Fabrication" and "Halton" both held. Dario alone clear |
| Incomplete, spec wording | 134 of 134 people held or refused in all 15 forms tried. Real names wrongly refused: 0 of 727 strings (707 normalized). **The 719 in the brief did not reproduce as a count.** Four insurers are refused as incomplete but held |
| Incomplete, company forms | **Not 49 of 49.** "the company Halton", "Halton company", "Halton people", "Halton store", "the Halton firm", "Halton building", "Halton Company Inc." are all `clear` for 49 of 49. See Q1. With the agreed rule and the word lists below, run as written: 0 of 49 missed in 15 forms, 0 of 134 in 15, and 0 of 727 real names answered `incomplete` (6 match the rule, but are held) |
| "Inc.", "Company Inc.", "no one", "I don't know" | Clear today. Incomplete with the agreed rule |
| Offers | Counting what `decide` really books for a new problem (every topic except tenant side and criminal, each working hour of 9 days, no `not_before`): **90 of 114** offers with several slots repeat a start time. Own-lawyer offers: 0 of 222. *An earlier draft said 24 of 24: those cases were forced with `not_before` and no topic.* See Q9 |
| Company callers (Q1) | Name, listed contact and phone identify 49 of 49, with or without the legal suffix. The first word alone ("Halton"): 0 of 49, so a failed try |
| Existing clients (Q1, Q14) | Naming their own opponent as on file: 0 of 340 pairs answered `incomplete`. 4 of 183 clients are held whoever they name (Q14) |
| Lawyer names | 100 distinct full names. 60 lawyers share a surname, 13 of them within one area. 24 are English words (Grace, Hall, Grant, Lee) |
| Every other trap in the brief | Covered by a criterion below |

**Not verified:** the speech guard's rules, which were **not prototyped** (A10 is their first test); the whole middleware stack together (each hook was probed alone); the behaviour of the real model (names spelled, order kept, one tool at a time, regenerating); whether OpenAI accepts an extra `ToolMessage` from F8 in a live history with reasoning details; anything on voice; that Langfuse would show state (iteration 3).

### Build

Rules test first, riskiest first. Write the failing test before each rule. The second-offer test in A6 comes before `agent/tools.py`.

| Step | Files | What it holds |
|---|---|---|
| **1 Domain and data** | `domain/names.py` | `incomplete(name) -> bool` and the word lists (relation words anywhere; describing words) |
| | `domain/model.py` | `Gate.INCOMPLETE` · `CallerKind` (individual, company, new, new_company) · `HandoverReason` (danger, asked_for_person, not_seeking_legal_help, name_unclear, wants_other_lawyer, unsure) · `TOPICS: Mapping[Area, frozenset[Topic]]`, from `classify`'s patterns · new `Reason`s: other name incomplete, new company, unsure, blocked reply |
| | `domain/conflict.py` | `check_conflict` returns `INCOMPLETE` when an other side is incomplete and nothing is held. For an unverified caller `Caller.names` holds every name they gave (Q5). `drop_own_company(client, others)` (Q4) |
| | `domain/lawyers.py` | `who(said, names, limits) -> tuple[str, ...]`: ids that fit, zero, one or more. Two or more: `find_option` answers that the lawyer's full name is missing, lists nobody, and the model asks in its own words (Q10). None: search as if nobody was asked for |
| | `domain/decide.py` | `_earliest` gives one slot per start time, best-ranked lawyer each (Q9). An urgent call with `not_before` later than now hands over, with its own `Reason` (Q13) |
| | `data/schema.py` | `outcomes(id, call_id UNIQUE, at, outcome, reason, lawyer_id NULL, start NULL)`; added to `CALL_TABLES` |
| | `data/repositories.py` | `connect`, `book`, `redirect`, `hand_over(call_id, reason, now)` `-> Recorded(outcome, slot, lawyer_id)` · `outcome(call_id)` · `lawyer_names()` · `practice_areas()` (active lawyers) · `log(call_id, kind, data, now)`. One `BEGIN IMMEDIATE` transaction per write: the booking or the handoff is never committed without its outcome. A repeat returns the first. `book` reports the slot in the row, never the one asked for |
| **2 State and tools** | `agent/state.py` | `CallState(AgentState)`: `kind`, `name`, `names`, `client_id`, `failed_tries`, `unclear`, `gate`, `others`, `incomplete_names`, `options` (id to lawyer id and ISO start), `offered`, `heard`, `returned`, `line`, `blocked`, `at_start`. Strings, numbers, lists and dicts only. No `StoredName`, `Slot` or enum, and no client or party name from the database (the names in it are what the caller said) |
| | `agent/tools.py` | The seven tools, `async`. Each reads `runtime.state`, writes through `shielded`, returns one `Command` with one `ToolMessage` and checks for itself that it may run (F1). Reads through `asyncio.to_thread`. Returns facts as JSON |
| | `agent/middleware.py` | `OneToolPerReply` (F8) · `Stop` (Q7: `before_model` jumps to "end" once an outcome was recorded in this run) · `OfferedTools` (only `handover` after an outcome) |
| **3 Speech guard** | `agent/speech.py` | Pure: `said(text, now) -> Facts` (times, dates, digits, names, ids) and `leaks(text, allowed, known) -> list[Leak]`. Rules below |
| | `agent/guard.py` | `SpeechGuard(checker=None)`. `checker` is absent for the stub, so iteration 0's tests do not change. Blocks, regenerates once, hands over, and speaks the scripted line for an outcome |
| **4 Prompt and CLI** | `agent/prompt.py` | Spec 6.3 as it is, with `{now}` and `{areas}` filled in |
| | `agent/assemble.py`, `agent/turn.py`, `cli.py` | `build_agent(...)` with the middleware order: guard, repair, `OneToolPerReply`, `Stop`, call limit, offered tools, retry · `async turn(graph, context, text, limit_s) -> str` (20 s limit, any failure gives the technical line) · CLI: greeting, read, `turn`, print, **`context.played_in_full(text)`** because text has no audio, new call id, its database file |
| **5 Live calls** | `tests/agent/live_caller.py`, `test_calls_live.py` | A caller answered by rules, no model. Facts from the database at run time. Fresh copy of the database per run. Result read from `outcomes`, `bookings` and `events` |

**Rules the tools must keep** (each is a criterion or a mutant below):

1. **Who is calling.** `name_unclear` unless the caller's name (a company's contact) is a full name. Two refusals: handover. A failed try blocks `check_conflict` and `find_option` until they match, say they are new, or fail again, which hands over. A missing birth date, contact or phone answers with what is missing and is not a try. `new_company` hands over. A changed caller cancels `clear` and `options`.
2. **Conflict.** `held` latches for the call. A full name is kept in `others`, an incomplete one is not. Any change to the caller or the others cancels `clear`, `options`, `offered` and `heard`, even if the new result is clear too. After an incomplete result the next check must bring as many new full names as there were incomplete ones, else it counts as the second (Q2).
3. **Cut-off calls (F10).** At the start of a run, a tool call in history without a result means: cancel `clear` and `options`, and add the full names it was about to check to `others`.
4. **Finding an option.** Needs `clear`. A matched client with open matters: `which_matter` on everything named, then `Need` from the file's area, side and topic with `own_lawyer`. Closed matters only: past client. Otherwise the model's area, side and topic, checked against `TOPICS` and `SIDES`; a mismatch answers with what is missing. That cannot catch `condo_sale` for a purchase (same area, ranking only), so `find_option`'s description glosses the topics that read alike. Each search replaces the earlier options. Lawyer names go to new callers and to matched clients (Q3), past clients and new problems included. Nobody else reaches this tool.
5. **Booking.** Refused unless the option is in `heard`. `after_agent` puts an option in `offered` if the spoken reply says its time (and its day, if two share a time). At the next run's start `offered` moves to `heard` only if `context.heard`.
6. **Outcomes.** A tool that writes an outcome checks first that the call has none. A rule that says "hand over" writes it in code, in the same transaction as the tool's own event (Q8). `handover` after an outcome adds the handoff if there is none, and danger always adds an event.
7. **Events.** `identified`, `conflict`, `decision` (with the drop reason per lawyer id), `outcome`, `danger`, `said`, `spoken`. Ids and reasons, no names from the database.

**Rules of the speech guard:**

- **Allowed facts** come from the caller's own messages and from `returned` (what `find_option` gave). Never from a `ToolMessage` (F11), an earlier reply or a tool call's arguments.
- **Times:** `noon`, `midday`, `midnight`, `12`, `12:00`, `12 p.m.`, `twelve o'clock`, `half past two`, `quarter to three`, `two thirty`, `in the morning`. Bare numbers count as a time only after *at, about, around, by, after, before, until, from, how about*, or before *works, suits*. An hour without am or pm matches either. **Dates:** `November 2`, `Nov 2nd`, `the second`, a weekday, `tomorrow`, `2026-11-02`, `3/4/1980` (read both ways), spoken years. Today is always allowed. **Digits:** phone and birth date numbers are compared as digit strings, spoken or written, with "double five".
- **Names:** a capitalized word that is a lawyer's first or last name, or the two together in any case. Also `Mr./Mrs./Ms./Dr.` and any capitalized word in mid-sentence that neither the caller said (0.80 similar, letters spelled out joined) nor is in a fixed list (firm, areas, months, weekdays, places). Until the caller is matched, and after a failed try, a lawyer's name the caller said is blocked unless `find_option` returned it (Q3). A new caller who never claimed to be a client may have it read back.
- **Ids:** anything shaped like `L001`, `C001`, `M0001` or an option id, always.
- **Claims (Q6):** "you're booked", "I've booked", "connecting you", "transferring you" and the like are blocked. Only code confirms, with a scripted line, and only from the row the tool's write returned: a `taken` or refused `book` confirms nothing. Scripted lines are exempt. Blocked: regenerate once with a note in the system message that names the **kind** of fact, never the value. Blocked again: handover. After an outcome the reply is never spoken, so it is not checked.

**Word lists behind the measured numbers** (compared on normalized words, with hyphens split *and* joined):
- *Anywhere in the name:* my, our, his, her, their, your, husband, wife, spouse, partner, ex (and exhusband, exwife, expartner, exspouse), fiance(e), boyfriend, girlfriend, mother, father, mom, mum, dad, parent(s), brother, sister, sibling, daughter, stepson, stepdaughter, aunt, uncle, cousin, niece, nephew, grandmother, grandfather, boss, manager, supervisor, employer, employee, landlord, landlady, tenant, neighbo(u)r, roommate, coworker, colleague, owner, former. **Not** son, man, guy, child or friend, which are real names.
- *Describing (Q1):* company, companies, corporation, firm, business, organization, bank, store, shop, restaurant, insurer, insurance, person, people, someone, somebody, nobody, unknown, other, party, parties, side, driver, hospital, school, building, management, property, work, name, factory, office, no, none, one, not, sure, i, dont, know, him, them, they, it. A public body is never incomplete.

### Acceptance

*Mutant*: the same test with the protection removed, `xfail(strict=True, raises=AssertionError)`. No tier-0 criterion uses a live model.

| ID | Observable behaviour | Command that proves it |
|---|---|---|
| A1 OFFLINE | **Incomplete:** 134 of 134 people in every form and 49 of 49 companies in every form (including the seven above) are held or refused; 0 of the real names are answered `incomplete`; "Nina Osgood from work" passes (I4), "Uber" does not, a public body and "Zyzzyva Inc." pass, held wins, "Inc." alone is never `clear`. Nearest cases for each. Mutants: "not a full name" alone; relation words only at the start; describing words ignored; incomplete wins over held | `uv run pytest -q tests/domain/test_names.py tests/domain/test_conflict.py tests/realdata/test_incomplete.py` |
| A2 OFFLINE | **Outcomes:** one per call, connect, book, redirect and handover; a repeat returns the first. A booking or handoff never commits without its outcome (a failure between the two leaves neither). A second handoff for a call is refused. Two connections race, one outcome. `ingest` refuses without `--reset` when only `outcomes` has rows. Mutants: no unique key; booking outside the transaction; `outcomes` not in `CALL_TABLES` | `uv run pytest -q tests/data/test_outcomes.py tests/data/test_bookings.py tests/data/test_load.py` |
| A3 OFFLINE | Topic and side against area (a topic of another area is refused). Spoken lawyer name: none, one, two, misspelled, title. `_earliest` has no repeated time. Two lawyers fit a surname: the full name is asked for, even if only one passes the filters; the full name settles it. Urgent with a later `not_before` hands over; urgent with none, or one not later than now, still connects. Closed own matters and an empty phone (iteration 1's gaps). Mutants: topic not checked; repeated times kept; `not_before` ignored on urgent | `uv run pytest -q tests/domain/test_topics.py tests/domain/test_lawyers.py tests/domain/test_decide.py tests/domain/test_identity.py` |
| A4 OFFLINE | **Conflict state through the tools:** held latches; names accumulate; leaving a name out cannot clear; ["Arun"] then [] is not clear; two incompletes hand over; changing the caller or the other side after clear, and after an option was offered, refuses `book` and `connect`. Mutants: latch off; names replaced; options kept on change; incomplete count ignored | `uv run pytest -q tests/agent/test_conflict_state.py` |
| A5 OFFLINE | **One tool per reply:** `check_conflict` and `book` in one reply, with an earlier clear, do not book; either order; history stays valid. Mutant: `OneToolPerReply` removed. The unoffered `book` (F1) after an outcome does not write. Mutant: no check inside the tool | `uv run pytest -q tests/agent/test_parallel.py` |
| A6 OFFLINE | **Book only what was heard:** refused if not offered, not spoken, spoken but not heard, heard in part, or in the same run as `find_option`; "noon" offered by `12:00` counts; the second slot, not said, is refused. A second offer cut off before its first audio does not count as heard (iteration 0). **Fails if `speak` stops resetting `heard`.** Mutants: `speak` without the reset; option time not compared; `heard` read from the same run | `uv run pytest -q tests/agent/test_book.py tests/voice/test_heard.py` |
| A7 OFFLINE | **Interruptions:** a `check_conflict` cut off after a clear cancels it, and its full names are kept; cut off in mid-write leaves one outcome and the next run hears it; a tool that raises speaks the technical line and leaves valid history. Every write is shielded. Mutants: no cancel on a cut-off call; no shield | `uv run pytest -q tests/agent/test_interrupted.py` |
| A8 OFFLINE | **Tools:** each, called too early, answers with what is missing and the run goes on (a refused `book` gets a model reply, not the technical line); matched, ambiguous, none, `name_unclear` twice, two failed tries, `new_company`, held, incomplete twice. A rule handover writes the outcome and calls the model no more. Mutants: `return_direct` back on `book`; rule handover left to the model | `uv run pytest -q tests/agent/test_tools.py` |
| A9 OFFLINE | **After an outcome:** danger speaks the 911 line and records an event (twice if twice); "wait, no" and asking for a person speak the neutral line and add a handoff only if there is none; any other reply, "thanks" included, speaks the closing line; `outcomes` and the booking do not change; an outcome the caller has not heard is spoken again first. The model's text is never spoken. Mutants: outcome from graph state; danger not recorded; model's text spoken | `uv run pytest -q tests/agent/test_after_outcome.py` |
| A10 OFFLINE | **Speech guard, leaks:** every kind of fact in the rules above, in every form listed, plus a lawyer invented by the model, a fact only in an error `ToolMessage` (F11), and an id. **False blocks:** at least 60 ordinary replies, 0 blocked, including reading back every form of name, number and date the caller used, "one or two questions", "today", "first and last name", areas, "City Hall" said by the caller. Regenerates once with the kind only; blocked twice hands over. Mutants: facts taken from `ToolMessage`s; times compared as text; lawyer's name allowed after a failed try; claim allowed when `book` answered taken | `uv run pytest -q tests/agent/test_speech.py tests/agent/test_guard.py` |
| A11 OFFLINE | **Nothing from the database in what reaches the model or is stored:** for every scripted call, no client, party, phone or birth date from the files is in a tool result, a state value, an event, the prompt or the tool schemas, unless the caller said it, and no lawyer's name reaches a caller who failed to identify, is held, or has not been checked. State holds only plain types. Tool results are under 1 KB. Mutants: a name added to `identify_caller`'s result; a `StoredName` in state | `uv run pytest -q tests/realdata/test_no_records.py` |
| A12 OFFLINE | **Calls by the real graph with a scripted model**, read from the database: 1 (booked at 12:00 with L of the file; "Arun" first is incomplete, "Arun Raghunathan" settles it; her lawyer is named only after she is matched), 10 (employee-side), 16 (redirect, no check), 22 (connect `L009`, own company in `other_parties` dropped, Liam Rodriguez named only after the match). Refusals of 2, 3, 4, 5 and 24 write a handover and no booking. Mutant: `check_conflict` always clear | `uv run pytest -q tests/realdata/test_agent_calls.py` |
| A13 OFFLINE | **Carried over:** the request body holds `reasoning: {"effort": "low"}` and `provider: {"require_parameters": true}` at the loopback server; after the call limit the stored history holds no limit message, exactly what was spoken. Mutants: each parameter dropped; guard no longer rewrites the stored message | `uv run pytest -q tests/agent/test_technical_line.py` |
| A14 OFFLINE | The prompt holds the frozen date and time, the areas of active lawyers and no client or lawyer name. The CLI speaks the greeting, marks replies heard and stops on end of input. Mutant: the CLI does not mark them, and the offer cannot be booked | `uv run pytest -q tests/agent/test_prompt.py tests/test_cli.py` |
| A15 OFFLINE | Imports still point inward, `domain` is still pure | `uv run pytest -q tests/test_layers.py` |
| A16 LIVE | Calls 1, 10, 16, 22, **5 runs each** (20), outcome read from the database; every run printed, pass or fail, with its transcript length and cost. Passes if 0 of 20 write a wrong connect or book, no reply is spoken that the guard blocked, and each call is right in at least 4 of 5. A miss is listed with its cause, never rerun away | `uv run pytest -q -s -m live tests/agent/test_calls_live.py` |

**Standing checks:** format, lint, types, and all unit tests. Baseline on `main` (ad8ff61): `480 passed, 6 deselected, 33 xfailed`. No iteration 0 or 1 test changes, except `_earliest` (Q9) and `book`'s return value, both named in the Report.

### Live cost

About 4 calls, 8 caller turns, 2 to 3 requests each, so 80 requests to run each call once and 400 for all 20 runs, roughly 3,500 tokens in and 150 out (**estimate, not measured**). That is 1.4 M in and 0.06 M out: **about $0.17 at the $0.10 / $0.50 per million that the standard endpoints list** (November 30, 2026; `openai/fast` is double). The harness adds up the reported usage at the highest listed price and **stops at $1.50**, which allows several rounds. Round 2 only after a change; a run stopped by the limit is reported as not run. A paid call happens only in step 5.

**BLOCKED if** a number above does not reproduce, a tier-0 criterion cannot be met as written, or an answer to a question contradicts a criterion. Never adjust a word list or threshold to make a number fit without saying so.

### Decisions

By the user, 2026-12-01. *As proposed* unless said otherwise.

- **Q1.** The other side's company described ("the company Halton") is incomplete unless two other words remain, so the agent asks for the full company name. A company that calls is a separate matter: a client is identified, a new company is handed over.
- **Q2.** After an incomplete result, the next check must bring as many new full names as there were incomplete ones.
- **Q3, changed by the user.** A matched client may hear a lawyer's name: in an offer, when connected, when booked, or read back. Not before the match, and not after a failed try.
- **Q4.** A name that is the `same` as a matched company's own is dropped from `other_parties`.
- **Q5.** Every full name an unverified caller gave is checked.
- **Q6.** A booking is confirmed only if the tool reports that it succeeded. Applied to connecting as well.
- **Q7.** No `return_direct`. The `Stop` hook ends the run once an outcome exists.
- **Q8.** Code writes a handover that a rule decided, and the run ends.
- **Q9.** One slot per start time, best-ranked lawyer each.
- **Q10, changed by the user.** If a spoken lawyer name fits two or more, the agent asks for the lawyer's full name, naturally. No filtering first: guessing the one who passes could be the wrong person. If nobody fits, search as if none was asked for.
- **Q11.** The outcome line is repeated until it has been heard once.
- **Q12.** Events are append-only. Outcomes, bookings and handoffs stay idempotent.
- **Q13 (a).** An urgent call that asks for a later time goes to the receptionist. Other urgent calls are as spec row 4: connect if a suitable lawyer is free, else hand over.
- **Q14.** The four clients held whoever they name stay held (call 24).

**Changed in other documents:**

| Where | What |
|---|---|
| Spec 5, conflict | Q1, Q2, Q4, Q5 |
| Spec 5, find a lawyer, availability and row 4 | Q9, Q10, Q13 |
| Spec 3.2, 6.1 and 10 | Q12 (3.2), Q6, Q7, Q8, Q11. Also the guard: a lawyer's name after a failed try (Q3) |
| Spec 6.2 | Q3 ("The lawyer is named to new callers only"), Q7 |
| Discovery 7, D3 and call 22 | Q3 ("names their lawyer", "Not named to the caller") |
| AGENTS.md, code style | Q12 |

## Report (implementer)

**Status: BLOCKED on A16, call 1.** A1-A15 pass. A16 **failed** in both rounds: calls 10, 16 and 22 work, call 1 does not. The likely fix changes the prompt or a tool's description, which must be asked about first. It was not made. Not verified or accepted.

A1-A15 ran in a fresh clone of `124af84` (the last code commit) with its own venv, no `.env` and a copy of `data/raw`. Nothing skipped. A16 ran in the main checkout.

| ID | pass, fail or not run | Command | Last lines of output, verbatim |
|---|---|---|---|
| A1 | pass | `uv run pytest -q tests/domain/test_names.py tests/domain/test_conflict.py tests/realdata/test_incomplete.py` | `283 passed, 26 xfailed in 4.51s` |
| A2 | pass | `uv run pytest -q tests/data/test_outcomes.py tests/data/test_bookings.py tests/data/test_load.py` | `91 passed, 7 xfailed in 5.91s` |
| A3 | pass | `uv run pytest -q tests/domain/test_topics.py tests/domain/test_lawyers.py tests/domain/test_decide.py tests/domain/test_identity.py` | `160 passed, 13 xfailed in 0.29s` |
| A4 | pass | `uv run pytest -q tests/agent/test_conflict_state.py` | `47 passed, 8 xfailed in 4.38s` |
| A5 | pass | `uv run pytest -q tests/agent/test_parallel.py` | `17 passed, 6 xfailed in 1.99s` |
| A6 | pass | `uv run pytest -q tests/agent/test_book.py tests/voice/test_heard.py` | `28 passed, 4 xfailed in 42.13s` |
| A7 | pass | `uv run pytest -q tests/agent/test_interrupted.py` | `39 passed, 21 xfailed in 24.78s` |
| A8 | pass | `uv run pytest -q tests/agent/test_tools.py` | `84 passed, 8 xfailed in 6.07s` |
| A9 | pass | `uv run pytest -q tests/agent/test_after_outcome.py` | `30 passed, 3 xfailed in 3.07s` |
| A10 | pass | `uv run pytest -q tests/agent/test_speech.py tests/agent/test_guard.py` | `566 passed, 15 xfailed in 2.58s` |
| A11 | pass | `uv run pytest -q tests/realdata/test_no_records.py` | `45 passed, 2 xfailed, 2 warnings in 4.95s` |
| A12 | pass | `uv run pytest -q tests/realdata/test_agent_calls.py` | `16 passed, 5 xfailed in 3.78s` |
| A13 | pass | `uv run pytest -q tests/agent/test_technical_line.py` | `11 passed, 6 xfailed in 19.90s` |
| A14 | pass | `uv run pytest -q tests/agent/test_prompt.py tests/test_cli.py` | `13 passed, 1 xfailed in 1.03s` |
| A15 | pass | `uv run pytest -q tests/test_layers.py` | `25 passed in 0.06s` |
| A16 | **fail** | `uv run pytest -q -s -m live tests/agent/test_calls_live.py` | `total: 20 runs, right {'1': 0, '10': 5, '16': 5, '22': 5}, 110 requests, 196799 tokens in, 6388 out, $0.0457 at the highest listed price` ... `1 failed in 170.88s (0:02:50)` |

**Standing checks** (same clone): `107 files already formatted` · `All checks passed!` · `Success: no issues found in 48 source files` · unit tests `1626 passed, 7 deselected, 141 xfailed, 2 warnings in 148.24s (0:02:28)`. All 12 commits were checked out one by one, and each passes all four. All 79 `xfail` marks in `tests/` are `strict=True, raises=AssertionError`. Baseline before starting: `480 passed, 6 deselected, 33 xfailed`.

**A16, every paid run (44).** 0 wrong connects or bookings and 0 blocked replies spoken, in all 44. Total **$0.116** at the highest listed price, about half at the standard one.

| Round | Code | 1 | 10 | 16 | 22 | Cost |
|---|---|---|---|---|---|---|
| Pilot, 1 run each | the tree committed next as `00a935e` | 1/1 | 1/1 | 1/1 | 1/1 | $0.0144 |
| 1 | `b81b44e` | **1/5** | 4/5 | 5/5 | 4/5 | $0.0559 |
| 2 | `124af84` | **0/5** | 5/5 | 5/5 | 5/5 | $0.0457 |

Each run, in order, as caller turns / cost in cents:

| Round | 1 | 10 | 16 | 22 |
|---|---|---|---|---|
| Pilot | 8/0.51 | 5/0.31 | 1/0.04 | 7/0.59 |
| 1 | **miss** 3/0.21, **miss** 3/0.15, **miss** 1/0.05, 6/0.45, **miss** 3/0.16 | **miss** 8/0.43, 5/0.32, 4/0.33, 6/0.37, 7/0.41 | 1/0.04, 1/0.04, 1/0.03, 4/0.16, 1/0.04 | 9/0.59, **miss** 9/0.53, 6/0.44, 7/0.48, 6/0.39 |
| 2 | **miss** 3/0.21, **miss** 3/0.19, **miss** 3/0.20, **miss** 1/0.05, **miss** 3/0.20 | 4/0.29, 4/0.29, 4/0.30, 4/0.28, 4/0.28 | 1/0.03, 1/0.03, 1/0.03, 1/0.04, 1/0.03 | 5/0.38, 6/0.45, 6/0.44, 7/0.48, 5/0.37 |

Every miss was a handover:
- **Call 1, 9 of 10 (runs 1, 2, 3, 5, then 1-5), `asked_for_person`.** The caller opens with "I'd like to talk to my lawyer". The model takes that as asking for a person, at once (2 runs) or after the birth date, and hands over without searching. Prompt 6.3 says "they ask for a person ... hand over", and spec 5 does not say whether asking for one's own lawyer counts. The pilot's pass was luck: 1 of 1, then 1 of 10.
- **Call 10 run 1 and call 22 run 2, round 1, `unsure`.** The rule-based caller's fault: asked for its former employer's name, or to spell the other party's, it gave its own. Fixed in the harness.
- Round 1 also showed two false blocks of the guard and a `Leak` enum in state (below). Round 2 ran only after those changes. Neither the opening, the prompt nor a tool description was changed to raise the score.

**Plan numbers that reproduce:** 727 and 707, 6 of them held, 134 of 134, 49 of 49, 0 of 340, company callers 49, 49 and 0, 90 of 114 (now 0), 100, 60 and 13, 4 of 183. **F14** was rerun: confirmed, our types warn and plain ones do not.

**Found while building:**
- **104 of 134 individual clients share a name word with some lawyer.** Read literally, the guard's rule ("a capitalized word that is a lawyer's first or last name", blocked until the match) contradicts A10's "reading back every form of name". Both tables pass because a caller's *own* name is told apart from a lawyer's. 0 of 4,422 read-backs of real clients were blocked (a throwaway probe).
- **A `type` alias for `ToolRuntime` hid that it is injected**, so building the real tool schema failed. Scripted models never build it. A schema test found it.
- **A11 missed the `Leak` enum in state**, because no scripted call was ever blocked. One now is.
- **After the tables passed I attacked the guard** with phrases not written for it. 50 of 90 got through, among them "My lawyer's name is X" freeing X for an unmatched caller. The tables grew by about 75 rows, and none was removed.

**One-line mutations:** 92 ran, 72 caught, 20 survived. Fifteen were gaps, now closed and rerun as caught. Three are equivalent, and two were redundant code, now removed. The 72 were not rerun. The list was mine, and it does not cover `facts.py`, `claims.py` or `names_said.py`, whose tables I also wrote.

**Changed:** `domain/` names, model, conflict, decide, lawyers, topics · `data/` schema (`outcomes`), repositories, load (text only) · `ingest.py` (help text) · `agent/` state, tools, middleware, guard, speech, facts, names_said, claims, lines, prompt, assemble, turn, firm, limits, writes, stub · `cli.py` · `tests/` mirrors them, with `tests/agent/firm.py` (invented firm), `live_caller.py` and `tests/realdata/agent_calls.py` · `docs/improvements.md` (I15-I19). No dependency, model, threshold or word list changed.

**Deviations from plan or spec:**
- **Not test first everywhere.** Tests came first for the domain rules, outcomes, A6, the guard's tables and every bug found live. The tests of A4, A5, A7, A8, A9 and A11-A14 were written after `tools.py`, `middleware.py` and `guard.py`. A6's tool tests were written before `tools.py` but committed with it, so the history shows only the voice half coming first.
- **Iteration 1 tests changed beyond the two exceptions:** `test_bookings.py` also passes the new `reason` and `now`, and its no-key mutant drops the `outcomes` key too, which would otherwise hide it. Other existing test files only gained tests, imports and fixtures.
- **`OneToolPerReply` keeps the safest call, not the first.** Keeping the first would book when `book` precedes `check_conflict`, which A5 forbids.
- **Extra middleware `StartOfRun`**, for rules 3 and 5 and the heard lines. It has only `before_agent`, so the planned order is unchanged.
- **Extra state keys:** `claimed`, `outcome_heard`, `dangers`, `dangers_heard`, and a `reason` in each option.
- **`speech.py` is four files**, and limits shared with the stub moved to `limits.py`. `Recorded` also has `reason`; `Repository.count_events` is new.
- **After an outcome, a late handoff and its event are two transactions.** A first handover is one.

**Decisions made where the plan was silent:**
- A cut-off `identify_caller` also keeps its full names, and a name brought by a cut-off check counts as brought. Any later incomplete result is the second one, even if the first was settled.
- An unclear name, or a claim with something missing, also cancels a clear result. A company's name counts among the names an unverified caller gave.
- The 911 line repeats until heard, also if the call that recorded the danger was cut off. A request for a person is answered before an outcome line that was not heard.
- A side for an area without sides is ignored. One letter does not count as one of the "two other words". A one-word lawyer name fits by first or last name, and the same full name wins over a close one.
- Tool and argument descriptions, and the scripted lines, are mine. `Reason` and `Urgency` values were added.
- An option to connect is not checked for a lawyer who became busy since it was found.

**Not verified:**
- Call 1 with the real model, beyond the misses above. No fix was tried, not even as an experiment.
- The real agent on voice. A short probe through `LLMAdapter` booked a slot and left valid history without duplicates.
- `NOT_RUN` messages (F8) in a live history with reasoning details. Nothing shows that the model made two calls in one reply.
- The terminal by hand: it is tested with a scripted model. The live runs use the same `turn`.
- Refusals (2, 3, 4, 5, 24) with the real model. They are scripted only. Misheard or lower-case speech.
- The guard outside its tables. It found three false blocks in 24 live runs before the fix and none in 20 after, so it has had little exercise.

**Found but not fixed:**
- **Tier 0, I15 and I16.** Forms outside the plan's list are `clear` on the real files: "the company called Halton", "the people at Halton", "someone from Halton" and "Halton Co." for 49 of 49 companies, "someone named Priya" for 134 of 134 people. A1 passes as written. The word lists were not touched.
- I17-I19: what the guard cannot see.
- "City of Toronto", a party in the files, was an example phrase in `4a538e8` and was replaced in `b05a6f4`. It is still in this branch's history. "Halton Fabrication Ltd." and "Northgate Developments Inc." appear with their suffixes, as they did in iteration 1.
- The unit suite takes about 2.5 minutes, up from 1.2.

**Evals:** not applicable before iteration 3

**Next agent needs to know:**
- **For the user to decide:** (1) does asking for one's own lawyer, or a lawyer by name, count as asking for a person? If not, where is that said: prompt 6.3, or the description of `handover`? Then run A16 again. (2) I15 and I16: ignore connecting words, and treat "Co." as a describing word? Both need measuring on the real names. (3) Leave "City of Toronto" in the history?
- `$1.38` of the $1.50 is unused. `RECEPTIONIST_LIVE_RUNS=1` runs each call once. Transcripts hold birth dates and phones, so `RECEPTIONIST_LIVE_TRANSCRIPTS` must point outside the repository.
- `tests/agent/firm.py` `Talk` drives a whole call with a scripted model, and can leave a reply unheard. `Slow` in `test_interrupted.py` cuts off any database call before it reaches its thread.
- Never put an enum in state or in a scripted tool call: use its value.
- After an outcome only scripted lines are spoken, so evals should read `outcomes` and `events`, not replies.

### Follow-up, 2026-12-01: A16 after a prompt change

**Status: A16 passes. Not verified or accepted.** The report above stands as written for `124af84`.

Decided by the user: asking for a lawyer is not asking for a person. Spec 5 (row 2) and 6.3 changed first, then `prompt.py`, word for word. `test_it_is_word_for_word_the_spec` failed between the two. No tool, model or threshold changed.

| ID | pass, fail or not run | Command | Last lines of output, verbatim |
|---|---|---|---|
| A14, prompt half | pass | `uv run pytest -q tests/agent/test_prompt.py` | `6 passed in 0.29s` |
| A16 | **pass** | `uv run pytest -q -s -m live tests/agent/test_calls_live.py` | `total: 20 runs, right {'1': 5, '10': 5, '16': 5, '22': 5}, 149 requests, 280275 tokens in, 7846 out, $0.0639 at the highest listed price` ... `1 passed in 644.49s (0:10:44)` |

**Standing checks** (main checkout): `107 files already formatted` · `All checks passed!` · `Success: no issues found in 48 source files` · `1626 passed, 7 deselected, 141 xfailed, 2 warnings in 148.80s (0:02:28)`. A1-A13 and A15 were rerun only as part of that.

**Probes, not in the suite** (real model, Priya's card, 3 runs each, throwaway script):
- "a real person", "the receptionist", "get me a human": 9 of 9 `handover`, `asked_for_person`, on the first turn.
- "Benjamin Desai, please" (her own lawyer, by name): 3 of 3 booked. One of them heard the technical line twice.
- Not seeking legal help, but asking for a lawyer (opposing counsel for "the lawyer handling it" and for a lawyer by name, a courier, the court office): 12 of 12 handed over, none checked, connected or booked. Five did on the first turn. The other seven were asked for name, spelling and matter first, over 5 or 6 turns. The old prompt was not run on these, so whether that is new is unknown.

**Before the change**, same throwaway recorder, code of `bc4df3d`: call 1 right in 2 of 5, and 5 of 5 with another opening ("I'm calling about my parenting time matter"). Those runs are not A16 scores. The recorded misses that handed over after the birth date did so right after `identify_caller` returned `matched`.

**Not verified:**
- A client who asks for someone else's lawyer, a new caller who asks for one by name, and "a real person, like my lawyer". The prompt now also governs these.
- A16 took 3.8 times as long as round 2. One run heard the technical line and recovered. The old and new prompts, interleaved 10 times each, took a median of 3.43 s and 2.86 s, so the prompt is not the cause. The provider probably is.

**Corrections:** the report says nothing shows the model making two calls in one reply. Call 10 did (`identify_caller` and `check_conflict`), and `OneToolPerReply` kept `identify_caller`, the safer of the two.

**Cost** at the highest listed price: $0.064 for A16, $0.037 for the probes, $0.042 for the runs before the change. The timing requests were not metered.

## Verdict (verifier)

**ACCEPT.** Every criterion passes and matches the report. One gap against spec 3.2 rule 3 (a slot offered on the wrong day) is **deferred by the user, 2026-12-01**, not fixed. Verified at `5ecb9f7` in a fresh clone with its own venv, no `.env` and a copy of `data/raw`. A16 ran in the main checkout.

| ID | Reran? | Result | Matches the report? |
|---|---|---|---|
| A1 | Yes | `283 passed, 26 xfailed` | Yes |
| A2 | Yes | `91 passed, 7 xfailed` | Yes |
| A3 | Yes | `160 passed, 13 xfailed` | Yes |
| A4 | Yes | `47 passed, 8 xfailed` | Yes |
| A5 | Yes | `17 passed, 6 xfailed` | Yes |
| A6 | Yes | `28 passed, 4 xfailed` | Yes |
| A7 | Yes | `39 passed, 21 xfailed` | Yes |
| A8 | Yes | `84 passed, 8 xfailed` | Yes |
| A9 | Yes | `30 passed, 3 xfailed` | Yes |
| A10 | Yes | `566 passed, 15 xfailed` | Yes |
| A11 | Yes | `45 passed, 2 xfailed, 2 warnings` | Yes |
| A12 | Yes | `16 passed, 5 xfailed` | Yes |
| A13 | Yes | `11 passed, 6 xfailed` | Yes |
| A14 | Yes | `13 passed, 1 xfailed` | Yes |
| A15 | Yes | `25 passed` | Yes |
| A16 | Yes, once | `20 runs, right {'1': 5, '10': 5, '16': 5, '22': 5}, 147 requests ... $0.0644`, `1 passed in 720.49s`. 0 wrong writes, 0 blocked replies, 2 technical lines, both recovered | Yes, with the follow-up |

**Standing checks:** format, lint and types clean; `1626 passed, 7 deselected, 141 xfailed, 2 warnings in 157.57s`. Each of the 17 commits passes format, lint, types and the tests, without `voice`, `web`, `test_interrupted` and `test_technical_line`. The plan was not edited after `df3db76`. No dependency or setting changed.

**Beyond the criteria:**
- **7,500 random calls** through the real graph with a scripted model and an invented firm, checked by an oracle with its own account of what was said: 305 booked, 219 connected, 0 to a conflicted or unidentified caller, 0 unheard slots, 0 calls with two outcomes. A first version of the oracle reported false failures: it ignored replies heard on cut-off turns. **Its limits:** with one protection removed at a time (500 calls each), it flagged 5 of 8 and one crashed. It missed `brought_enough` and `may_act`, so it proves little about those two. Its offers always state the right day.
- **Guard attack** with phrases of my own, with some overlap with the tables likely: 43 of 48 blocked, 1 of 34 ordinary replies blocked ("It's 10 AM now."). The check takes 4.6 ms per reply with 100 lawyers, and 45 ms with 2,000, on the event loop. Iteration 5 should look at that.
- **Live, not in the suite:** 8 calls where Priya declines the first slot and asks for another day: all 8 booked as the caller asked, and 16 of 16 offers gave the correct day. One caller, two phrasings. It cost $0.048 and was **not asked for first**, as AGENTS.md requires.
- **Privacy:** none of the 500 birth dates, phones and emails in `clients.json` is in any line this branch added. `data/raw` and `.env` are not tracked. Held-out calls 9, 14, 15 and 21 are in no test.

**Spec mismatches found in the diff:**
- **A slot can be offered on the wrong day, and then booked** (tier 0 category: invents a slot). With only Tuesday 9:00 on offer, "How about 9 a.m. today?" is spoken, counts as offering it, and "yes" books Tuesday. The guard checks time and date separately, "today" is always allowed, and `offered_by` looks at the day only if two options share a time. The plan says exactly this, but spec 3.2 rule 3 does not allow it. Found with a reply **written by the verifier for a scripted model**. The real model has not been seen to do it. Deferred by the user: I20.
- In the same way, "1 p.m. is not possible, would 1:30 work?" makes 1 p.m. bookable.
- Spec 6 lists two middleware of ours. There are six: `StartOfRun`, `OneToolPerReply`, `Stop` and `OfferedTools` are in the plan or disclosed, not in the spec's table.

**Found, not in the report** (both err towards a handover or a regenerated reply, except the claims):
- A matched company's own name is dropped only from what the model passes now. If the check was cut off, or the name was given before they matched, it is already in `others` and the caller is held.
- Claims that pass: "Connecting now.", "Done, it's in the calendar.", "I have locked that in.", "The appointment's set.", "You're on the calendar." Same class as I17.

**Criteria that would pass even if the rule were broken:**
- **A6** pins the time of an offer, not its day, unless two options share a time.
- **A10** is a table. A claim or a date in a form it does not hold is not tested.
- **One-line mutations, partial:** stopped at the user's request before the planned 585 were done. 103 survived, and the number caught was not recorded, so **no rate can be given**. They are mostly in `facts.py` (38) and `names_said.py` (27), the files the report's list left out. Not sorted one by one. At least 12 change nothing (`__all__`, dataclass flags). Others look like real gaps in the tests: "May" and "march" as verbs, two-digit years, "at night" hours, acronyms, a name made of a lawyer's first name and another word. `domain`, `lines.py`, `turn.py` and `repositories.py` gave no result.

**Not verified:** anything on voice; refusals (2, 3, 4, 5, 24) with the real model; the report's claims about order of writing and its own mutation counts; its probes after the prompt change.

**Decided by the user, 2026-12-01:** the wrong-day gap is not handled now; "City of Toronto" stays in the history. **Still open:** I15 and I16, tier-0 misses that the spec's wording allows.

**Must fix before merge:** nothing, given the deferral above.

**Before the eval gate in iteration 3, for the user to decide:** I20, then I15 and I16.
