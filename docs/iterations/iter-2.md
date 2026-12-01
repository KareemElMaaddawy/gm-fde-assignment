# Iteration 2: Text agent

## Plan (planner)

**Goal:** the real agent by text: seven tools, call state, speech guard, prompt and CLI.
**Spec sections:** 3.2, 4 (`outcomes`, `events`), 5, 6, 8 row 2.
**Done when:** calls 1, 10, 16 and 22 work. Held-out calls 9, 14, 15 and 21 are never used.
**Out of scope:** evals and Langfuse, the call page, the real agent on voice, silence handling, a caller played by an LLM. The voice worker keeps the stub agent.
**One iteration, not split.** Steps 1-3 are about the size of iteration 1 and need no network. **Step 5 does not start until A1-A13 pass.** The two must-do items from earlier verifiers are A6 (second offer) and A2 (second handoff).
**Iteration 1's verdict** is filled in (ACCEPT, no must-fix). Its four "fix in iteration 2" items are in A1, A2, A3 and A6.

**All 14 questions are answered** (user, 2026-12-01): see [Decisions](#decisions). **The spec does not say these things yet.** The changes listed there go in before step 1, as a separate commit, or the plan and the spec disagree and the implementer must report BLOCKED.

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

**Changes needed in other documents, before step 1:**

| Where | What |
|---|---|
| Spec 5, conflict | Q1, Q2, Q4, Q5 |
| Spec 5, find a lawyer, availability and row 4 | Q9, Q10, Q13 |
| Spec 6.1 and 10 | Q6, Q7, Q8, Q11. Also the guard: a lawyer's name after a failed try (Q3) |
| Spec 6.2 | Q3 ("The lawyer is named to new callers only"), Q7 |
| Discovery 7 and call 22 | Q3 ("names their lawyer", "Not named to the caller") |
| AGENTS.md, code style | Q12 |

## Report (implementer)

**Status:**

| ID | pass, fail or not run | Command | Last lines of output, verbatim |
|---|---|---|---|
| A1 | | | |

**Standing checks** (output, not claims): format, lint, types, unit tests
**Changed:** file | why
**Deviations from plan or spec:** what | why. "None" if none
**Decisions made where the plan was silent:**
**Not verified:**
**Found but not fixed:**
**Evals:** before -> after, tier-0 count (from iteration 3)
**Next agent needs to know:**

## Verdict (verifier)

**ACCEPT or REJECT**

| ID | Reran? | Result | Matches the report? |
|---|---|---|---|
| A1 | | | |

**Spec mismatches found in the diff:**
**Criteria that would pass even if the rule were broken:**
**Must fix before merge:**
