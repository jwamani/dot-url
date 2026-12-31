.PHONY: check lint format-check types test loadtest metrics-up metrics-down stack-up stack-down stack-test fix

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

# Prometheus and Grafana; the dashboard is at http://localhost:3001
metrics-up:
	docker compose -f observability/compose.yaml up -d

metrics-down:
	docker compose -f observability/compose.yaml down

STACK = docker compose -f deploy/compose.yaml

# The whole service in containers, at http://localhost:8080
stack-up: deploy/.env
	$(STACK) up -d --build --wait

# Keeps the data
stack-down:
	$(STACK) down

stack-test:
	uv run --no-sync python deploy/smoke_test.py

# Random secrets, created once and readable only by you
deploy/.env:
	umask 077; sed -e "s/^POSTGRES_PASSWORD=.*/&$$(openssl rand -hex 24)/" \
		-e "s/^IP_HASH_KEY=.*/&$$(openssl rand -hex 32)/" deploy/.env.example > $@

fix:
	uv run --no-sync ruff check --fix .
	uv run --no-sync ruff format .
