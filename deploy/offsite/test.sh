#!/bin/sh
# Prove that a copy can be used: send what is missing, get the newest copy back, compare and restore it.
# Usage: make offsite-test
set -eu
cd "$(dirname "$0")/.."

fetched=$(mktemp -d)
trap 'rm -rf "$fetched"' EXIT
docker compose -f compose.yaml exec -T offsite /bin/sh /offsite.sh once
offsite/fetch.sh latest "$fetched"

file=$(ls "$fetched")
cmp "$fetched/$file" "backups/$file"
echo "OK: the copy is identical to deploy/backups/$file"
./backup_test.sh "$fetched/$file"
