# Iteration 1: Data and rules

## Plan (planner)

**Goal:** load the three files into SQLite and build the rules in spec 5 as plain, tested functions.
**Spec sections:** 4, 5, 8 row 1.
**Out of scope:** model, prompt, tools, CLI, voice, page, evals. `events` and `handoffs` are created, but nothing writes to them yet. Limits we accept for now: [improvements.md](../improvements.md).
**Approved 2026-11-30, already in the spec:** insurers as client parties, first and last names with two attempts, company matching numbers, and the routing defaults (P1-P9 in review).
**Never used here:** held-out calls 9, 14, 15 and 21. **Cost:** none, no network.

**Check first:**
- SQLite locking for the booking check and insert | a two-connection test | if `begin()` is not enough, `BEGIN IMMEDIATE`
- RapidFuzz under strict mypy | one import | if untyped, wrap it once in `domain/names.py`

**Build**, rules test first:

| Step | Files | Public signatures |
|---|---|---|
| 1 | `domain/model.py`, `domain/names.py` | Enums and frozen dataclasses · `words(name)` · `full_name(name) -> PersonName \| None` · `name_unclear(attempts) -> bool` · `same(a, b)` · `close(said, stored, limits, *, partial)` · `is_public_body(name)` |
| 2 | `data/schema.py`, `data/classify.py`, `data/load.py`, `ingest.py`, `settings.py` | `create_all(engine)` · `classify(summary)` · `load(raw_dir, engine, *, reset) -> LoadReport` · `RuleSettings` (clock, database, limits), separate so ingest needs no keys |
| 3 | `domain/identity.py`, `domain/conflict.py` | `identify(...) -> Identity` · `check_conflict(caller, others, book, limits) -> ConflictResult` |
| 4 | `domain/matters.py`, `domain/availability.py`, `domain/matching.py` | `which_matter(...)` · `free_now(...)`, `next_slots(...)` · `suitable(...) -> Ranked`, with a drop reason per lawyer |
| 5 | `domain/decide.py` | `decide(case, ranked, calendar, now) -> Decision` |
| 6 | `data/repositories.py` | Reads for the rules, including the conflict book · `book(call_id, lawyer_id, start) -> BOOKED \| TAKEN` |

**Notes for the implementer:**
- **`parties` columns:** matter, name, role (`CLIENT`, `ADVERSE`, `OTHER`), kind (person, company, public body), source (`field`, `summary`). Company if it has a legal suffix, ends in a word that company names in the data end in, or contains a digit.
- **Conflict** compares two lists: the caller with `ADVERSE` parties, and each other party with `clients` plus `CLIENT` parties. Open and closed matters count. The **stored** name's kind picks the rule.
- **Normalizing:** lowercase, no accents or punctuation, hyphens joined, titles, legal suffixes and a leading "the" dropped. People: `fuzz.ratio` on the joined words, the better of as-is and sorted. With three words or more, also on the first and last alone, and either may hold. First and last *only* misses 9 one-letter errors.
- **Public body:** the Crown and its aliases, or "City of", "Town of" and so on **without** a legal suffix.
- **Partial names** count only in the conflict lookups and in finding the matter. Never for identity, and never to earn a verified client's own-matter treatment.
- **Classify** by ordered patterns. One topic per kind of summary; product liability is `OTHER`. No area is an error in the report. Extract adverse names only from matters with an adverse party.
- **Rank:** same topic in the last 24 months (inclusive, `OTHER` never counts), earliest slot, lawyer id. Connect takes the best-ranked lawyer free now. Book offers three slots by time, then rank.
- **`decide` fails closed:** no clear gate, no side where the area has sides, or an unclear matter hands over.
- **Book:** unique per lawyer and time, and per call. Calendar check and insert in one transaction. A repeat returns the first booking.
- **Time** is naive Toronto time, as in the files.
- **Ingest** refuses to overwrite bookings, events or handoffs without `--reset`, and prints counts and ids, never names.

**Tests:** invented fixtures for rules. Tests on the real files live in `tests/realdata/` and skip without `data/raw`; **a skip counts as not run**. No birth dates, phones or names that are not already in `docs/`. *Mutant* is the same test with the rule broken, a strict xfail as in iteration 0.

