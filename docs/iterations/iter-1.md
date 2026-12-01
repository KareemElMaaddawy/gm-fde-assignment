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

## Verdict (verifier)
