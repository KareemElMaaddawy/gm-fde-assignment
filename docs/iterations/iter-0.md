# Iteration 0: Voice skeleton

## Plan (planner)

**Goal:** prove browser, local LiveKit, VAD and streaming STT, `create_agent`, TTS end to end with a stub agent, so later iterations only swap the agent in.
**Spec sections:** 2, 3, 6, 6.1 (place in the pipeline only), 8 row 0.
**Out of scope:** real data, rules, the seven tools, the real prompt, evals, Langfuse, call page, guard content checks, silence re-prompt (S2).
**Approved 2026-11-30, already in the spec:** S1 echo warm-up off. S2 silence moves to iteration 4. S3 silence backstop and limits. S4 mark replies *heard*, not *interrupted*. S5 `livekit-client@2.25.0` from a CDN. Also approved: loopback servers in unit tests.
**Work in** the main checkout (needs `.env`), never printing its values.

**Check first** (live, build step 1, before any page or worker):
- A7 tools with effort | no approved LLM fallback: BLOCKED
- A8 streaming STT | fallback `assemblyai/universal-3-6-pro`, A8 stays failed
- A9 ElevenLabs | the plugin always sends `stream_format` and `speed`, and OpenRouter does not document the first. On a 400, fallback `gpt-4o-mini-tts`, A9 stays failed
- Any 401 or 402, or a fallback that also fails: BLOCKED

**Source facts the code relies on** (site-packages; offline probes agree):
1. `max_retries=0` still retries 5xx for an hour: `langchain_openrouter/chat_models.py:456`, `openrouter/chat.py:1846`. Only `model_kwargs={"retries": None}` stops it. No default timeout (`:222`, milliseconds).
2. Errors `retry_on` rejects skip `on_failure`: `model_retry.py:250`, `:304`. Pass `retry_on=(Exception,)`.
3. A tool that raises ends the run with nothing spoken: `tool_node.py:405`, `livekit/agents/llm/llm.py:384`.
4. `add_messages` appends, so a repair must rewrite the list with `REMOVE_ALL_MESSAGES`: `langgraph/graph/message.py:207`.
5. The old reply is awaited before the next run (`voice/agent_activity.py:3080`, `:3205`), but a reply cut off before its first audio adds no message (`:4264`).
6. Echo warm-up feeds STT silence for 3 s: `agent_session.py:119`, `agent_activity.py:1758`.
7. `BaseSettings` rejects unknown `.env` keys and prints their values: `pydantic_settings/main.py:698`.
8. STT outside a job needs `utils.http_context.open()`. Hooks receive `runtime` by name. `conversation_item_added` also carries handoffs, and swallows handler errors.

**Build**, riskiest first:

| Step | Files and signatures |
|---|---|
| 1 | `settings.py` `Settings` (`extra="ignore"`, `hide_input_in_errors`, `SecretStr`) · `agent/model.py` `build_model(settings, effort)` · `voice/providers.py` `build_stt(settings)`, `build_tts(settings)` · A7-A9 tests · `.env.example`: `LANGFUSE_BASE_URL` |
| 2 | `agent/lines.py` `TECHNICAL_LINE`, `GREETING` · `agent/context.py` `CallContext` (`spoken`, `heard`) · `agent/guard.py` `SpeechGuard`: `after_model` approves a message id, `after_agent` speaks it, or else the technical line stored under the same id · `agent/repair.py` `RepairHistory` · `agent/writes.py` `async shielded(write)` · `agent/stub.py` `SECRET`, `lookup` (3 s), `save_note`, `StubStore` (`UNIQUE(call_id, kind)`), `build_stub_agent(model, store, checkpointer)` |
| 3 | `voice/session.py` `build_session(...)` (a test asserts every 3.1 row), `ReceptionistAgent.llm_node` (backstop), `on_item` (heard mark, one JSON latency line per turn) · `tests/voice/fakes.py` |
| 4 | A10 harness: `say` speech into a roomless session with real VAD, turn detector and providers |
| 5 | `voice/worker.py`, `voice/__main__.py` (pass URL and keys explicitly) · `web/app.py` `GET /token` (new room per call, explicit dispatch), bound to 127.0.0.1 · `web/static/index.html` (reads `lk.agent.state`) |
| 6 | A1 with the user, report |

Middleware order: guard, repair, `ModelCallLimitMiddleware(run_limit=6)`, `ModelRetryMiddleware(max_retries=1)`. Limits (S3): 8 s per model request, 20 s per run. Write tools are `async`.

