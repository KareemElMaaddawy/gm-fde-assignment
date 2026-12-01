# AI receptionist for Lakeshore Davies LLP

A proof of concept of an AI voice receptionist for a law firm. A caller talks to it in the browser. It works out who they are, checks for conflicts of interest, and then connects them, books a meeting, redirects them elsewhere or hands over to a person.

The model talks and extracts. Plain Python decides: identity, conflicts, which lawyer fits and which slots exist are never up to the model. The firm, its clients and the calls are fictional.

## Two implementations

This repository has two versions of the agent, kept on separate branches on purpose. They are not meant to be merged. The rules and the data are the same; how the conversation is run differs.

| Branch | How the conversation is run |
|---|---|
| [`main`](../../tree/main) | One prompt. A speech guard checks every reply against the facts before it is spoken |
| [`stages`](../../tree/stages) (this one) | Nine stages, each with its own prompt and tools. Code decides which moves between them are allowed. No speech guard. The page shows the stage, live |

## How it works

```
browser ─ LiveKit ─ speech to text ─► agent, one stage at a time ─► text to speech
                                        │
                                      tools ─► rules (plain Python) ─► SQLite
```

A usual call goes `greeting` → `identify_caller` → `identify_matter` → `conflict_check` → `route` → `wrap_up` → `end`. `refer_out` and `emergency_resources` are the ways off that path. The stages are in [src/receptionist/agent/stages.py](src/receptionist/agent/stages.py).

Built with LangChain and LangGraph, LiveKit Agents, FastAPI, SQLite, and React. The models are reached through OpenRouter and OpenAI.

## Setup

You need [uv](https://docs.astral.sh/uv/), Node 22.12 or newer, and a local LiveKit server (`brew install livekit`).

1. Put `lawyers.json`, `clients.json` and `schedule.json` in `data/raw/`. They are not in the repository.
2. `cp .env.example .env`, then fill in `OPENROUTER_API_KEY` and `OPENAI_API_KEY`. The Langfuse keys are only for traces and evals.
3. `make setup`

## Run

```bash
make start    # everything in one terminal, Ctrl-C stops it all
```

Open <http://localhost:8000>, press Call and speak. The middle column is the call, the right column is what was decided and why, and the left column is earlier calls. The page is the firm's, not the caller's.

| Command | What it does |
|---|---|
| `make` | Lists every command |
| `make cli` | Talk to the agent in text |
| `make reset` | Loads the data again. Deletes earlier calls and bookings, so run it before a demo |

After switching branches, stop everything and run `make start` again.

## Test

```bash
# unit tests, no network. The tests of the speech guard and the old prompt fail here
uv run pytest -q tests/domain tests/data tests/web tests/agent/test_stages.py tests/agent/test_danger_timeout.py tests/voice/test_hang_up.py
npm --prefix frontend test      # the page
uv run python -m evals.run      # the test calls: needs Langfuse keys, costs money
```

## Documents

- [docs/discovery.md](docs/discovery.md): why, and the decisions behind it
- [docs/spec.md](docs/spec.md): what v1 does
- [docs/backlog.md](docs/backlog.md) and [docs/improvements.md](docs/improvements.md): what was cut, and known limits
- [AGENTS.md](AGENTS.md): rules for working here, and every command

The spec and AGENTS.md were written for `main`. Where they describe the speech guard or the single prompt, this branch differs.
