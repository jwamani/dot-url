#!/bin/sh
# Replace the live database with a backup. The current one is renamed, not deleted.
# Usage: restore.sh <file in deploy/backups | latest>
set -eu
cd "$(dirname "$0")"

wanted=${1:?Usage: make restore BACKUP=<file in deploy/backups, or latest>}
[ "$wanted" != latest ] || wanted=$(ls backups/*.dump | tail -n 1)
file=$(basename "$wanted")
[ -f "backups/$file" ] || { echo "There is no deploy/backups/$file" >&2; exit 1; }

stack() { docker compose -f compose.yaml "$@"; }
sql() { stack exec -T postgres psql -U dot_url -d postgres -v ON_ERROR_STOP=1 -qc "$1"; }

# The slow part happens beside the live database. If it fails, nothing has changed.
echo "Loading $file..."
stack up --detach --wait postgres backup
sql 'DROP DATABASE IF EXISTS dot_url_restoring'
sql 'CREATE DATABASE dot_url_restoring'
stack exec -T backup pg_restore -d dot_url_restoring --no-owner --exit-on-error "/backups/$file"

old=dot_url_before_$(date -u +%Y%m%dt%H%M%Sz)
echo "Switching..."
# Whatever happens from here, start the service again.
trap 'stack up --detach --wait' EXIT
stack stop api worker
# One statement string is one transaction: both names change, or neither.
sql "SELECT pg_terminate_backend(pid) FROM pg_stat_activity
	WHERE datname IN ('dot_url', 'dot_url_restoring');
	ALTER DATABASE dot_url RENAME TO $old;
	ALTER DATABASE dot_url_restoring RENAME TO dot_url" >/dev/null
# Cached links may not exist in the backup. Queued clicks stay: the worker skips unknown links.
stack exec -T redis sh -c "redis-cli --scan --pattern 'link:*' | xargs -r redis-cli unlink" >/dev/null

echo "Restored $file. The previous database is kept as $old; once you no longer need it:"
echo "  docker compose -f deploy/compose.yaml exec postgres dropdb -U dot_url $old"