**Acceptance.** *Mutant* means the same test with the protection removed, marked `xfail(strict=True, raises=AssertionError)`, so the suite fails if the protection stops mattering.

| ID | Observable behaviour | Command that proves it |
|---|---|---|
| A1 HUMAN | You speak and it answers | Steps below |
| A2 OFFLINE | Tool output is never spoken. Mutant: `stream_mode="messages"` | `uv run pytest -q tests/agent/test_guard.py` |
| A3 OFFLINE | Interrupted mid-tool, the next request is valid. Mutants: no repair; repair appends | `uv run pytest -q tests/agent/test_repair.py` |
| A4 OFFLINE | Interrupted mid-write, one row; a retry adds none. Mutants: no shield; no unique key. The fake write awaits *before* inserting, because a thread write survives unshielded | `uv run pytest -q tests/agent/test_writes.py` |
| A5 OFFLINE | When the next run starts, `heard` is true only after full playout. Cases: full, mid-reply, before first audio, cough then resumed. Fallback: not proven heard counts as interrupted | `uv run pytest -q tests/voice/test_heard.py` |
| A6 OFFLINE | Provider 5xx, 401, hang, tool crash and call limit each speak exactly the technical line within the 20 s run limit (fake server on loopback only). Mutants: no `on_failure`; no approval check; no backstop | `uv run pytest -q tests/agent/test_technical_line.py` |
| A7 LIVE | One request, effort `low`, `require_parameters`, returns a tool call. Then `none` | `uv run pytest -q -s -m live tests/agent/test_model_live.py` |
| A8 LIVE | A partial arrives before the final text | `uv run pytest -q -s -m live tests/voice/test_stt_live.py` |
| A9 LIVE | `sarah` returns audible audio; content type printed | `uv run pytest -q -s -m live tests/voice/test_tts_live.py` |
| A10 LIVE | At least 10 tool-free turns per effort. Prints medians per stage against 2.5 s; tool turns separately | `uv run pytest -q -s -m live tests/voice/test_latency_live.py` |
| A11 OFFLINE | A final transcript arrives while the caller still talks; the tool has not started. Mutant: preemptive on | `uv run pytest -q tests/voice/test_preemptive.py` |

A10 passes when measured; a miss follows spec 3.3, one rerun per step. It excludes WebRTC and browser playout. Endpointing alone costs 0.7 s.

**A1 steps:** (1) Run `livekit-server --dev`, `uv run python -m receptionist.voice dev` and `uv run python -m receptionist.web`. (2) Open `http://localhost:8000`, Connect, allow the microphone: a greeting, then *Listening*. (3) "Can you hear me?": *Thinking*, *Speaking*, one spoken sentence. (4) "Look up my file": about 3 s of *Thinking*, then a reply without the secret. (5) Repeat, and talk during *Thinking*: a normal answer, not the technical line. (6) Talk over a reply: it stops within about a second.

**Live cost:** about 42 LLM calls, 51 speech requests, 9 STT minutes. Roughly $0.30 (STT price unverified). Stop at $1.

## Report (implementer)

**Status:** DONE. A1-A11 pass. Not yet verified or accepted.

| ID | pass, fail or not run | Command | Last lines of output, verbatim |
|---|---|---|---|
| A1 | pass (human) | Steps in the plan, run by the user | User, 2026-11-30: "I've tested A1 and all steps work as expected". No log was kept |
| A2 | pass | `uv run pytest -q tests/agent/test_guard.py` | `4 passed, 1 xfailed in 0.86s` |
| A3 | pass | `uv run pytest -q tests/agent/test_repair.py` | `3 passed, 2 xfailed in 0.81s` |
| A4 | pass | `uv run pytest -q tests/agent/test_writes.py` | `2 passed, 2 xfailed in 2.98s` |
| A5 | pass | `uv run pytest -q tests/voice/test_heard.py` | `4 passed in 22.97s`, rerun after the flake fix below |
| A6 | pass | `uv run pytest -q tests/agent/test_technical_line.py` | `7 passed, 3 xfailed in 19.89s` |
| A7 | pass | `uv run pytest -q -s -m live tests/agent/test_model_live.py` | `2 passed in 2.04s` (`low` and `none`) |
| A8 | pass | `uv run pytest -q -s -m live tests/voice/test_stt_live.py` | `INTERIM_TRANSCRIPT ' Hello, I would like to speak with somebody'` ... `1 passed in 6.88s` |
| A9 | pass | `uv run pytest -q -s -m live tests/voice/test_tts_live.py` | `content_type=['audio/mpeg'] first_audio=0.36s audio=2.09s rms=5890` `1 passed in 1.19s` |
| A10 | pass, second run | `uv run pytest -q -s -m live tests/voice/test_latency_live.py` | `2 passed in 243.41s (0:04:03)`, numbers below |
| A11 | pass | `uv run pytest -q tests/voice/test_preemptive.py` | `1 passed, 1 xfailed in 8.10s` |

