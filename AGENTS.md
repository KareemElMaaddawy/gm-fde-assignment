# AGENTS.md

Permanent rules for anyone, human or agent, working in this repository. Feature-specific requirements live in `docs/`.

## What this is

A proof of concept of an AI voice receptionist for Lakeshore Davies LLP. Callers talk to it in the browser. It identifies them, checks conflicts, and connects, books, redirects or hands over.

## Read before you work

| Document | Read it when |
|---|---|
| [docs/spec.md](docs/spec.md) | Before any implementation. It is short: v1 is a simple demo, so build only what is in it |
| [docs/discovery.md](docs/discovery.md) | You need the *why*: risk tiers, decisions D1-D8, golden calls |
| [docs/backlog.md](docs/backlog.md) | Only when picking up something cut from v1. Never build from it unasked |
| [docs/WISHLIST.md](docs/WISHLIST.md) | The user asks for something from it, or to add to it. Ideas for if time permits. Never build from it unasked |
| [docs/improvements.md](docs/improvements.md) | You find a known limit or an idea worth keeping: add it here. Never build from it unasked |

If the code and the spec disagree, stop and raise it. Change the spec first, then the code.

## Stack

Python 3.13, managed only with `uv`. LangChain `create_agent` on the LangGraph runtime. LiveKit Agents for voice, on a local LiveKit server. OpenRouter for the LLM and speech synthesis, OpenAI for streaming transcription, no other model keys. SQLite. Langfuse for traces and evals. FastAPI for the page's API. Versions are pinned in `uv.lock`; the choices are in spec section 2. Use `create_agent` directly: do not add `deepagents`, even if a skill recommends it.

Frontend, in `frontend/`: React 19 and TypeScript, built with Vite, tested with Vitest. `livekit-client` and `@livekit/components-react` for the call. Plain CSS. Node 22.12 or newer, managed only with `npm`, exact versions in `package.json` and `package-lock.json`. No router, state library, CSS framework or component kit.

## Commands

A command exists once the iteration in brackets has landed.

```bash
uv sync                                        # install exactly what is locked [0]
uv run ruff format . && uv run ruff check .    # format and lint [0]
uv run mypy src                                # types, strict in domain and data [0]
uv run pytest -q                               # unit tests, no network [0]
uv run pytest -q -m live                       # tests that call real providers, costs money [0]
uv run python -m receptionist.ingest           # load data/raw into the database [1]
uv run python -m receptionist.cli              # talk to the agent in text [2]
uv run python -m evals.run                     # run the test calls, results to Langfuse [3]
uv run python -m evals.run --held-out          # once, before the demo, never while building [5]
uv run python -m evals.scale                   # 2,000 lawyers, 10x clients, no model cost [5]
uv run python -m receptionist.web              # serves the built page and its API on 127.0.0.1:8000 [0, 4]
npm --prefix frontend ci                       # install exactly what is locked [4]
npm --prefix frontend run build                # types, then build into frontend/dist [4]
npm --prefix frontend test                     # unit tests of the page [4]
npm --prefix frontend run dev                  # page with live reload, API from receptionist.web [4]
livekit-server --dev                           # local LiveKit server, never exposed [0]
uv run python -m receptionist.voice dev        # voice worker [0]
```

## Layout

```
src/receptionist/
  domain/       pure rules: identity, conflict, matching, decide. No I/O, no LLM imports
  data/         schema, repositories, load
  agent/        create_agent assembly, tools, speech guard, prompt
  voice/        LiveKit worker and adapter wiring
  web/          token endpoint, calls API, serves the built page
  settings.py   keys, model names, thresholds, frozen clock
  ingest.py     entry point for the load in data/
  cli.py        text channel
frontend/       the page: React, TypeScript, Vite. Talks only to web/ and LiveKit
evals/          caller cards, evaluators, runner, scale check
tests/          mirrors src/
data/raw/       source JSON, never committed
docs/
  iterations/   one plan and report per iteration
```

Imports point inward: `voice` and `web` may import `agent`, `agent` may import `data` and `domain`, and `domain` imports nothing from this project.

## Code style

- Type everything. Pydantic models at boundaries, frozen dataclasses in `domain`.
- Enums over strings for anything a rule branches on. `Side` means which side a lawyer acts for (employee or employer); `PartyRole` means client, adverse or other. Never mix them.
- Tools may be plain `def`: LangGraph runs them in a thread, so SQLite needs no async layer. No blocking calls on the event loop itself.
- Every write is shielded from cancellation and, except the append-only `events` log, idempotent per call (spec 3.2).
- Inject the clock and repositories. Never call `datetime.now()` or open a connection inside `domain`.
- Small functions with plain names. Comments say why, not what.
- Tools return facts, never sentences to speak.
- Frontend: TypeScript `strict`, no `any`. Function components. Logic that can be wrong goes in plain functions in `view.ts`, tested. The page only displays: no business rule is decided there.
- The sample below shows style only. Spec 5 has the full conflict rule, including verified clients and public bodies.

