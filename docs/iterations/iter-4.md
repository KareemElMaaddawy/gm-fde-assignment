# Iteration 4: The page, and the real agent on voice

## Plan (planner)

**Goal:** you open one page, press Call, speak to the real receptionist, and read what it decided and why.
**Spec sections:** 2, 3.1 (silence), 3.2, 4 (events), 8 row 4.
**Out of scope:** any change to the prompt, tools, guard, model or rules, Langfuse traces of voice calls, push-to-talk, log-in, mobile layout, deployment, live captions while someone is still speaking, I12, I15, I16, I20.
**Changed first:** spec 2, 3.1, 4, 6 and 9, and `AGENTS.md` (stack, commands, layout, style). The stack was left to the planner by the user, 2026-12-01. **Confirmed by the user, 2026-12-01:** 15 s of silence, and one page: it is the firm's, to see the decisions, and placing the call from it is fine for the demo. The words "Are you still there?" and the reason `silence` were put to the user with the plan and not objected to.

### Check first

Probes on the installed versions. The throwaway code is not in the repository.

| # | Fact | Source, and probe result |
|---|---|---|
| F1 | **The real agent already works on voice**: the worker only has to build it instead of the stub | Probe through a real `AgentSession`, scripted model, invented firm. Offer heard in full, then "yes": booked. Talked over, then "yes": **not booked**, offered again |
| F2 | **Nothing recorded says why it was offered twice.** A refused `book` is not an event, and neither is an interruption. Hence the `played` event | Same probe, events read back |
| F3 | **The second silence never fires on its own.** After "away" the timer restarts only if the caller is `listening`, and they stay `away` | `agent_session.py:2408`. Probe, 1 s limit: without `reset_away_timer()` one "away", with it two |
| F4 | The timer runs only while the agent listens, so it cannot fire during a tool | `agent_session.py:2408-2411` |
| F5 | **An inline callback reconnects the call.** `onError` is a dependency of `LiveKitRoom`'s connect effect. All callbacks go through `useCallback`, and the component is unmounted on disconnect. No `StrictMode`: it mounts twice in dev | `useLiveKitRoom.ts` |
| F6 | `useSession`, which the quickstart uses, is beta and keeps one room and a cached token. `LiveKitRoom` with `key={call_id}` gives a new room per call | Probe in headless Chrome on a local server, two calls in one page: 2 tokens, 2 sockets, 2 sessions, no page error. No worker ran, so **no audio and no agent state was seen** |
| F7 | These versions install, type-check and build together: react 19.3.1, vite 8.4.0, @vitejs/plugin-react 6, typescript 7.0.2, vitest 5.1.2, livekit-client 2.26.0, @livekit/components-react 2.9.26, @livekit/components-styles 1.2.0 | `tsc` and `vite build`: passed. Vitest was installed, not run |
| F8 | **A missing database becomes an empty one when opened**, and then "the file exists" passes. Check that `lawyers` has rows, without creating the file | Happened while planning. There is no `data/receptionist.db` now: run `ingest` |
| F9 | Every event has the same time, because the clock is frozen. Newest first means by highest event id | `middleware.py`, `repositories.py` |
| F10 | A new `Reason` is not a schema change: the column is a `VARCHAR` with no check | Generated DDL |

### Build

Test first for `silence.py`, `calls.py` and `view.ts`.

| Step | Files | What it holds |
|---|---|---|
| 1 | `domain/model.py` · `agent/lines.py` | `Reason.SILENCE` · `STILL_THERE` |
| 2 | `agent/firm.py` | `open_firm(rules) -> Firm`, moved from `cli.py`, raises `NotLoaded` (F8). Used by `cli`, the worker and the web app. Each prints "run `python -m receptionist.ingest`" and exits 1 |
| 3 | `voice/record.py` | `Recorder(firm, context)`: `spoken(text)` and `played(in_full, latency)`, both shielded, tasks kept until done. `TurnRecorder` calls `played` for each assistant item. The backstop calls `spoken` for the technical line. The guard already logs everything else |
| 4 | `voice/silence.py` | `SilenceWatch(session, firm, context, recorder)`, on `user_state_changed`. Outcome exists: nothing. First time: say `STILL_THERE`, `reset_away_timer()` (F3). Second time: `hand_over(SILENCE)`, shielded, then `context.speak(line)` and say it, where the line is that of the outcome **returned**, not the one asked for. A caller message resets the count; a noise without words does not |
| 5 | `voice/session.py`, `voice/worker.py` | `build_session(..., away_s=15.0)`. The worker builds the real agent and starts the watch. The greeting is logged |
| 6 | `data/calls.py` | `CallLog(engine)`, read only: `calls() -> list[CallRow]`, newest 50 · `call(call_id) -> CallRecord` (outcome, handoff reason, events in order, names of the lawyers mentioned). **Reads no client or party table** |
| 7 | `web/app.py` | `GET /token` also returns `call_id`, the room's name · `GET /api/calls` · `GET /api/calls/{call_id}`, empty if nothing is recorded yet · the built page from `frontend/dist`, or a 503 that names the build command. `static/index.html` is deleted. Still loopback only |
| 8 | `frontend/` | `package.json`, lock, `vite.config.ts` (dev proxy to port 8000), `index.html` · `src/api.ts` · `src/view.ts` · `src/App.tsx` · `src/Call.tsx` · `src/Record.tsx` · `src/style.css` · `src/view.test.ts` |
| 9 | `README.md` · `.gitignore` | How to run a call · `node_modules`, `frontend/dist` |