No approved fallback was needed. Every xfail is a strict mutant.

**A10, median seconds against 2.5 s**, 11 tool-free turns per effort. The tool row is 2 turns, so indicative only.

| | `low` | `none` |
|---|---|---|
| **End of speech to first audio, no tool** | **2.27** (2.03-2.52) | **2.06** (1.89-2.98) |
| of which: end of turn / model / speech | 0.88 / 1.04 / 0.31 | 0.88 / 0.76 / 0.34 |
| With the 3 s tool | 6.42 | 5.63 |

A tool turn needs two model calls. Subtracting the 3 s tool leaves about 3.4 s at `low` and 2.6 s at `none` (arithmetic, not a measurement), so **real tool turns may miss 2.5 s**.

**The first A10 run was discarded.** It passed and printed 5.83 s and 6.29 s, but it sorted turns by what was said. The model had called `lookup` on most "tool-free" turns. The harness now sorts by the tools that ran, and requires both kinds. Two inputs also changed before the rerun: the stub prompt now limits `lookup` to explicit requests, and "Hello, can you hear me?" became "Can you hear me?", because its pause split it into two turns. So the fall from 5.83 s is mostly the tool no longer being called, not a speed-up.

**A5 failed once in a full run**, then in 5 of 25 repeats. Always the extra "no audio played" assertion, never `heard`. It was read late and raced with the second reply's own audio. Read as the second run starts, 0 of 40 fail, and a `heard`-on-speak mutation still fails two tests.

**Scripted caller, real LiveKit, worker, page server and providers** (a throwaway script, not in the repo): greeting, reply, slow lookup without the secret, and a normal answer after talking over the tool. A talked-over reply stopped in 0.88, 0.91 and 0.89 s. Browser and microphone are covered by A1.

**Standing checks** (output, not claims):
- format: `39 files left unchanged` · lint: `All checks passed!` · types: `Success: no issues found in 18 source files`
- unit tests, rerun on the committed code: `36 passed, 6 deselected, 9 xfailed in 54.69s`. Three earlier runs after the A5 fix gave the same counts

**Changed:** `settings.py` · `agent/` model, lines, context, guard, repair, writes, stub · `voice/` providers, session, worker, `__main__` · `web/` app, `__main__`, page · `tests/` mirrors them · `.env.example` (`LANGFUSE_BASE_URL`)
**Deviations from plan or spec:**
- `CallContext` also holds `call_id`, which `save_note` needs.
- `build_stub_agent` takes optional `middleware` and `tools`, for the mutants only.
- `on_item` is a method of `TurnRecorder`, because it keeps the caller's timings until the reply arrives.
- `build_stt` passes its VAD explicitly (the plugin default, made visible).
**Decisions made where the plan was silent:**
- `ModelRetryMiddleware` waits 0.25 s without jitter, so two 8 s requests fit in 20 s. `on_failure` returns the technical line itself.
- LiveKit's own LLM retry is 0: a retry there would run the whole graph again.
- The backstop logs an exception's type only, since a tool error can quote records.
- `record=False`, the worker's HTTP server is on loopback, and the CDN script carries an integrity hash (the unminified file: jsDelivr warns against hashing the generated `.min.js`).
- Tests beyond the plan: a dripping response, which a read timeout never catches, A3 repeated through a real `AgentSession`, and small tests for settings, the token and the page.
**Not verified:**
- Echo in a livelier room, with warm-up off. A1 used the laptop's microphone in a room with little echo. Check in the demo room; spec 3.1 says to restore the default if the agent interrupts itself.
- Whether effort `low` makes the model reason: A7 reported `reasoning: 0` tokens for both efforts. The request is accepted.
- Speech failing: if TTS is down, the technical line cannot be spoken either.
- The OpenAI share of the cost (transcription). OpenRouter usage was about $0.17 of the $1 cap.
**Found but not fixed:**
- The OpenRouter client's 8 s limit is a read timeout. A server that drips bytes is cut by the 20 s run limit instead.
- `livekit-server --dev` binds signalling to loopback but its media port, 7881, to all interfaces. Adding `--bind` was not tested.
- `python -m receptionist.voice dev` works but LiveKit deprecates that CLI in favour of `lk`, which is not installed.
- A turn that LiveKit splits in two can lose the caller's timings from its JSON line.
**Evals:** not applicable before iteration 3
**Next agent needs to know:** **agreed with the user, 2026-11-30: measure latency again in iteration 4, on tool turns with the real tools,** before deciding on effort `none` (spec 3.3). `tests/agent/fakes.py` (scripted model, `history_errors`) and `tests/voice/fakes.py` (a full session driven by the test) are meant for reuse. The unit suite takes about a minute, 16 s of it the real-limit hang test.