```python
@dataclass(frozen=True, slots=True)
class ConflictResult:
    gate: Gate                     # CLEAR | HELD
    kind: ConflictKind | None      # trace only, never returned to the model


def check_conflict(caller: Party, others: Sequence[Party], book: ConflictBook) -> ConflictResult:
    """Both directions. Anything short of certain is HELD."""
    for party, role in [(caller, PartyRole.ADVERSE), *((o, PartyRole.CLIENT) for o in others)]:
        match book.closest(party.keys, role):
            case Match(exact=True):
                return ConflictResult(Gate.HELD, ConflictKind.for_role(role))
            case Match(near=True):
                return ConflictResult(Gate.HELD, ConflictKind.NEAR)
    return ConflictResult(Gate.CLEAR, None)
```

## Testing

- `pytest`. Unit tests never touch the network; use fake chat models and in-memory persistence.
- Every rule in `domain` has both a case that fires and the nearest case that must not.
- A bug fix starts with a failing test.
- After changing the prompt, a tool, the guard or the model, run the test calls. A tier-0 failure blocks the change.
- Never weaken, skip or delete a failing test to make a run pass.

## Verify, don't remember

LangChain, LangGraph, LiveKit and Langfuse change quickly. Before using an API, check its current docs (the LiveKit docs MCP server, docs.langchain.com, langfuse.com/docs) **and** the installed version. The installed source wins when they disagree. Say so when something could not be verified.

## Git workflow

- Never commit to `main`. One branch per iteration or fix: `iter-<n>/<short-name>`, `fix/<short-name>`.
- Conventional Commits: `feat(domain): hold near name matches`. The body says why.
- Small commits that each pass format, lint, types and unit tests.
- No remote yet: an iteration branch is merged into `main` locally, with `--no-ff`, only after the verifier accepts it and the user agrees.
- Work in the main checkout, one agent at a time. A git worktree would not contain `data/raw` or `.env`, which are gitignored.

## Iteration workflow

Three roles, each a separate agent with fresh context. One file per iteration, `docs/iterations/iter-<n>.md`, started from [TEMPLATE.md](docs/iterations/TEMPLATE.md). Each role writes only its own section.

| Role | Does | Never |
|---|---|---|
| **Planner** | Reads the spec and the previous report. Writes the Plan: scope, files and signatures, acceptance criteria, unknowns | Writes code, or adds scope the spec does not have |
| **Implementer** | Builds only the Plan, test first for rules. Writes the Report | Redesigns, weakens a criterion, or marks its own work accepted |
| **Verifier** | Reruns every acceptance command on a clean state, reads the diff against the spec. Writes the Verdict | Fixes what it finds |

**Acceptance criteria** have an ID, an observable behaviour, and one command that proves it. A criterion nobody can run is not a criterion. Include at least one that must *fail* when the rule is broken.

**Stop and report `BLOCKED`**, without redesigning, when:
- the plan and the spec disagree, or the spec is silent on something that changes behaviour
- the same problem has cost 15 minutes
- a tier-0 failure cannot be fixed inside the plan

**Evidence, not claims.** Paste the last lines of real output. "Should work" and "tests pass" without output count as not run. A skipped or failing check is reported as it is.

## Boundaries

**Always**
- Run format, lint, types and unit tests, and the frontend's build and tests if it changed, before saying something is done, and report failures as they are.
- Keep business rules in `domain` code. The model extracts and talks; code decides.
- Keep **database records** (clients, parties, matters) out of prompts, tool results, logs, traces and speech-to-text hints. What the caller says may appear in traces in v1, because the data is fictional.
- End every task with the report in "Iteration workflow".

**Ask first**
- Adding a dependency that is not in `pyproject.toml`, changing the database schema in spec 4, or changing a tool's contract.
- Changing a model, provider, prompt-level rule or threshold, except the fallbacks approved in spec 2 and the steps in spec 3.3.
- Anything that costs money beyond a normal eval run, or running the held-out calls.
- Adding anything that is not in the v1 spec.

**Never**
- Commit secrets or anything in `data/raw/`. Keys live in `.env`, with names only in `.env.example`.
- Let the model clear a conflict, confirm that someone is a client, or write to the database except through a tool.
- Speak text that has not passed the speech guard. Scripted lines are constants in code and are exempt.
- Use real client data.
