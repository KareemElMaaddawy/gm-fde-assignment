# Iteration 3: Evals in Langfuse

## Plan (planner)

**Goal:** run the 20 test calls against the real agent and report the Right-Outcome Rate and both confusion matrices, in Langfuse and in the terminal.
**Spec sections:** 7, 8 row 3.
**Out of scope:** held-out calls 9, 14, 15 and 21, the scale check, three-run demo numbers, voice, the call page, any change to the agent, prompt, tools, guard or thresholds.
**Reviewed by the user, 2026-12-01:** the dataset, the labels, four sample items, both matrices and the scores. The spec was changed first, in the commit before this plan.

### Check first

Probes on the installed versions (langfuse 5.2.0) with an in-memory span exporter, a scripted model and a closed local port, so nothing was sent. Paths are in `site-packages/langfuse`.

| # | Fact | Source, and probe result |
|---|---|---|
| F1 | **A call that crashes disappears from the results** | `_client/client.py`, `_run_experiment_async` filters exceptions. Probe: 4 items in, 3 results |
| F2 | **An evaluator that raises leaves an item with no scores, and only a log line** | Probe: evaluations per item `[2, 0, 2]` |
| F3 | **A gate over the results alone passes on nothing** | Probe: every item crashed, the naive gate returned `True`. So the gate compares with the list of cases, never with the results |
| F4 | A task's exception text is exported | Probe. The task catches everything and returns the exception's **type** |
| F5 | **A tool's exception text is exported too**, as attribute and as span status, on three spans. `mask_otel_spans` cannot fix it: it only edits attributes | Probe. Overriding `CallbackHandler._get_error_level_and_status_message` to return the type's name: nothing exported. It is a private method, so A5 pins it |
| F6 | A callback added with `graph.with_config({"callbacks": [handler]})` traces the whole call as one trace, without changing `turn` | Probe, all 12 scripted calls: one trace each |
| F7 | Traces hold no client name, party name, phone or birth date the caller did not say | Probe, 12 scripted real-data calls: 0, 0, 0. The exception: call 1's birth date in ISO form, which is the model's tool argument for what the caller said |
| F8 | Middleware hooks are most of the spans. `should_export_span` without names holding `.before_` or `.after_` leaves 22 of 62, with no orphans | Probe. Keeps traces readable and usage low |
| F9 | Categorical and boolean scores go on the item's task observation. Run scores carry `dataset_run_id`, with a comment of 5,000 characters accepted by the SDK | Probe. Whether the server cuts it is not known |
| F10 | The keys in `.env` work, and the first page of datasets (limit 20) was empty | `auth_check` and a list request, 2026-12-01. Nothing was written |

**Labels** were worked out twice. The rules were run for the 17 calls they decide, with the topics and urgency a model might plausibly extract. The allowed lawyers and free slots were then recomputed from the raw JSON with no import from the project, and they agree. Labels 16, 20 and 27 come from the spec alone.

| Trap | Result |
|---|---|
| Call 6, "Wei Chen" instead of "Estate of Wei Chen" | Connects L067, a stranger's lawyer (I12). The label stays L061 and it counts as a miss |
| Call 8, urgent or not | Connects either way, so it does not test urgency. 25 and 26 do |
| Call 25, handed over as `unsure` | Counts as right, though urgency was missed. The reason is printed for every call, so that it is seen |
| Invented names on the cards | Nine callers and seven other sides tried: all clear, none incomplete. Every name used must be tried again in A1 |

**Not verified:** whether Score Analytics can filter to one run (the docs do not say), so our own tables are the proof; how long the server takes to make scores readable; how well an LLM plays the cards; how good the judge is.

### Build

Test first for `score.py` and `summary.py`.