## Verdict (verifier)

**ACCEPT.** The committed code does what the plan says. Three criteria are weaker than they look, listed below. Verified at `0edc363`: offline in a fresh clone with its own venv and no `.env`, live in the main checkout. Verification was cut short at the user's request; what was skipped is listed.

| ID | Reran? | Result | Matches the report? |
|---|---|---|---|
| A1 | In part: a scripted caller, not a human, browser or microphone | Greeting, answer, slow lookup without the secret, a normal answer after talking over the tool, and an interrupted reply, on real LiveKit and providers | Yes, for those. The human run rests on the user's word |
| A2 | Yes | `4 passed, 1 xfailed` | Yes |
| A3 | Yes | `3 passed, 2 xfailed` | Yes |
| A4 | Yes | `2 passed, 2 xfailed` | Yes |
| A5 | Yes, then 15 repeats | `4 passed` each time, no flake | Yes |
| A6 | Yes | `7 passed, 3 xfailed` | Yes |
| A7 | Yes | `2 passed` | Yes, but see below |
| A8 | Yes | Four partials before end of speech, `1 passed` | Yes |
| A9 | Yes | `audio/mpeg`, first audio 0.39 s, rms 6700, `1 passed` | Yes |
| A10 | Yes | `2 passed`. No tool: **2.25 s** `low`, **1.94 s** `none` (11 turns each). With the 3 s tool: 6.08 s and 5.63 s (2 turns each) | Yes, within noise (report: 2.27, 2.06, 6.42, 5.63) |
| A11 | Yes | `1 passed, 1 xfailed` | Yes |

**Standing checks:** format, lint and types clean; unit tests `36 passed, 6 deselected, 9 xfailed in 57.53s`.

**Beyond the criteria**, each run against the committed code and correct: `heard` stays false when speech fails before, during or without audio; five tool crashes in a row speak the technical line five times and the session stays open; an exception's text does not reach the logs (with a positive control); history holds no duplicates after a cut-off reply or the call limit; the run limit in mid-tool leaves valid history, and in mid-write leaves one row; the request body carries both parameters. The CDN integrity hash matches the file, and the plan was not edited after approval.

**Spec mismatches found in the diff:** one, already disclosed in the report. Spec 6.1 says 8 s per model request, but the client's limit is a read timeout, so a dripping response is cut by the 20 s run limit instead. The caller still hears the technical line.

**Criteria that would pass even if the rule were broken.** 26 one-line mutations, 19 caught. The 7 that survived:
- **A5: `speak` no longer resets `heard`.** The tests never make a second offer. With this mutation, a second offer cut off before its first audio counts as heard, which spec 3.2 rule 3 forbids. The committed code is right, and nothing protects it.
- **A7: `reasoning` dropped, and `require_parameters` dropped** (two mutations). Offline tests pass with either one gone. Live A7 passes with both gone, because it asserts only the tool call. So A7's pass alone does not prove the criterion; the request body above does show both are sent.
- **Guard no longer rewrites the stored message** (spec 6.1). The history then holds the built-in "Model call limits exceeded" text as well as the spoken line.
- **Call limit 6 raised to 15, and request timeout 8 s raised to 9 s** (two mutations). The exact values are not pinned. Raising the call limit to 1000 is caught.
- **Guard approves text beside a tool call.** No effect found by reading: a later message is the one spoken.

**Not verified:** how fast a talked-over reply stops. The smoke test's 2.59 s is not usable, because its clock started before the caller's speech was generated, and the corrected measurement was not run. The report's 0.88-0.91 s is unchecked. Also echo in the demo room, and the page in a browser.

**Also noted:** `livekit-server --dev --bind 127.0.0.1` still listens on all interfaces on 7881. This answers the report's open question: `--bind` is not a fix.

**Must fix before merge:** nothing.

**Fix before `book` exists (iteration 2):** a failing-when-broken test for the second-offer case in A5. Cheap to add at the same time: assert `reasoning` and `provider` in the request body against the loopback server, and assert the stored history after the call limit.
