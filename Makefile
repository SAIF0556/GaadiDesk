.PHONY: seed dev check test lint live schemas
.PHONY: help warmup demo replay eval holdout holdout-verify baseline baseline-holdout ladder record export ui
seed: ## Seed the mock Fleet Portal and ticketing DBs (plain `make` runs this)
	uv run python -m mocks.data.seed
dev: ## Run the stack: simulator :8090, agent :8000, mocks :8100
	bash scripts/dev.sh
check: lint ## Gate: ruff + offline pytest (contract, unit, golden) with SIE_FAKE=1
	SIE_FAKE=1 uv run pytest -q tests/contract tests/unit tests/golden
lint: ## Ruff (E9,F) over app mocks eval scripts tests tools
	uv run ruff check app mocks eval scripts tests tools --select E9,F --quiet
live: ## Live SIE tests (needs SIE_API_KEY in .env; spends credits)
	uv run pytest -m live -q
schemas: ## Export JSON schemas of the contracts to schemas/
	uv run python -m app.contracts.export_schema schemas

# Agent DB the demo recording used; override with `make export DB=path/to/agent.db`.
DB = $(shell uv run python -c "import json; print(json.load(open('docs/media/demo_timeline.json'))['agent_db'])" 2>/dev/null)

help: ## List make targets with one-line descriptions
	@echo "Usage: make <target>   (plain \`make\` runs seed)"
	@awk 'BEGIN {FS = ":.*## "} /^[a-zA-Z0-9_-]+:.*## / {printf "  %-17s %s\n", $$1, $$2}' $(firstword $(MAKEFILE_LIST))
warmup: ## Warm up the SIE models before a demo (live SIE calls)
	uv run python scripts/sie_warmup.py
demo: seed ## Seed the mocks, then run the stack (make dev)
	$(MAKE) dev
replay: ## Replay the scripted demo conversation at 4x speed (needs make dev running)
	uv run python scripts/run_demo.py --speed 4
eval: ## Run the main eval (full arm) into eval/results/latest and print the report
	uv run python eval/run_eval.py --arm full
	uv run python eval/report.py
holdout: ## Run the eval on the hold-out scenario set into eval/results/holdout and print the report
	uv run python eval/run_eval.py --arm full --run holdout --scenario samples/eval_holdout.json
	uv run python eval/report.py --run holdout
holdout-verify: ## Check the hold-out set matches its committed SHA-256
	shasum -a 256 -c samples/eval_holdout.sha256
baseline: ## Single-LLM baseline on the main eval scenarios (needs make eval first)
	uv run python eval/baseline_llm.py --from eval/results/latest/full.json --scenario samples/eval_main.json --run latest
baseline-holdout: ## Single-LLM baseline on the hold-out scenarios (needs make holdout first)
	uv run python eval/baseline_llm.py --from eval/results/holdout/full.json --scenario samples/eval_holdout.json --run holdout
ladder: ## Decider ladder comparison over eval/results/latest
	uv run python eval/decider_ladder.py --run latest
record: ## Record the demo run into docs/media (keeps the run's state)
	uv run python scripts/record_demo.py --out docs/media --keep-state
export: ## Export the recorded demo run to samples/demo_run (DB from docs/media/demo_timeline.json)
	@test -n "$(DB)" || { echo "export: no agent DB; run make record first or pass DB=path/to/agent.db" >&2; exit 1; }
	uv run python scripts/export_demo_run.py --db "$(DB)" --out samples/demo_run
ui: ## Browser smoke test of dashboard + simulator (SIE_FAKE=1; needs Playwright Chromium)
	SIE_FAKE=1 uv run pytest -m ui -q tests/ui
