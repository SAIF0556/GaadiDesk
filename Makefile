.PHONY: seed dev check test lint live schemas
seed:
	uv run python -m mocks.data.seed
dev:
	bash scripts/dev.sh
check: lint
	SIE_FAKE=1 uv run pytest -q tests/contract tests/unit tests/golden
lint:
	uv run ruff check app mocks eval scripts tests tools --select E9,F --quiet
live:
	uv run pytest -m live -q
schemas:
	uv run python -m app.contracts.export_schema schemas