**Acceptance**

| ID | Observable behaviour | Command that proves it |
|---|---|---|
| A1 | Load: 100 lawyers, 183 clients, 491 matters, 1,755 entries. 564 party rows: 344 adverse (4 from text), 28 client, 192 other. Every matter has an area, 4 have no topic. No names printed. Refuses without `--reset` when a booking exists. Mutants: area from the lawyer; "not insurer, so plaintiff" | `uv run pytest -q tests/data/test_classify.py tests/realdata/test_load.py` |
| A2 | Names and identity: "Priya", "Mrs. Raghunathan" and "Priya R." are not full names. One unclear attempt does not hand over, two do, new callers included. Matched, ambiguous and none, for people and companies. One wrong digit is none. New never counts as a failed try. Mutant: name alone matches | `uv run pytest -q tests/domain/test_names.py tests/domain/test_identity.py` |
| A3 | Conflict: every bullet of spec 5 fires, and the nearest case does not. Includes "North Gate", "The Halton Fabrication", a middle name, an insurer, a client naming their own insurer (held), "City of X" and "City of X Inc.", and a partial own-matter name that also fits another client (held). Mutants: one direction only, each way; middle name compared; partial name earns own-matter treatment | `uv run pytest -q tests/domain/test_conflict.py` |
| A4 | Real names: every adverse name, client and insurer is held, and so is every one-letter error. Exactly 4 of 183 verified clients are held. Mutants: people at 0.90; no two-letter rule | `uv run pytest -q tests/realdata/test_conflict.py` |
| A5 | Which matter: a party, area and topic find the right lawyer for all 365 open matters. Unknown party is a new problem. Mutant: topic ignored | `uv run pytest -q tests/domain/test_matters.py tests/realdata/test_matters.py` |
| A6 | Lawyers and time: each filter drops one and keeps the nearest. Slot and 24-month edges, bookings, weekends, Friday to Monday. Mutants: no side filter; bookings ignored | `uv run pytest -q tests/domain/test_matching.py tests/domain/test_availability.py` |
| A7 | Booking: two connections race, one row. Same call twice, one row. Over a calendar entry, refused. Mutant: no unique key | `uv run pytest -q tests/data/test_bookings.py` |
| A8 | Decide: every row fires, the nearest case does not, and the earlier row wins. Mutants: held checked after urgent; missing gate treated as clear | `uv run pytest -q tests/domain/test_decide.py` |
| A9 | Golden calls by rules alone: **1** book own lawyer at 12:00 · **3**, **4**, **5** held · **6** right client · **7** colleague, not `L016` · **8** connect `L031` or `L032` · **10** employee-side · **12** book `L002` · **13** not `L001` · **16** redirect · **22** connect `L009` · **24** held | `uv run pytest -q tests/realdata/test_calls.py` |
| A10 | `domain` imports nothing else from this project, does no I/O and never reads the clock | `uv run pytest -q tests/test_layers.py` |

**Standing checks:** format, lint, types, and all unit tests, including iteration 0's.
**BLOCKED if** a number above does not reproduce. Never adjust a threshold to make it fit. New ideas go to [improvements.md](../improvements.md), not into the code.

## Report (implementer)

**Status:** DONE. A1-A10 pass and every number in the plan reproduces. Not yet verified or accepted.

Run in a fresh clone of the last code commit with its own venv and a copy of `data/raw`. Every xfail is a strict mutant.