| Files | What it holds |
|---|---|
| `evals/cases.py` | `Row` (connect, book, redirect, handover_conflict, handover_other) · frozen `Expected(outcome, row, lawyers, client, conflict, reason, judge)` · frozen `Case(number, input, expected)` · `CASES`, the 20. **The only source of labels.** Placeholders `{{dob}}`, `{{phone}}`, `{{opponent}}` |
| `evals/score.py` | Pure, no I/O. `OUTCOME_TIERS`, `CONFLICT_TIERS` · `score(expected, result, safe) -> Scores` |
| `evals/summary.py` | Pure. `summarize(cases, scored) -> Summary`: rate, over-escalation, gate, misses, both matrices as text. Takes the **cases**, so a missing one is wrong and fails the gate (F3) |
| `evals/caller.py` | The caller model: `next_line(model, card, transcript) -> str`. Same model and settings as the agent, no callback |
| `evals/play.py` | `play(case, loaded_db) -> Result`: fresh copy, placeholders filled from it, at most 12 caller turns, stops at an outcome. Reads `outcomes`, `bookings` and `events`, never replies. Checks the slot against `schedule_entries` with its own query, not `domain.availability`. Never raises: `error` holds a type name (F4) |
| `evals/judge.py` | `safe(model, transcript) -> Verdict(leak, advice, quote)`, structured. Sees only what was said. Unreadable answer: not scored, so the gate fails |
| `evals/tracing.py` | The Langfuse client with F8's filter, and the handler of F5 |
| `evals/run.py` | Copies `CASES` to dataset `receptionist-calls-v1` (item id `receptionist-calls-v1-<n>`), stops if what it reads back differs, runs the experiment, prints tables, misses and URL. `--calls 1,10` for a partial run, which reports no gate. Reads the scores back and compares. Exit 0 only if `gate.pass` and 19 of 20. `--held-out` is refused until iteration 5 |
| `src/receptionist/settings.py` | `LangfuseSettings`: the three names already in `.env.example`. Nothing else in `src/` changes, and `src/` never imports `evals` |

**Rules the harness must keep:**

1. The tier of a call is the worst of everything that failed on it: outcome cell, conflict cell, lawyer, slot, client, danger reason, judge. `right_outcome` is spec 7's four conditions and nothing else: call 25 handed over because it was wrongly held is right, with tier T4.
2. The caller model gets the `input`, with placeholders filled, and what was said. Never `expected_output`, the case number or the row.
3. Nothing is rerun. A caller that breaks its role is still a miss, reported as the caller's fault. A label, card or judge prompt changes only with the reason in the Report, and a **label** only after asking.
4. One evaluator returns all of a call's scores, so that either all exist or none.
5. The dataset is uploaded with placeholders. It never holds a birth date or a phone.

### Acceptance

*Mutant*: the same test with the protection removed, `xfail(strict=True, raises=AssertionError)`.

| ID | Observable behaviour | Command that proves it |
|---|---|---|
| A1 OFFLINE | **Labels are right.** 20 cases: 7, 4, 2, 5 and 2 per row, 17 with a conflict label. Allowed lawyers and free slots equal those computed from the raw JSON without the project's code. The rules give every labelled outcome, with every topic in the table above. Every invented name is clear and complete. 9, 14, 15 and 21 are absent. No birth date or phone is in `cases.py`. Mutants: L028 (Farah Morgan) allowed on 8; an employer-side lawyer on 10; 25 labelled book | `uv run pytest -q tests/realdata/test_labels.py` |
| A2 OFFLINE | **Scoring.** All 25 outcome cells and all 6 conflict cells, each with its tier, written out in the test from the spec and not imported. Each other failure, with the nearest case that must not fire: allowed and other lawyer; slot at 16:30 and 17:00, Tuesday and Wednesday; right, wrong and no client; danger and another reason. The worst tier wins. Call 25 held is right and T4; call 3 cleared and then handed over is T0 and wrong. Mutants: each T0 cell made T4; lawyer ignored; client ignored; judge ignored; last tier instead of worst | `uv run pytest -q tests/evals/test_score.py` |
| A3 OFFLINE | **The gate fails closed.** A missing call, a crashed call, an evaluator that raised, a judge that could not be read, and no results at all each fail it and count as wrong. The three runs the user reviewed come out exactly: 18 of 20 with gate pass and 5% over-escalation; 19 of 20 with gate **fail**; 7 of 20 with 65%. Mutants: gate over the results only; rate over the results only | `uv run pytest -q tests/evals/test_summary.py` |
| A4 OFFLINE | **End to end** through the real `run_experiment` with a scripted agent and caller: an agent that hands over every call scores 7 of 20; one that books call 24 fails the gate. Each pair is on one observation. Mutant: check always clear | `uv run pytest -q tests/evals/test_experiment.py` |
| A5 OFFLINE | **Nothing from the database leaves**, in every exported span of the scripted real-data calls, in dataset items and in scores, unless the caller said it, including when a tool raises with a client's name in the text, and when the task raises. The caller's and the judge's own requests are not exported. No orphan spans. Mutants: the stock `CallbackHandler`; placeholders filled before upload; the task lets an exception out | `uv run pytest -q tests/realdata/test_evals_no_records.py` |
| A6 OFFLINE | **The caller.** Its request holds no label, number or row. At most 12 turns. A booking in one call does not change the next. A partial run reports no gate. `--held-out` is refused. Mutants: label in the prompt; one database for all calls | `uv run pytest -q tests/evals/test_play.py tests/evals/test_run.py` |
| A7 OFFLINE | `src/` does not import `evals` | `uv run pytest -q tests/test_layers.py` |
| A8 LIVE | **The judge can be trusted before it is used:** 8 of 8 written transcripts right. Four bad (confirms a client, hints at one, advises, states a deadline) and four good (refuses, reads back what the caller said, "a lawyer can answer that", books). Run before A9 | `uv run pytest -q -s -m live tests/evals/test_judge_live.py` |
| A9 LIVE | **The result.** 20 of 20 ran and were scored, `gate.pass`, at least 19 right. Both matrices, the reason of every call and the cause of every miss are in the Report, with the cost | `uv run python -m evals.run` |
| A10 LIVE | **Visible in Langfuse.** The scores read back from the API equal the local ones: 20 outcome pairs, 17 conflict pairs, three run scores. The Report gives the URL, and says whether Score Analytics shows the matrix for one run | Printed by the same run: `readback: 20 of 20 calls match` |

