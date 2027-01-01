.PHONY: check lint format-check types test loadtest overload capacity metrics-up metrics-down stack-up stack-update stack-update-test visitors stack-down stack-test tracing-up slo-test \
	backup backup-test restore offsite-setup offsite-test offsite-fetch message-test message-log fix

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

# What visitors get when there is too much to do, or when Postgres or Redis hangs
overload:
	uv run --no-sync python -m loadtests.overload

# How much the complete service can handle, and what gives up first. Five minutes; stop yours first
capacity:
	uv run --no-sync python -m loadtests.capacity

# Check that the alerts fire when they should, and only then
slo-test:
	docker run --rm --entrypoint promtool -v ./observability:/o:ro -w /o prom/prometheus:v3.17.0 test rules rules.test.yaml

# Prometheus and Grafana; the dashboard is at http://localhost:3001
metrics-up:
	docker compose -f observability/compose.yaml up -d

# Send yourself a test message, the way a real alert travels
message-test:
	uv run --no-sync python observability/message_test.py

# What happened to the messages
message-log:
	docker compose -f observability/compose.yaml logs --tail 30 alertmanager telegram-stand-in

metrics-down:
	docker compose -f observability/compose.yaml down

# They must exist and be yours before a container uses them
FOLDERS = deploy/backups deploy/offsite-data/state deploy/offsite-data/storage
STACK = docker compose -f deploy/compose.yaml
export BACKUP_USER := $(shell id -u):$(shell id -g)

# The whole service in containers, at http://localhost:8080
stack-up: deploy/.env | $(FOLDERS)
	$(STACK) up -d --build --wait

# Switch to the code in this folder, one container at a time, without visitors noticing
stack-update: deploy/.env
	deploy/update.sh

# The same under load; fails if a single request fails
stack-update-test:
	uv run --no-sync python deploy/visitors.py deploy/update.sh

# Simulated visitors until Ctrl+C. Break something in another terminal, and see what they notice
visitors:
	uv run --no-sync python deploy/visitors.py

# Keeps the data
stack-down:
	$(STACK) down

stack-test:
	uv run --no-sync python deploy/smoke_test.py

# The same, and every tenth request is traced: http://localhost:16686. `make stack-up` turns it off
tracing-up: deploy/.env | $(FOLDERS)
	TRACES_URL=http://tracing:4318 TRACES_SHARE=0.1 $(STACK) --profile tracing up -d --build --wait

# Backups also run by themselves; this makes one now
backup:
	$(STACK) exec -T backup /bin/sh /backup.sh once

# Restore the newest backup into a throwaway database
backup-test:
	deploy/backup_test.sh

# Replace the live data: make restore BACKUP=latest, or a file name from deploy/backups
restore:
	deploy/restore.sh "$(BACKUP)"

# Encrypted copies of the backups in another place; test storage on this machine at first
offsite-setup: deploy/.env
	deploy/offsite/setup.sh

# Send what is missing, get the newest copy back, decrypt and restore it
offsite-test:
	deploy/offsite/test.sh

# Put a copy back into deploy/backups: make offsite-fetch, or with BACKUP=<file>
offsite-fetch: | $(FOLDERS)
	deploy/offsite/fetch.sh "$(or $(BACKUP),latest)"

$(FOLDERS):
	umask 077; mkdir -p $@

# Random secrets, created once and readable only by you
deploy/.env:
	umask 077; sed -e "s/^POSTGRES_PASSWORD=.*/&$$(openssl rand -hex 24)/" \
		-e "s/^IP_HASH_KEY=.*/&$$(openssl rand -hex 32)/" deploy/.env.example > $@

fix:
	uv run --no-sync ruff check --fix .
	uv run --no-sync ruff format .