| ID | pass, fail or not run | Command | Last line of output, verbatim |
|---|---|---|---|
| A1 | pass | `uv run pytest -q tests/data/test_classify.py tests/realdata/test_load.py` | `54 passed, 3 xfailed in 0.48s` |
| A2 | pass | `uv run pytest -q tests/domain/test_names.py tests/domain/test_identity.py` | `113 passed, 2 xfailed in 0.09s` |
| A3 | pass | `uv run pytest -q tests/domain/test_conflict.py` | `66 passed, 4 xfailed in 0.08s` |
| A4 | pass | `uv run pytest -q tests/realdata/test_conflict.py` | `4 passed, 2 xfailed in 10.14s` |
| A5 | pass | `uv run pytest -q tests/domain/test_matters.py tests/realdata/test_matters.py` | `19 passed, 2 xfailed in 0.37s` |
| A6 | pass | `uv run pytest -q tests/domain/test_matching.py tests/domain/test_availability.py` | `57 passed, 4 xfailed in 0.09s` |
| A7 | pass | `uv run pytest -q tests/data/test_bookings.py` | `22 passed, 2 xfailed in 1.03s`, and 25 of 25 repeats in the main checkout |
| A8 | pass | `uv run pytest -q tests/domain/test_decide.py` | `61 passed, 5 xfailed in 0.10s` |
| A9 | pass | `uv run pytest -q tests/realdata/test_calls.py` | `13 passed in 0.22s` |
| A10 | pass | `uv run pytest -q tests/test_layers.py` | `23 passed in 0.04s` |

Without `data/raw` the 39 tests in `tests/realdata/` skip, and A4 and A9 then report nothing but skips.

**Standing checks** (same clone):
- format: `73 files already formatted` · lint: `All checks passed!` · types: `Success: no issues found in 33 source files`
- unit tests, with iteration 0's: `480 passed, 6 deselected, 33 xfailed in 91.90s (0:01:31)`

**Check first:**
- **SQLite:** `begin()` is not enough. In a two-connection probe both passed the check and both inserted. With `BEGIN IMMEDIATE` one did. Writing transactions use it, reads use plain `BEGIN`.
- **RapidFuzz** is typed (`py.typed`), so nothing is wrapped.

**A4 failed on its first run, because of my code, not the rule.** 5 of about 418,000 one-letter errors were missed. I had added "madam" and "ltee" to the dropped titles and suffixes, and a misheard "Adam" or "Lee" became one of them and vanished. No threshold changed. A failing test on invented names came first, then the lists were shortened. Suffixes too close to surnames (Co., LP, Ltee, ULC, "company") still show that a name is a company, but are no longer dropped.

**One-line mutations**, as the iteration 0 verifier did: 53 ran, 44 caught, 9 survived, and 1 more did not apply. Two survivors were redundant code, now removed. Seven were gaps in the tests, all closed and rerun as caught. The other 44 were not rerun after that. The list was mine, so it proves less than a verifier's would.

**Changed:** `domain/` model, names, identity, conflict, matters, availability, matching, decide · `data/` schema, classify, load, repositories · `ingest.py` · `settings.py` (`RuleSettings`) · `tests/` domain, data, realdata, `test_layers.py`, `test_settings.py` · `docs/improvements.md` (I12, I13, I14). No dependency and no model, prompt or threshold changed.

**Deviations from plan or spec:**
- `book` returns `BookResult(status, slot)` instead of a bare `BOOKED | TAKEN`. A repeat that asks for another slot must report the first one, or the agent could announce a booking this call does not have.
- `close` and `same` take a `StoredName` (normalized words and kind), because the stored kind picks the rule.

- **Tests and code were written together, step by step, not strictly test first.** From step 3 the code was usually written just before its tests. The normalizing fix did start with a failing test.
- **Intermediate commits** passed format, lint, types and the tests of `domain`, `data` and `realdata` that existed. The full suite with iteration 0's ran only at the end.

**Decisions made where the plan was silent:**
- **No new table for the calendar's window.** It is the first and last day with an entry: Nov 2 to 13, as in the file. Spec 4's eight tables are unchanged.
- **Partial names work both ways,** so "Allstate Insurance" holds against "Allstate". Crown aliases are one party.
- **`same` ignores a person's middle name** ("never counts against a match").
- **Own-matter treatment holds if either the name said or the name on file** is a client's.
- **A name with nothing left after normalizing is held**, the caller's or the other side's.
- **Ambiguous is a failed try**, so two of them hand over.
- **A matter's parties include its insurer** when finding the matter. It is held by the conflict check anyway.
- **An asked-for later time is never connected now.** `not_before` has no effect on urgent calls.
- **On their own matter the client's lawyer comes first**, and a lawyer they ask for by name is first among the colleagues. For everyone, the requested lawyer comes before the former one.
- **A colleague is never the own lawyer again**, so if nobody else has a slot it is a handover, even if the own lawyer has a later one.
- **`book` also refuses** a time that is not a real slot, and a lawyer who is on leave or unknown.
- **Topics:** one per kind of summary, 63 and `OTHER`. The five for personal injury are the spec's, so accident-benefit disputes are motor vehicle.