**The page**, one screen:

```
┌ Calls ───────┬ Call ────────────────────┬ Decision and why ────────────┐
│ ● this call  │  Lakeshore Davies LLP    │ BOOK · suitable lawyer       │
│ book         │  [ bars ]  Listening     │ Bruno Castellane, Mon 1:00 PM│
│ handover     │  [Call] [Mute] [Hang up] │ 1 Caller: new                │
│ connect      │                          │ 2 Conflict check: clear      │
│              │  Caller: I need a will   │ 3 Offered: 1:00, 1:30, 2:00  │
│              │  Agent:  I can offer ... │   ranked 2, not suitable 6:  │
│              │          cut off · 2.1 s │   5 wrong area, 1 inactive   │
└──────────────┴──────────────────────────┴──────────────────────────────┘
```

1. **One source.** The transcript and the decision both come from `GET /api/calls/{id}`, polled every second during a call. A past call is the same view without the polling. No LiveKit transcription.
2. `view.ts` turns events into transcript lines and steps. `played` belongs to the last `spoken` before it. An unknown event kind is shown by name, never dropped and never a crash.
3. State from `useVoiceAssistant`: Connecting, Listening, Thinking, Speaking. A past call can be read while nobody is calling; during a call the list is disabled.
4. **Failures say what to do:** microphone refused, LiveKit server not running, the page's server not answering, and nobody answering within 15 s ("Is the voice worker running?").
5. An outcome does not hang up. The caller does, as in spec 6.1.
6. The page decides nothing. It shows `held` and its kind, so the right column is marked **"Firm only"**.

### Acceptance

*Mutant*: the same test with the protection removed, `xfail(strict=True, raises=AssertionError)`.

| ID | Observable behaviour | Command that proves it |
|---|---|---|
| A1 OFFLINE | **The real agent on voice**, through a real session. Offer heard, yes: booked. Offer talked over, yes: not booked, offered again, heard, yes: booked once. Mutant: every reply counts as heard | `uv run pytest -q tests/voice/test_real_agent.py` |
| A2 OFFLINE | **Silence.** Asked once, then handed over with reason `silence` and the neutral line. Nearest cases that must not: the caller answers in between, so it asks again; a call with an outcome hears nothing; while a tool runs; an outcome written just before keeps its own line. The question does not mark an offer as heard. Mutants: no `reset_away_timer`; count never reset; outcome ignored | `uv run pytest -q tests/voice/test_silence.py` |
| A3 OFFLINE | **The record is complete.** Greeting, silence question, silence handover and technical line are each `spoken` exactly once, and a guarded reply is not logged twice. `played` is false for a reply that was cut off. Mutant: the backstop does not log | `uv run pytest -q tests/voice/test_record.py` |
| A4 OFFLINE | **The calls API.** Newest first by id, events in order, lawyer names resolved, an unknown call is empty. After scripted calls that match a client, hold a conflict and book, **no client or party name, phone or birth date is in any response unless the caller said it**. Mutant: `identified` with the client's name added | `uv run pytest -q tests/web/test_calls.py tests/data/test_calls.py` |
| A5 OFFLINE | `call_id` is the room in the token, and a new one each time. The page is served from the build, without it a 503 naming the command. Loopback only | `uv run pytest -q tests/web/test_app.py` |
| A6 OFFLINE | **An unloaded database is refused** by the cli, the worker and the web app: missing (and it stays missing), zero bytes, tables without lawyers. A loaded one is accepted. Mutant: only `exists()` | `uv run pytest -q tests/agent/test_open_firm.py` |
| A7 OFFLINE | **The page's logic.** `view.ts` on recorded events of a booking, a held conflict, a redirect, a danger, an interrupted offer and a call in progress. Interrupted lines are marked on the right line. Dropped lawyers are counted by reason. An unknown kind is shown. Every `Reason` and `Outcome` in `domain/model.py` has a label: a Python test compares them, and fails if one is missing | `npm --prefix frontend test && uv run pytest -q tests/web/test_labels.py` |
| A8 OFFLINE | **It builds**, with types, from a clean install | `npm --prefix frontend ci && npm --prefix frontend run build` |
| A9 HUMAN | **A call works end to end**, the steps below | The user, with the call ids in the Report |
| A10 MEASURED | **Latency**, from the `played` events of A9: median, range and n, turns with and without a tool, against 2.5 s. Agreed in iteration 0. Measured, not a bar: a miss is reported and effort `none` is asked about, never switched | The query and its output in the Report |

