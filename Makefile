# `make` lists the commands. Works with the make 3.81 that macOS ships.

SHELL := /bin/bash
.DEFAULT_GOAL := help
.DELETE_ON_ERROR:

LIVEKIT_PORT := 7880
WEB_PORT := 8000
LIVEKIT := livekit-server --dev
VOICE := uv run python -m receptionist.voice dev
WEB := uv run python -m receptionist.web

DB := data/receptionist.db
RAW := data/raw/lawyers.json data/raw/clients.json data/raw/schedule.json
MODULES := frontend/node_modules/.package-lock.json
PAGE := frontend/dist/index.html
PAGE_SOURCES := $(shell find frontend/src -type f) frontend/index.html \
	frontend/package.json frontend/tsconfig.json frontend/vite.config.ts

.PHONY: help setup start livekit voice web cli page reset tools env free

help: ## List the commands
	@awk -F ':.*## ' '/^[a-z]+:.*## / {printf "  make %-9s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

setup: tools env ## Install, load the data and build the page, only where needed
	uv sync
	@$(MAKE) --no-print-directory $(DB) $(PAGE)

# `set -m` gives each process its own group, so Ctrl-C reaches only this shell. It then stops each
# one once: the voice worker takes a second signal as "force quit". If one stops, all stop. `set +m`
# right after, or bash gives the terminal to each `sleep` and never sees Ctrl-C.
start: free setup ## Start everything in this terminal. Ctrl-C stops it all
	@pids=(); \
	run() { name=$$1; shift; set -m; \
		"$$@" </dev/null > >(trap '' INT TERM; awk -v n="$$name" '{printf "%-8s| %s\n", n, $$0; fflush()}') 2>&1 & \
		pids+=($$!); set +m; }; \
	alive() { for pid in "$${pids[@]}"; do kill -0 $$pid 2>/dev/null || return 1; done; }; \
	stop() { trap '' INT TERM HUP; echo "Stopping..."; \
		kill -TERM "$${pids[@]}" 2>/dev/null; \
		for _ in {1..20}; do jobs -pr | grep -q . || break; sleep 0.5; done; \
		for pid in $$(jobs -pr); do kill -KILL -- -$$pid 2>/dev/null; done; exit $$1; }; \
	trap 'stop 0' INT TERM HUP; \
	run livekit $(LIVEKIT); \
	until nc -z localhost $(LIVEKIT_PORT) 2>/dev/null; do \
		alive || { echo "livekit-server did not start."; stop 1; }; sleep 0.2; done; \
	run voice $(VOICE); \
	run web $(WEB); \
	until nc -z 127.0.0.1 $(WEB_PORT) 2>/dev/null; do \
		alive || { echo "A process stopped while starting, see above."; stop 1; }; sleep 0.2; done; \
	printf '\n  Open http://localhost:%s  (Ctrl-C stops everything)\n\n' $(WEB_PORT); \
	while alive; do sleep 1; done; \
	echo "A process stopped, see above."; stop 1

livekit: ## Only the LiveKit server
	$(LIVEKIT)

voice: env $(DB) ## Only the voice worker. Restart it after changing the agent: it does not reload
	$(VOICE)

web: env $(DB) $(PAGE) ## Only the page and its API
	$(WEB)

cli: env $(DB) ## Talk to the agent in text
	uv run python -m receptionist.cli

page: $(PAGE) ## Build the page, if its sources changed

reset: $(RAW) ## Load the data again. DELETES earlier calls and bookings
	@printf 'This deletes every recorded call and booking. Type yes to go on: '; \
		read -r answer; [ "$$answer" = yes ] || { echo "Nothing changed."; exit 1; }
	uv run python -m receptionist.ingest --reset

tools:
	@for tool in uv node npm livekit-server nc lsof; do command -v $$tool >/dev/null || \
		{ echo "Missing: $$tool (README, Setup)"; exit 1; }; done
	@node -e 'const [a, b] = process.versions.node.split(".").map(Number); \
		process.exit(a > 22 || (a === 22 && b >= 12) ? 0 : 1)' || \
		{ echo "Node 22.12 or newer is needed."; exit 1; }

# Says which keys are missing, never what they are. `.env` is not a target, so make never deletes it.
env:
	@[ -f .env ] || { cp .env.example .env; \
		echo "Created .env. Fill in the keys, then run make again."; exit 1; }
	@for key in OPENROUTER_API_KEY OPENAI_API_KEY; do \
		[ -n "$${!key}" ] || grep -q "^$$key=." .env || { echo "$$key is empty in .env"; exit 1; }; done

# A second worker would take calls from the first, perhaps with older code.
free:
	@for port in $(LIVEKIT_PORT) $(WEB_PORT); do \
		! lsof -nP -iTCP:$$port -sTCP:LISTEN >/dev/null || \
		{ echo "Port $$port is in use: stop what is already running first."; exit 1; }; done
	@! pgrep -f '[r]eceptionist\.voice dev' >/dev/null || \
		{ echo "A voice worker is already running: stop it first."; exit 1; }

# Only when there is none. Loading again is `make reset`, which asks first.
$(DB): | $(RAW)
	uv run python -m receptionist.ingest

$(RAW):
	@echo "Missing $@ (README, Setup)"; exit 1

$(MODULES): frontend/package-lock.json
	npm --prefix frontend ci
	@touch $@

$(PAGE): $(MODULES) $(PAGE_SOURCES)
	npm --prefix frontend run build
	@touch $@
