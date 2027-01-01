#!/bin/sh
# Replace the running version with the code in this folder, one container at a time, so that visitors
# notice nothing. If the new version does not start, the old one keeps running.
# Usage: make stack-update
set -eu
cd "$(dirname "$0")"

# Long enough for the proxy to hear about a new container (see `refresh` in the Caddyfile).
PROXY_NOTICES=2
START_LIMIT=60

stack() { docker compose -f compose.yaml --progress quiet "$@"; }
count() { stack ps --quiet api | wc -l; }

# Two updates at the same time would stop each other's containers.
exec 9<update.sh
flock --nonblock 9 || { echo "Another update is running." >&2; exit 1; }

old=$(stack ps --quiet api)
[ -n "$old" ] || { echo "Nothing is running yet. Start it with: make stack-up" >&2; exit 1; }
wanted=$(stack config --format json api | sed -n 's/.*"replicas": \([0-9]*\).*/\1/p')
[ "${wanted:-0}" -ge 1 ] || { echo "Cannot tell how many API containers you want." >&2; exit 1; }

# If anything goes wrong, the name `dot-url` must mean the working version again. Otherwise the next
# command that recreates a container, such as `make restore`, would start the broken one.
working=$(docker inspect --format '{{.Image}}' "$(echo "$old" | head -n 1)")
trap 'docker tag "$working" dot-url' EXIT
trap 'exit 130' INT TERM

echo "Building..."
stack build --quiet migrate

# The old version keeps working on the new tables, so a migration must not break it.
echo "Updating the tables..."
stack run --rm --no-deps -T migrate

for container in $old; do
	# After an interrupted update there may already be one too many.
	if [ "$(count)" -le "$wanted" ]; then
		before=$(stack ps --quiet api)
		echo "Starting a new API container..."
		if ! stack up --detach --no-deps --no-recreate --no-build --scale "api=$(($(count) + 1))" \
			--wait --wait-timeout "$START_LIMIT" api; then
			echo "The new version does not start. Its last words:" >&2
			for new in $(stack ps --all --quiet api); do
				case $before in *"$new"*) continue ;; esac
				docker logs --tail 5 "$new" >&2
				docker rm --force "$new" >/dev/null
			done
			echo "It is removed again, and the old version is still running." >&2
			exit 1
		fi
		sleep "$PROXY_NOTICES"
	fi
	echo "Stopping an old one, after it has finished its requests..."
	docker stop "$container" >/dev/null
	docker rm "$container" >/dev/null
done

# Clicks wait in the queue meanwhile. This also applies a changed API_REPLICAS.
echo "Replacing the worker..."
stack up --detach --no-deps --no-build --wait api worker backup-watch
trap - EXIT
echo "Done: $(count) API containers and the worker run the new version."