**A9 steps.** Terminal 1 `livekit-server --dev`, 2 `uv run python -m receptionist.voice dev`, 3 `uv run python -m receptionist.web`. Before them, once: `uv run python -m receptionist.ingest --reset` and A8. Then open `http://localhost:8000`.

1. **Book, with an interruption during the offer.** Call. A new caller, Quillon Xavierby, is a tenant with a problem with "Marisol Fennimore", nothing urgent. By the rules on the real files that is `clear`, nobody on the tenant side is free now, and the first slot is today 12:30 (L057). When a time is offered, talk over it. It stops, and offers again. Say yes. It books, the line shows *cut off*, and the right column shows the booking and why.
2. **Conflict.** A tenant whose landlord is "Northgate". By the rules, `held`. Handed over, the neutral line gives no reason, and the right column shows *held*.
3. **Redirect.** A tax dispute.
4. **Silence.** Say nothing. After about 15 s it asks, and after about 15 s more it hands over.
5. **Failures.** Stop the voice worker and Call: the page says so within 15 s. Block the microphone and Call: the page says so.
6. Open call 1 again from the list. It reads the same as it did live.

**Standing checks:** format, lint, types, all unit tests, A7 and A8. Baseline on `main` (d62ea93), from iteration 3's report: `1945 passed, 8 deselected, 171 xfailed`. One existing test goes: `test_page_pins_the_client_library`, because the CDN page it reads is deleted. A test that `package.json` holds exact versions replaces it. The spec 3.1 settings test gains a row.

**Evals are not rerun:** the prompt, tools, guard and model do not change. If one has to, that is **BLOCKED**.

### Live cost

A9 is a few spoken calls, estimated from iteration 0's prices at under $0.50, not measured. Stop and ask at **$2**. No other step calls a provider.

### Known and left open

- **The page shows the decisions to whoever opens it.** It is the firm's page (spec 9). Real callers would need another one.
- **Bookings stay between calls.** The same call twice gets the next slot. `ingest --reset` before a demo.
- `useVoiceAssistant` is marked beta in 2.9.26. It is pinned.
- A reply cut off before its first sound adds no message, so it gets no `played` event. It shows neither mark.
- **Not verified:** the agent's state and audio in the browser with this library (F6), echo on laptop speakers with the real agent, and "Northgate" as speech to text hears it. A9 covers all three.

## Report (implementer)

**Status: PARTIAL.** A1-A8 pass. **A9 and A10 were not run on untouched code.** The user made calls, said that it works for the most part and that latency can be an issue, and asked for the commit and merge, 2026-12-01. **No verifier has run**, so the Verdict is empty and every result here is the implementer's own.

A1-A8 and the standing checks ran in a fresh clone of `2c9c0f1` (the last code commit) with its own venv and `node_modules`, no `.env`, and a copy of `data/raw`.

| ID | pass, fail or not run | Command | Last lines of output, verbatim |
|---|---|---|---|
| A1 | pass | `uv run pytest -q tests/voice/test_real_agent.py` | `2 passed, 1 xfailed in 24.06s` |
| A2 | pass | `uv run pytest -q tests/voice/test_silence.py` | `9 passed, 3 xfailed in 55.31s` |
| A3 | pass | `uv run pytest -q tests/voice/test_record.py` | `9 passed, 1 xfailed in 21.16s` |
| A4 | pass, two gaps below | `uv run pytest -q tests/web/test_calls.py tests/data/test_calls.py` | `16 passed, 1 xfailed in 3.24s` |
| A5 | pass | `uv run pytest -q tests/web/test_app.py` | `9 passed in 0.36s` |
| A6 | pass | `uv run pytest -q tests/agent/test_open_firm.py` | `17 passed, 2 xfailed in 0.74s` |
| A7 | pass | `npm --prefix frontend test && uv run pytest -q tests/web/test_labels.py` | `Tests  52 passed (52)` · `13 passed in 0.02s` |
| A8 | pass | `npm --prefix frontend ci && npm --prefix frontend run build` | `added 70 packages, and audited 71 packages in 1s` · `built in 444ms` |
| A9 | **not run** as written | the user | Calls were made, but **during the implementer's mutation run**, which rewrites source files. What was heard may come from altered code |
| A10 | **not run** on untouched code | a query on `events`, below | `all n=16 median=6.15 min=3.94 max=11.89 over 2.5s: 16` |