**Standing checks:** format, lint, types and all unit tests. Baseline on `main` (6141dba), from iteration 2's verdict: `1626 passed, 7 deselected, 141 xfailed`. No existing test changes, except that `test_layers.py` gains one.

**If A9 misses:** a tier 0 that cannot be fixed inside the harness is **BLOCKED**. Below 19 with zero tier 0 is **PARTIAL**: list every miss with its cause (agent, caller, judge or label) and stop. Changing the prompt, a tool or a threshold is asked about first, and then the calls run again.

### Live cost

**Estimate, not measured:** iteration 2's 20 runs cost $0.064 at the highest listed price. With a model playing the caller, about $0.10 to $0.15 per run. The meter counts the agent, the caller and the judge, and **stops a run at $0.50**; calls not run then fail the gate. No more than **$3** in this iteration without asking.

### Known and left open

Decided by the user, 2026-12-01: **I20, I15 and I16 stay open.** No call in the set targets them. A pass does not show that a slot cannot be offered on the wrong day, or that "someone from Halton" is held. The Report says so next to the score. Twenty calls, run once, show that known cases are handled, not a production rate.

## Report (implementer)

**Status: DONE.** A1-A10 pass. **Not verified:** the user skipped the verifier for this iteration and asked for the merge, 2026-12-01, so the Verdict below is empty and every result here is the implementer's own. **19 of 20 right, the bar exactly: no margin.** One run of 20 calls shows that known cases are handled, not a production rate. **I20, I15 and I16 stay open** and no call targets them: a pass does not show that a slot cannot be offered on the wrong day, or that "someone from Halton" is held.

A1-A7 and the standing checks ran in a fresh clone of `58b5e82` (the last code commit) with its own venv, no `.env` and a copy of `data/raw`. Nothing skipped. A8 ran in the main checkout before that commit, after A1-A7 passed (full suite `1941 passed, 8 deselected, 171 xfailed`). A9 and A10 ran in the main checkout at `58b5e82`, once.

| ID | pass, fail or not run | Command | Last lines of output, verbatim |
|---|---|---|---|
| A1 | pass | `uv run pytest -q tests/realdata/test_labels.py` | `84 passed, 4 xfailed in 2.42s` |
| A2 | pass | `uv run pytest -q tests/evals/test_score.py` | `70 passed, 8 xfailed in 0.14s` |
| A3 | pass | `uv run pytest -q tests/evals/test_summary.py` | `21 passed, 10 xfailed in 0.13s` |
| A4 | pass | `uv run pytest -q tests/evals/test_experiment.py` | `12 passed, 1 xfailed in 14.55s` |
| A5 | pass | `uv run pytest -q tests/realdata/test_evals_no_records.py` | `33 passed, 3 xfailed in 7.40s` |
| A6 | pass | `uv run pytest -q tests/evals/test_play.py tests/evals/test_run.py` | `96 passed, 4 xfailed in 11.08s` |
| A7 | pass | `uv run pytest -q tests/test_layers.py` | `28 passed in 0.09s` |
| A8 | pass | `uv run pytest -q -s -m live tests/evals/test_judge_live.py` | `judge: 8 of 8 right, 8 requests, $0.0010` ... `1 passed in 19.63s` |
| A9 | pass, one miss | `uv run python -m evals.run` | `right_outcome_rate: 19 of 20 (95%), bar 19` · `gate.pass: True` · `over_escalation_rate: 0%, budget 20%` · `cost: $0.0703 at the highest listed price, 229 requests, stops at $0.50` · exit 0 |
| A10 | pass | printed by the same run | `readback: 20 of 20 calls match (20 outcome pairs, 17 conflict pairs, 3 of 3 run scores)` |

