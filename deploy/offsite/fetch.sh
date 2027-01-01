#!/bin/sh
# Get a backup back from the other place. Usage: fetch.sh [file|latest] [folder]
# Set OFFSITE_PRIVATE_KEY_FILE if the key is not in deploy/offsite-private-key.txt.
set -eu
cd "$(dirname "$0")/.."

key=${OFFSITE_PRIVATE_KEY_FILE:-$PWD/offsite-private-key.txt}
[ -f "$key" ] || { echo "The private key is not in $key" >&2; exit 1; }
# Only this short-lived container ever gets the private key.
docker compose -f compose.yaml --progress quiet run --rm --no-deps -T \
	--volume "$(realpath "$key"):/private-key:ro" --volume "${2:-$PWD/backups}:/fetched" \
	offsite fetch "${1:-latest}"