**Not verified:**
- 10x data and the 50 ms limit (iteration 5). Today, per call on this laptop: conflict check 1.2 ms, reading the book 3.1 ms, lawyers 1.4 ms, calendar 2.2 ms.
- The patterns in `classify` and `adverse_names` are written for these summaries. A summary worded otherwise gets no area, which the load reports as an error, and a name in it could be missed, which nothing reports.
- A9 assumes the model extracted every fact correctly.
- mypy covers `src` only, as configured.

**Found but not fixed.** None of these is a number in this plan, so none is BLOCKED. Three numbers in other documents did not reproduce. **Corrected with the user's agreement, after this report:** spec 5, spec 9, I9, and backlog Q11, which repeats the 16.
- **Spec 5: "settles 92 of the 95 clients".** 92 compares raw spellings. Ignoring suffixes, as the rule requires, gives **91**: one client has "X Inc." and "X Limited" with two lawyers. Area settles that client and the topic the other three, so A5 still finds all 365.
- **Spec 9: "16 of 183" held with near matching.** It is **17**. The 17th is close only when the words are sorted: without sorting, 16.
- **Improvements I9: 18 of 365.** It is **14** with these topics. A finer topic list is the likely reason. Not confirmed.
- **"City of X" without a suffix is exempt even if it is not a public body** (a shop called "City of Lights"). The plan asks for this, and it fails open. No client name is exempt today. **Accepted by the user as an edge case, recorded as I14.**
- I12 and I13 in [improvements.md](../improvements.md).

**Evals:** not applicable before iteration 3

**Next agent needs to know:**
- `which_matter` returns the matter. Build `Need` from its area, side and topic, with `own_lawyer`. `tests/realdata/test_calls.py` shows the whole path.
- A lawyer asked for by name is an id here. Turning a spoken name into one is iteration 2's.
- Iteration 2's `book` tool calls `Repository.book` in `shielded`, and speaks the slot in the result, never the one it asked for.
- `events` and `handoffs` exist and are empty. `handoffs` is unique per call.
- Iteration 0's verifier asked for a second-offer test in A5 before `book` exists. Out of scope here, so still to do.
- The voice suite is still the slow part of the unit tests. The A4 file adds 10 s.

## Verdict (verifier)

**ACCEPT.** The committed code does what the plan says, and every number in the plan reproduces. Verified at `c0b1db3` in a fresh clone with its own venv, no `.env` and a copy of `data/raw`. The code on `main` is identical: only documents changed since.