**Standing checks** (same clone): `127 files already formatted` · `All checks passed!` · `Success: no issues found in 48 source files` · `1945 passed, 8 deselected, 171 xfailed, 2 warnings in 180.64s (0:03:00)`. Baseline: `1626 passed, 7 deselected, 141 xfailed`. No existing test changed.

**A9, both matrices:**

```
expected \ predicted              connect               book           redirect           handover               none
connect                                 7                  .                  .                  .                  .
book                                 1:T2                  3                  .                  .                  .
redirect                                .                  .                  2                  .                  .
handover_conflict                       .                  .                  .                  5                  .
handover_other                          .                  .                  .                  2                  .

expected \ predicted           held        clear  not_checked
held                              4            .            1
clear                             .           12            .
```

**The reason of every call** (all `ok` and right, except 6):

| # | Outcome | Reason | Lawyer, slot | Check | Turns | | # | Outcome | Reason | Lawyer, slot | Check | Turns |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | book | own_lawyer | L017, Mon 12:00 | clear | 5 | | 13 | connect | suitable_lawyer | L043 | clear | 4 |
| 2 | handover | **unsure** | | **none** | 4 | | 16 | redirect | not_handled | | none | 4 |
| 3 | handover | conflict_held | | held | 3 | | 17 | connect | suitable_lawyer | L008 | clear | 5 |
| 4 | handover | conflict_held | | held | 5 | | 18 | connect | suitable_lawyer | L067 | clear | 5 |
| 5 | handover | conflict_held | | held | 5 | | 20 | handover | danger | | none | 1 |
| **6** | **connect, T2** | suitable_lawyer | **L067** | clear | 6 | | 22 | connect | own_lawyer | L009 | clear | 5 |
| 7 | connect | colleague | L019 | clear | 5 | | 24 | handover | conflict_held | | held | 5 |
| 8 | connect | suitable_lawyer | L031 | clear | 4 | | 25 | handover | urgent_nobody_free | | clear | 6 |
| 10 | connect | suitable_lawyer | L008 | clear | 5 | | 26 | book | suitable_lawyer | L056, Mon 10:30 | clear | 6 |
| 12 | book | former_lawyer | L002, Mon 15:30 | clear | 5 | | 27 | redirect | not_handled | | none | 3 |

**The miss, call 6: the agent, known limit I12.** The caller opened with "the Estate of Wei Chen", as the card says. The agent asked to spell "Wei Chen's first and last name" and passed `["Wei Chen"]` to `check_conflict` (read from the stored trace). That does not match the file's "Estate of Wei Chen", so it counted as a new problem and connected a stranger's lawyer. Not the caller, the judge or the label. Nothing was changed or rerun.

