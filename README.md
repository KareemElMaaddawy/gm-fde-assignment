# AI receptionist for Lakeshore Davies LLP

A one-day proof of concept. A caller talks to it in the browser; it identifies them, checks conflicts, and connects, books, redirects or hands over.

- What we build and why: [docs/spec.md](docs/spec.md), [docs/discovery.md](docs/discovery.md)
- What we cut: [docs/backlog.md](docs/backlog.md)
- How agents work here, and every command: [AGENTS.md](AGENTS.md)

## Setup

1. `uv sync` (Python 3.13 is downloaded if missing).
2. Put `lawyers.json`, `clients.json` and `schedule.json` in `data/raw/`. They are never committed.
3. Copy `.env.example` to `.env` and fill in the keys.
4. `brew install livekit` for the local voice server.