**Merged before this verdict** (`f57b634`, at the user's request). AGENTS.md asks for the verdict first. Nothing found here would have stopped the merge.

| ID | Reran? | Result | Matches the report? |
|---|---|---|---|
| A1 | Yes | `54 passed, 3 xfailed` | Yes |
| A2 | Yes | `113 passed, 2 xfailed` | Yes |
| A3 | Yes | `66 passed, 4 xfailed` | Yes |
| A4 | Yes | `4 passed, 2 xfailed` | Yes |
| A5 | Yes | `19 passed, 2 xfailed` | Yes |
| A6 | Yes | `57 passed, 4 xfailed` | Yes |
| A7 | Yes, 10 times | `22 passed, 2 xfailed` each time, no flake | Yes |
| A8 | Yes | `61 passed, 5 xfailed` | Yes |
| A9 | Yes | `13 passed` | Yes |
| A10 | Yes | `23 passed` | Yes |

**Standing checks:** format, lint and types clean; unit tests `480 passed, 6 deselected, 33 xfailed in 85.18s`. All eight code commits pass format, lint, types and the tests of `domain`, `data` and `realdata` that exist at that commit. Every mutant named in the plan exists and is strict. The plan was not edited after it was committed.

**Beyond the criteria**, each run against the committed code:
- **`decide` and `suitable` against an oracle** written from spec 5, the plan and the report's disclosed decisions, over 400 invented firms and calendars: 7,372,800 cases, 0 differences, 0 unsafe connections or bookings. It shares the report's readings, so it does not test those readings. It uses one area.
- **Booking race** in separate processes, 8 trials: 6 calls for one slot, always 1 winner; one call in 2 processes asking for several slots, always 1 booking.
- **Measured numbers:** 91, 92 and 95 of 95 clients, 14 of 365, 4 and 17 of 183, all as reported. Median per call: conflict check 1.0 ms, reading the book 2.9 ms, lawyers 1.3 ms, calendar 1.9 ms, slightly under the report.
- **Raw files:** every matter in `lawyers.json` is also in `clients.json`; the calendar's window and hours match the code; no client or insurer is exempt as a public body; 4 open matters have an own lawyer who is dropped, all on leave.
- **Privacy:** no birth date, phone or email from the files in any file this iteration touched under `src/` or `tests/`, or in this one. `data/raw` and `.env` are not tracked. Held-out calls 9, 14, 15 and 21 are in no test.

**Spec mismatches found in the diff:**
- **A lawyer asked for by name does not go first on the client's own matter.** Spec 5 says they go first if they pass the filters. The code puts the own lawyer first, even when the requested lawyer is free now and the own lawyer only has a later slot. Spec row 5 reads the other way, so the spec is unclear. Disclosed in the report. **The user should settle it in the spec before `find_option` is built.**
- **An asked-for later time is ignored on urgent calls.** The spec is silent, and it changes behaviour. Disclosed.
- **Co., LP, Ltee and ULC are kept when comparing,** though spec 5 says "Inc., Ltd. ... and so on". Disclosed, with a good reason (surnames). No name on file ends in one.
- The spec has moved on since this plan (`outcomes`, *incomplete*, new company). The code does not do these. They are iteration 2's, not a fault here.

**Found, not in the report:** **"Inc." alone as the other side is `clear`**, because `words` always keeps the last word. The report says a name with nothing left is held, and this one keeps "inc". Unlikely from a caller. Iteration 2's *incomplete* rule exempts names with a legal suffix, so as written it would not catch this either.

**Criteria that would pass even if the rule were broken.** 131 one-line mutations ran against the tests of `domain`, `data`, `realdata`, layers and settings. 121 were caught, 10 survived, and 2 more did not apply. Three survivors change nothing I could find: combining marks are dropped anyway, real slots are aligned, and the company endings from parties change no kind in the data. One is the safer behaviour: dropping a lone suffix holds it. **Six are real gaps:**
- **Closed own matters.** If they no longer earn own-matter treatment, 5 of 532 gate results change and no test fails.
- **`handoffs` unique per call.** Nothing tests it, and spec 3.2 rule 2 will rely on it.
- **A company with no phone on file.** If the check for an empty phone goes, a blank phone would match it. No client has one today.
- **`ingest` exit code.** Returning 0 when a matter has no area or side is not caught.
- **Several matters with one lawyer:** "newest" is not pinned, only the topic.
- **Jr. and Sr.** are dropped, and nothing tests it.

A9 call 16 sets `handled=False` by hand, so it only proves row 3. Whether the firm handles a request is decided in iteration 2.

**Not verified:** 10x data and the 50 ms limit (iteration 5). Summaries worded differently from these. Anything the model extracts. The report's account of which tests came before which code, its own mutation counts, and the cause of its first A4 failure: the history does not show them.

**Must fix before merge:** nothing.

**Fix in iteration 2, before the tools that rely on them:**
1. A test that a second handoff for a call is refused, when `handoffs` is first written.
2. A name that is only a legal suffix is never `clear`.
3. Tests for the closed own-matter and empty-phone gaps.
4. Iteration 0's second-offer test (A5 there), still to do before `book` exists.