**Standing checks** (same clone): `139 files already formatted` · `All checks passed!` · `Success: no issues found in 51 source files` · `2018 passed, 8 deselected, 179 xfailed, 2 warnings in 276.73s (0:04:36)`. Baseline: `1945 passed, 8 deselected, 171 xfailed`. These ran on the last commit only, not on each commit.

**The user's calls**, read from the database: `call-18fefeca` booked a suitable lawyer, with one reply cut off. `call-a7bea8a9` was handed over, conflict held. `call-e3be7163` and `call-b092bf28` ended before the caller said anything. Redirect, a silence handover, the failure messages and reopening a call were not covered by them.

**A10, provisional.** `e2e_latency` in `played`, for replies that have one. Tool turns, with an event of a tool between `said` and `spoken`: `n=6 median=7.23 min=3.94 max=11.89`. Others: `n=10 median=5.72 min=4.42 max=8.25`. A refused tool leaves no event, so the others may hold tools too. **All 16 miss 2.5 s.** The machine was loaded by the mutation run, so the numbers are probably high; iteration 0 measured 2.27 s without a tool, with the stub. Only the total is stored, so the slow part is not known. Effort `none` was asked about and declined for now: nothing was switched. It is I21. The query was a throwaway script; the calls are in `data/receptionist.db`, which `ingest --reset` deletes.

**One-line mutations:** 63 written, 62 applied (one did not match its text), 57 caught. **5 survived, and no test was added**, because the user asked for no changes and then for the merge:
1. `data/calls.py`, `where(h.call_id == call_id)` on the handoff: one call could show another's reason. **The first to close.**
2. `data/calls.py`, `if event.kind == "decision"`: other kinds could be searched for lawyers.
3. `voice/silence.py`, half of the check before the question. The log does not say which half; probably `user_state != "away"`.
4. `voice/silence.py`, the timer restart after an error.
5. `voice/record.py`, `shielded`: the write is already in a task of its own, so it may be redundant.

**Extra check, in a real browser** (throwaway scripts, no provider): headless Chrome, a real LiveKit server and room, the real agent with a scripted model and fake speech. It covers F6: agent state and audio were seen. An offer talked over was not booked, was offered again and was booked once. The record read the same after hang-up and when reopened. The silence question came in a real room. All four failures were shown. **Not covered:** a real microphone, real speech, echo.

**Bugs this found, fixed:** a blocked microphone was reported as LiveKit not answering, because ending the call made the connection fail too and the second error replaced the first (test first, `firstOnly`). `answer_call` read the database on the event loop (seen in the worker's log, no test).

**Changed:** `domain/model.py`, `agent/lines.py`, `agent/firm.py`, `cli.py` · `voice/` (`record` and `silence` new) · `data/calls.py` · `web/` · `frontend/` · `README.md`, `.gitignore`, `docs/improvements.md` (I21) · tests. No prompt, tool, guard, model, threshold or rule changed.

**Deviations from plan or spec:**
- **An existing test was edited besides the one that goes:** the passthrough mutant in `test_technical_line.py` takes the backstop's new third argument. Its assertion is unchanged.
- `@livekit/components-styles` (F7) is not installed: it was not needed. `react-dom` and the React types are, and were not in F7. `plugin-react` is 6.3.0.
- Files not in the plan: `frontend/src/main.tsx`, `frontend/src/recorded.json` (recorded from the invented firm), `tests/voice/test_worker.py`, `tests/voice/conftest.py`.
- `src/receptionist/web/app.py` and `voice/worker.py` gained `main()`, so A6 can run them.

**Decisions made where the plan was silent:**
- `played` is `{in_full, latency}`. Recorder writes land in the order asked for.
- If handling a silence fails, the type is logged and the timer restarts.
- An agent that is lost in mid-call for 15 s counts as nobody answering.
- The page keeps the first failure only, and none after the call is over.

**Not verified:** A9 and A10 on untouched code · echo on laptop speakers and "Northgate" as speech to text hears it · browsers other than Chrome · a handoff shown for the right call (gap 1) · each commit on its own.

**Found but not fixed:** I21 and the five gaps. The build warns of one 832 kB file, which does not matter on loopback.

**Evals:** not rerun, as planned.

**Next agent needs to know:** live cost was never measured: the implementer called no provider, and the user's calls are not counted. Rerun A9 and A10 with nothing else running. Do not mutate source while anyone is calling.

## Verdict (verifier)
