# Iteration 0: Voice skeleton

## Plan (planner)

**Goal:** prove browser, local LiveKit, VAD and streaming STT, `create_agent`, TTS end to end with a stub agent, so later iterations only swap the agent in.
**Spec sections:** 2, 3, 6, 6.1 (place in the pipeline only), 8 row 0.
**Out of scope:** real data, rules, the seven tools, the real prompt, evals, Langfuse, call page, guard content checks, silence re-prompt (S2).
**Approved 2026-11-30, already in the spec:** S1 echo warm-up off. S2 silence moves to iteration 4. S3 silence backstop and limits. S4 mark replies *heard*, not *interrupted*. S5 `livekit-client@2.25.0` from a CDN. Also approved: loopback servers in unit tests, and 2 h 15.
**Work in** the main checkout (needs `.env`), never printing its values.

**Check first** (live, build step 1, before any page or worker):
- A7 tools with effort | 10 min | no approved LLM fallback: BLOCKED
- A8 streaming STT | 10 min | fallback `assemblyai/universal-3-6-pro`, A8 stays failed
- A9 ElevenLabs | 10 min | the plugin always sends `stream_format` and `speed`, and OpenRouter does not document the first. On a 400, fallback `gpt-4o-mini-tts`, A9 stays failed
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

| Step | Files and signatures | Min |
|---|---|---|
| 1 | `settings.py` `Settings` (`extra="ignore"`, `hide_input_in_errors`, `SecretStr`) · `agent/model.py` `build_model(settings, effort)` · `voice/providers.py` `build_stt(settings)`, `build_tts(settings)` · A7-A9 tests · `.env.example`: `LANGFUSE_BASE_URL` | 20 |
| 2 | `agent/lines.py` `TECHNICAL_LINE`, `GREETING` · `agent/context.py` `CallContext` (`spoken`, `heard`) · `agent/guard.py` `SpeechGuard`: `after_model` approves a message id, `after_agent` speaks it, or else the technical line stored under the same id · `agent/repair.py` `RepairHistory` · `agent/writes.py` `async shielded(write)` · `agent/stub.py` `SECRET`, `lookup` (3 s), `save_note`, `StubStore` (`UNIQUE(call_id, kind)`), `build_stub_agent(model, store, checkpointer)` | 30 |
| 3 | `voice/session.py` `build_session(...)` (a test asserts every 3.1 row), `ReceptionistAgent.llm_node` (backstop), `on_item` (heard mark, one JSON latency line per turn) · `tests/voice/fakes.py` | 30 |
| 4 | A10 harness: `say` speech into a roomless session with real VAD, turn detector and providers | 20 |
| 5 | `voice/worker.py`, `voice/__main__.py` (pass URL and keys explicitly) · `web/app.py` `GET /token` (new room per call, explicit dispatch), bound to 127.0.0.1 · `web/static/index.html` (reads `lk.agent.state`) | 20 |
| 6 | A1 with the user, report | 15 |

Middleware order: guard, repair, `ModelCallLimitMiddleware(run_limit=6)`, `ModelRetryMiddleware(max_retries=1)`. Limits (S3): 8 s per model request, 20 s per run. Write tools are `async`.

**Acceptance.** *Mutant* means the same test with the protection removed, marked `xfail(strict=True, raises=AssertionError)`, so the suite fails if the protection stops mattering.

| ID | Observable behaviour | Command that proves it |
|---|---|---|
| A1 HUMAN | You speak and it answers | Steps below |
| A2 OFFLINE | Tool output is never spoken. Mutant: `stream_mode="messages"` | `uv run pytest -q tests/agent/test_guard.py` |
| A3 OFFLINE | Interrupted mid-tool, the next request is valid. Mutants: no repair; repair appends | `uv run pytest -q tests/agent/test_repair.py` |
| A4 OFFLINE | Interrupted mid-write, one row; a retry adds none. Mutants: no shield; no unique key. The fake write awaits *before* inserting, because a thread write survives unshielded | `uv run pytest -q tests/agent/test_writes.py` |
| A5 OFFLINE | When the next run starts, `heard` is true only after full playout. Cases: full, mid-reply, before first audio, cough then resumed. Fallback: not proven heard counts as interrupted | `uv run pytest -q tests/voice/test_heard.py` |
| A6 OFFLINE | Provider 5xx, 401, hang, tool crash and call limit each speak exactly the technical line within the deadline (fake server on loopback only). Mutants: no `on_failure`; no approval check; no backstop | `uv run pytest -q tests/agent/test_technical_line.py` |
| A7 LIVE | One request, effort `low`, `require_parameters`, returns a tool call. Then `none` | `uv run pytest -q -s -m live tests/agent/test_model_live.py` |
| A8 LIVE | A partial arrives before the final text | `uv run pytest -q -s -m live tests/voice/test_stt_live.py` |
| A9 LIVE | `sarah` returns audible audio; content type printed | `uv run pytest -q -s -m live tests/voice/test_tts_live.py` |
| A10 LIVE | At least 10 tool-free turns per effort. Prints medians per stage against 2.5 s; tool turns separately | `uv run pytest -q -s -m live tests/voice/test_latency_live.py` |
| A11 OFFLINE | A final transcript arrives while the caller still talks; the tool has not started. Mutant: preemptive on | `uv run pytest -q tests/voice/test_preemptive.py` |

A10 passes when measured; a miss follows spec 3.3, one rerun per step. It excludes WebRTC and browser playout. Endpointing alone costs 0.7 s.

**A1 steps:** (1) Run `livekit-server --dev`, `uv run python -m receptionist.voice dev` and `uv run python -m receptionist.web`. (2) Open `http://localhost:8000`, Connect, allow the microphone: a greeting, then *Listening*. (3) "Can you hear me?": *Thinking*, *Speaking*, one spoken sentence. (4) "Look up my file": about 3 s of *Thinking*, then a reply without the secret. (5) Repeat, and talk during *Thinking*: a normal answer, not the technical line. (6) Talk over a reply: it stops within about a second.

**Live budget:** about 42 LLM calls, 51 speech requests, 9 STT minutes. Roughly $0.30 (STT price unverified). Stop at $1.

## Report (implementer)

**Status:** DONE, PARTIAL or BLOCKED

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
