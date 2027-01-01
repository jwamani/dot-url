#!/bin/sh
# Prepare copies of the backups in another place. Starts with test storage on this machine; see
# docs/offsite-backups.md for the real thing. Usage: make offsite-setup
set -eu
cd "$(dirname "$0")/.."
umask 077

! grep -q '^OFFSITE_PUBLIC_KEY=.' .env || { echo "Already set up: see OFFSITE_ in deploy/.env"; exit 0; }
[ ! -e offsite-private-key.txt ] || { echo "deploy/offsite-private-key.txt exists already" >&2; exit 1; }

docker build --quiet --tag dot-url-offsite offsite >/dev/null
# Made without a network: nothing but this machine has ever seen it.
docker run --rm --network none --entrypoint age-keygen dot-url-offsite \
	>offsite-private-key.txt 2>/dev/null
public=$(docker run --rm --interactive --network none --entrypoint age-keygen dot-url-offsite -y \
	<offsite-private-key.txt)

cat >>.env <<END

# Encrypted copies of the backups in another place. See docs/offsite-backups.md.
# offsite sends them; offsite-storage is the test storage on this machine.
COMPOSE_PROFILES=offsite,offsite-storage
OFFSITE_ENDPOINT=http://offsite-storage:9000
OFFSITE_REGION=local
OFFSITE_BUCKET=dot-url-backups
OFFSITE_KEY_ID=test
OFFSITE_KEY=$(openssl rand -hex 24)
OFFSITE_PUBLIC_KEY=$public
END
echo "Ready. Start it with: make stack-up"
echo "deploy/offsite-private-key.txt opens the copies. Without it they are useless, so keep it in a"
echo "password manager too. Once you store real data, it should not stay on this machine."
