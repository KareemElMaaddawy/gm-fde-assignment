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

## Verdict (verifier)
