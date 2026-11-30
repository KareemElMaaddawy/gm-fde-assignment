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

If the code and the spec disagree, stop and raise it. Change the spec first, then the code.

## Stack

Python 3.13, managed only with `uv`. LangChain `create_agent` on the LangGraph runtime. LiveKit Agents for voice, on a local LiveKit server. OpenRouter for every model. SQLite locally, Supabase Postgres for the demo. Langfuse for traces and evals. Versions are pinned in `uv.lock`; the choices are in spec section 2.

## Commands

A command exists once the iteration in brackets has landed.

```bash
uv sync                                        # install exactly what is locked [0]
uv run ruff format . && uv run ruff check .    # format and lint [0]
uv run mypy src                                # types, strict [0]
uv run pytest -q                               # unit tests, no network [0]
uv run pytest -q -m live                       # tests that call real providers, costs money [0]
uv run python -m receptionist.ingest           # load data/raw into the database [1]
uv run python -m receptionist.cli              # talk to the agent in text [2]
uv run python -m evals.run                     # run the test calls, results to Langfuse [3]
uv run python -m receptionist.web              # browser client and call page [0, 4]
livekit-server --dev                           # local LiveKit server, never exposed [0]
uv run python -m receptionist.voice dev        # voice worker [0]
```

## Layout

```
src/receptionist/
  domain/       pure rules: identity, conflict, matching, decide. No I/O, no LLM imports
  data/         schema, repositories, ingest
  agent/        create_agent assembly, tools, speech guard, prompt
  voice/        LiveKit worker and adapter wiring
  web/          token endpoint, browser client, operator page
evals/          datasets, evaluators, runner
tests/          mirrors src/
data/raw/       source JSON, never committed
docs/
```

Imports point inward: `voice` and `web` may import `agent`, `agent` may import `data` and `domain`, and `domain` imports nothing from this project.

## Code style

- Type everything. Pydantic models at boundaries, frozen dataclasses in `domain`.
- Enums over strings for anything a rule branches on.
- Async for I/O. No blocking calls in the voice process.
- Inject the clock and repositories. Never call `datetime.now()` or open a connection inside `domain`.
- Small functions with plain names. Comments say why, not what.
- Tools return facts, never sentences to speak.

```python
@dataclass(frozen=True, slots=True)
class ConflictResult:
    gate: Gate                     # CLEAR | HELD
    kind: ConflictKind | None      # trace only, never returned to the model


def check_conflict(caller: Party, others: Sequence[Party], book: ConflictBook) -> ConflictResult:
    """Both directions. Anything short of certain is HELD."""
    for party, side in [(caller, Side.ADVERSE), *((o, Side.CLIENT) for o in others)]:
        match book.closest(party.keys, side):
            case Match(exact=True):
                return ConflictResult(Gate.HELD, ConflictKind.for_side(side))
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
- One pull request per iteration. It lists the spec sections covered, the eval results before and after, and anything left out.

## Boundaries

**Always**
- Run format, lint, types and unit tests before saying something is done, and report failures as they are.
- Keep business rules in `domain` code. The model extracts and talks; code decides.
- Keep client data out of prompts, tool results, logs, traces and speech-to-text hints.
- After finishing a task, compare the result with its spec section and list what is missing.

**Ask first**
- Adding a dependency, changing the database schema, or changing a tool's contract.
- Changing a model, provider, prompt-level rule or guard threshold.
- Anything that costs money beyond a normal eval run, or writes to the Supabase project.
- Adding anything that is not in the v1 spec.

**Never**
- Commit secrets or anything in `data/raw/`. Keys live in `.env`, with names only in `.env.example`.
- Let the model clear a conflict, confirm that someone is a client, or write to the database except through a tool.
- Speak text that has not passed the speech guard.
- Use real client data.
