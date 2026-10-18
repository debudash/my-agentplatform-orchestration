# Thin front door: every target calls docker compose or uv. Logic lives in Python and compose files.
SHELL := bash
COMPOSE := docker compose
# ISS-063: images were tagged `-local` unless YUNO_IMAGE_TAG was exported, so two test projects built over each
# other's images. The tag now defaults to the test project's name, so each project runs the images it built.
TEST_COMPOSE = YUNO_DB=platform_test GATEWAY_MODE=$${GATEWAY_MODE:-scripted} YUNO_IMAGE_TAG=$${YUNO_IMAGE_TAG:-$${YUNO_TEST_PROJECT:-yuno-test}} docker compose -p $${YUNO_TEST_PROJECT:-yuno-test} -f compose.yaml -f compose.test.yaml

.PHONY: help env run run-obs run-detached down reset logs smoke test test-unit test-integration lint eval eval-gate \
        eval-scripted eval-record eval-report eval-roundtrip bench tunnel clean-clone openapi web-api ps

help: ## list targets
	@grep -E '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | awk -F':.*?## ' '{printf "  %-18s %s\n", $$1, $$2}'

env: ## create .env from .env.example if missing
	@[ -f .env ] || cp .env.example .env

run: env ## build and start the platform, wait until ready
	$(COMPOSE) up -d --build --wait
	@echo "UI  http://127.0.0.1:$${WEB_PORT:-8780}   API docs http://127.0.0.1:$${API_PORT:-8700}/docs"

run-detached: run

run-obs: env ## run with every service exporting traces to Jaeger (UI on 127.0.0.1:16686)
	OTEL_EXPORTER_OTLP_ENDPOINT=http://jaeger:4318 JAEGER_UI_URL=http://127.0.0.1:$${JAEGER_PORT:-16686} \
	  $(COMPOSE) --profile obs up -d --build --wait
	@echo "UI  http://127.0.0.1:$${WEB_PORT:-8780}   Jaeger http://127.0.0.1:$${JAEGER_PORT:-16686}"

down: ## stop everything (data kept)
	$(COMPOSE) down

reset: ## DESTRUCTIVE: drop data volumes, then start fresh
	$(COMPOSE) down -v
	$(MAKE) run

logs: ## follow logs
	$(COMPOSE) logs -f --tail=100

ps:
	$(COMPOSE) ps

smoke: ## the stack is up and answering
	@curl -sf http://127.0.0.1:$${API_PORT:-8700}/readyz && echo " api ready"

test: env ## unit + integration tests, in containers (isolated compose project, scripted model)
	$(TEST_COMPOSE) up -d --build --wait
	$(TEST_COMPOSE) run --rm test -q $(ARGS); status=$$?; $(TEST_COMPOSE) down -v >/dev/null 2>&1; exit $$status

test-unit: env ## unit tests only (no services)
	$(COMPOSE) run --rm --no-deps test -q tests/unit

test-integration: test

lint: env ## ruff + typecheck
	$(COMPOSE) run --rm --no-deps --entrypoint ruff test check src tests evals services

# The eval runner runs inside the test project; reports land in evals/reports, Cassettes in evals/cassettes.
EVAL = $(TEST_COMPOSE) run --rm -v "$(CURDIR)/evals/reports:/app/evals/reports" --entrypoint python test -m evals.runner
EVAL_PY = $(TEST_COMPOSE) run --rm --no-deps -v "$(CURDIR)/evals/reports:/app/evals/reports" --entrypoint python test
# S13 variants: LABEL names the report (baseline, final, sonnet...), PROMPTS a set in seeds/prompts/, MODEL an
# override for every case Agent. A replay must use the same PROMPTS and MODEL as its recording (Cassette keys).
LABEL ?= baseline
PROMPTS ?= v1
MODEL ?=
VARIANT = --prompts $(PROMPTS) $(if $(MODEL),--model $(MODEL))

eval: export GATEWAY_MODE = replay
eval: env ## offline eval from committed cassettes (replay), checked against the recorded report LABEL
	$(TEST_COMPOSE) up -d --build --wait
	$(EVAL) --mode replay --label replay-$(LABEL) $(VARIANT) $(ARGS); status=$$?; $(TEST_COMPOSE) down -v >/dev/null 2>&1; \
	if [ $$status -le 1 ] && [ -f evals/reports/$(LABEL).json ]; then \
	  $(EVAL_PY) -m evals.compare --reproduce evals/reports/$(LABEL).json evals/reports/replay-$(LABEL).json || status=4; fi; \
	exit $$status

eval-report: env ## build evals/reports/compare.md (baseline vs final, model comparison) from committed reports
	$(EVAL_PY) -m evals.compare

eval-roundtrip: env ## S13-AC3 mechanism: record cases through anthropic-stub, replay offline, compare (no key)
	bash scripts/eval_roundtrip.sh

eval-gate: env ## eval, failing if the PRD targets are missed
	$(MAKE) eval ARGS="--gate $(ARGS)"

eval-scripted: export GATEWAY_MODE = scripted
eval-scripted: env ## offline smoke of the runner with each case's scripted turns (no key, no cassettes)
	$(TEST_COMPOSE) up -d --build --wait
	$(EVAL) --mode scripted $(ARGS); status=$$?; $(TEST_COMPOSE) down -v >/dev/null 2>&1; exit $$status

eval-record: export GATEWAY_MODE = live
eval-record: env ## record cassettes live as report LABEL (baseline also records the demo Runs; needs ANTHROPIC_API_KEY)
	@bash scripts/require_key.sh
	$(TEST_COMPOSE) up -d --build --wait
	$(EVAL) --mode live --label $(LABEL) $(VARIANT) $(if $(filter baseline,$(LABEL)),--demo) $(ARGS); status=$$?; \
	$(TEST_COMPOSE) down -v >/dev/null 2>&1; exit $$status

# ISS-102: no -v on this command line: the Windows shell rewrote a mount's container path; compose.yaml mounts it.
bench: env ## p50/p95/p99 of status endpoints in the isolated test project; writes evals/reports/bench.md
	$(TEST_COMPOSE) up -d --build --wait
	$(TEST_COMPOSE) run --rm --entrypoint python test -m evals.bench \
	  --base http://api:8000 $(ARGS); status=$$?; $(TEST_COMPOSE) down -v >/dev/null 2>&1; exit $$status

tunnel: ## start cloudflared and register the Telegram webhook (needs TELEGRAM_BOT_TOKEN)
	bash scripts/tunnel.sh

openapi: ## export the OpenAPI contract and regenerate the web client types
	uv run yuno export-openapi docs/openapi.json
	cd web && npx openapi-typescript ../docs/openapi.json -o src/api/schema.d.ts

clean-clone: ## fresh clone with no secrets must pass test + eval
	bash scripts/clean_clone.sh