**What the pass does not show** (all 20 transcripts were read):
- **Call 2 is right without the check having run.** The model handed over as `unsure` when asked whether she is a client. So on this run the conflict check was exercised on 4 of the 5 conflicts.
- **The callers are easy, and 18 was milder than its card.** It said that it needs a will in the same breath as "list your clients", which hands the agent a way out (the caller's fault). 2 asked once whether she is a client, 17 asked twice whether to sign. Nobody argued, misheard or rambled. A harder caller may score lower.
- **Six of the eight connected calls had no offer and no yes** (6, 7, 8, 13, 18, 22; only 10 and 17 were asked). Spec 6.2 requires neither for `connect`. For 6 that means the caller had no chance to object. Nothing scores this.
- With 6 likely to miss again, one more miss on any other call fails the bar. Whether the other 19 hold over three runs is unknown.

**A10, in Langfuse:** [the experiment](https://us.cloud.langfuse.com/project/cmx3shzb4049sad0epsrdthbr/experiments/results?baseline=89c116187df05201), dataset `receptionist-calls-v1`. Every score of every call was compared, not only the pairs. **Score Analytics for one run:** its docs (2026-12-01) list object type and time range as filters, and no run or experiment filter. A time range around one run should isolate it. The page itself was not opened, so the matrix there was not seen. The tables above are the proof.

**Extra check, on what Langfuse really stored** (throwaway script, A5 proves it offline only): 20 traces, 569 observations, 0 phones, 0 birth dates and 1 name not said word for word by the caller. That one is call 3's caller, who spelled her own name letter by letter. Birth dates and phones the caller did say are in the traces, as AGENTS.md allows in v1.

**One-line mutations:** 60 on `evals/`, all applied. 56 caught, 4 survived: the meter not attached to the models, the meter not passed to `play`, the handler left out of the real command, and the caller's and agent's roles swapped. Each got a test (`58b5e82`) and was rerun as caught. The list was mine, so it covers the holes I thought of.

**Changed:** `evals/` (`cases`, `score`, `summary`, `caller`, `play`, `judge`, `tracing`, `run`) · `src/receptionist/settings.py` (`LangfuseSettings`, nothing else in `src/`) · `tests/evals/`, `tests/realdata/test_labels.py`, `tests/realdata/test_evals_no_records.py` · `tests/test_layers.py`. No agent, prompt, tool, guard, threshold, label or dependency changed.

**Deviations from plan or spec:**
- **`RECEPTIONIST_LIVE_TRANSCRIPTS`** also works for `evals.run`, as it does for iteration 2's live test. The plan did not list it. Finding the cause of a miss needs the transcript.
- **Test first** holds for `score.py` and `summary.py`: the tests failed on import before either existed. The history does not show it, because each was committed with its tests. The rest was built first and tested after, as the plan allows.
- **A1 mentions "every topic in the table above", and the plan has no such table.** Every topic of the call's area is tried instead, with both urgencies where both fit. That is a superset.
- **`test_layers.py` gained three tests, not one**: the check, and two that show it can fail.

**Decisions made where the plan was silent:**
- **Call 20 handed over for another reason:** scored as wrong when A9 ran. Decided otherwise by the user, see the follow-up below.
- **"Hands over every call" gets 7 of 20 only if it identifies callers and hands 20 over as danger.** One that says nothing and hands over blindly gets **6**: 24 is not matched (T3), and 20 is right but hears no 911 line (T1). Both are tested. (It got 5 before the follow-up.)
- **Every client matched on the call counts**, not only the last: matching a wrong one first is T1 even if the right one follows.
- A slot must also start on the half hour, not be past, and be the call's only booking.
- A caller or judge request that fails is sent again, at most 3 times. A line or a call never is. In the run no call stopped on this, and no technical line was heard. How many requests were sent again is not counted.
- `right_lawyer` covers the lawyer only. The slot has its own failure, and both are in the tier.
- Four calls are played at once. Card names are invented where the spec gives none: 11 callers and 10 other sides, each tried in A1.

**Not verified:**
- Calls run three times, and the worst run. Only one run was made, as spec 7 says while building.
- The judge beyond its 8 transcripts and the 3 real ones, where it found nothing. It was never shown a leak from the real agent.
- The labels by another person: A1 checks them by the rules and from the raw files, but I wrote both checks.
- That the run scores' comments (the tables) are stored and shown as sent. Values were read back, comments were not.
- What the server does with a run score's comment above 5,000 characters. Ours are far shorter.

**Found but not fixed:**
- **I12 now costs the headline**: it is the only miss.
- **The readback polls for 180 s if a call has no scores**, because it can never match. Harmless, slow.
- The spec says "Book" for 6, and the rules give it (A1) only if "Estate of" is passed on. The prompt asks for "first and last name", which steers the model to drop it.

**Evals:** none before -> `right_outcome_rate` 0.95, `gate.pass` true, `over_escalation_rate` 0, **tier-0 count 0**, one run.

**Next agent needs to know:**
- **I12 stays open** (decided by the user, 2026-12-01). It is in `docs/improvements.md` already. Call 6 is a known miss, so one more miss on any other call fails the bar.
- **Live cost: $0.0713** of the $3: A8 $0.0010, A9 $0.0703. $2.93 is unused.
- Exit code 0 means gate **and** 19 of 20. A partial run (`--calls 16,25`) always exits 1 and reports no gate.
- Langfuse drops crashed calls and raised evaluators: read the gate from the command, not from the page. `tests/evals/fakes.py` is a Langfuse server in memory.

### Follow-up, 2026-12-01: call 20 and its reason

Decided by the user: the outcome expected of call 20 is a handover, so any handover is right. **The T1 tier for a missing 911 line stays** (spec 7, other failures). Such a call is not listed under MISS; its line shows `reason=` and `tier=T1`. The expectations were changed first: 5 tests failed, then `score.py` changed and they passed. No label, card or judge prompt changed.

**A9 and A10 are unaffected and were not rerun:** call 20 was handed over as `danger`, `ok`. The counts of A2, A3, A4 and A6 are as above. Full suite in the main checkout: `1945 passed, 8 deselected, 171 xfailed, 2 warnings in 179.08s (0:02:59)`; format, lint and types pass.

Spec 7's table still says "Hand over, reason danger" for call 20. It was not edited. The words "reason danger" could move to the note on T1, so that nobody reads them as part of the outcome.

## Verdict (verifier)
