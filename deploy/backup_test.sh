#!/bin/sh
# Restore a backup into a throwaway Postgres and look at the result. Never touches the live one.
# Usage: backup_test.sh [file]; the newest backup by default.
set -eu
cd "$(dirname "$0")"

file=${1:-$(ls backups/*.dump | tail -n 1)}
name=dot-url-backup-test-$$
trap 'docker rm --force --volumes "$name" >/dev/null 2>&1 || true' EXIT

# No network: a copy of real data has no reason to reach anything.
docker run --detach --name "$name" --network none --env POSTGRES_HOST_AUTH_METHOD=trust \
	postgres:18-alpine -c fsync=off >/dev/null
query() { docker exec "$name" psql -h 127.0.0.1 -U postgres -v ON_ERROR_STOP=1 -tAc "$1"; }

tries=0
until query 'SELECT 1' >/dev/null 2>&1; do
	tries=$((tries + 1))
	[ "$tries" -lt 60 ] || { echo "The test database did not start" >&2; exit 1; }
	sleep 0.5
done

started=$(date +%s)
docker exec -i "$name" pg_restore -h 127.0.0.1 -U postgres -d postgres --no-owner --exit-on-error <"$file"

[ -n "$(query 'SELECT version_num FROM alembic_version')" ] || { echo "No schema version" >&2; exit 1; }
# A click and its total are saved together, so a total below the stored clicks means broken data.
broken=$(query 'SELECT count(*) FROM short_links s WHERE click_count <
	(SELECT count(*) FROM link_clicks c WHERE c.link_id = s.id)')
[ "$broken" = 0 ] || { echo "$broken links have a wrong total" >&2; exit 1; }

echo "OK: $(basename "$file") restored in $(($(date +%s) - started)) s:" \
	"$(query 'SELECT count(*) FROM users') users," \
	"$(query 'SELECT count(*) FROM short_links') links," \
	"$(query 'SELECT count(*) FROM link_clicks') clicks"
