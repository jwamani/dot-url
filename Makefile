.PHONY: check lint format-check types test loadtest fix

# Run the gates in parallel with: make -j4 check
check: lint format-check types test

lint:
	uv run --no-sync ruff check .

format-check:
	uv run --no-sync ruff format --check .

types:
	uv run --no-sync mypy

test:
	uv run --no-sync pytest -q

# Needs Docker and wrk; run it with nothing else using the machine.
loadtest:
	uv run --no-sync python -m loadtests.redirects

fix:
	uv run --no-sync ruff check --fix .
	uv run --no-sync ruff format .
