#!/bin/sh
# Runs inside the offsite container: "loop" (default), "once", "check", "fetch <file|latest>", or
# "storage", which is a small stand-in for cloud storage on this machine.
set -eu
umask 077

BACKUPS=/backups
# Remembers per destination what was sent, because the key may not be allowed to look.
STATE=/state/$(echo "${OFFSITE_ENDPOINT:-}/${OFFSITE_BUCKET:-}" | tr -c 'A-Za-z0-9.\n-' _)

# rclone reads its settings from these. Empty: no file with settings.
export RCLONE_CONFIG="" RCLONE_CONFIG_REMOTE_TYPE=s3 RCLONE_CONFIG_REMOTE_PROVIDER=Other
export RCLONE_CONFIG_REMOTE_ENDPOINT="${OFFSITE_ENDPOINT:-}"
export RCLONE_CONFIG_REMOTE_REGION="${OFFSITE_REGION:-}"
export RCLONE_CONFIG_REMOTE_ACCESS_KEY_ID="${OFFSITE_KEY_ID:-}"
export RCLONE_CONFIG_REMOTE_SECRET_ACCESS_KEY="${OFFSITE_KEY:-}"
export RCLONE_CONTIMEOUT=10s RCLONE_TIMEOUT=1m

configured() {
	for name in ENDPOINT REGION BUCKET KEY_ID KEY PUBLIC_KEY; do
		eval "value=\${OFFSITE_$name:-}"
		[ -n "$value" ] || { echo "OFFSITE_$name is missing in deploy/.env" >&2; return 1; }
	done
}

send() { # name
	sealed=$STATE/$1.age
	# The no-* options skip steps that an upload-only key may not do. Damage on the way is still
	# found: the storage compares the file with the checksum that is sent along.
	if age --recipient "$OFFSITE_PUBLIC_KEY" --output "$sealed" "$BACKUPS/$1" &&
		rclone copyto "$sealed" "remote:$OFFSITE_BUCKET/$1.age" \
			--no-check-dest --s3-no-head --s3-no-check-bucket --s3-upload-cutoff 1G; then
		rm "$sealed"
		touch "$STATE/$1"
		echo "Sent $1.age"
	else
		rm -f "$sealed"
		echo "OFFSITE COPY FAILED: $1" >&2
		return 1
	fi
}

# The first backup of each day. The same ones stay in backup.sh, so both places agree.
to_send() {
	previous=
	for file in "$BACKUPS"/dot-url-*T*Z.dump; do
		[ -e "$file" ] || continue
		[ "${file%T*}" = "$previous" ] || echo "$file"
		previous=${file%T*}
	done
}

send_new() {
	configured
	mkdir -p "$STATE"
	for file in $(to_send); do
		name=$(basename "$file")
		[ -e "$STATE/$name" ] || send "$name" || return 1
	done
	# Forget files that are gone here. The storage deletes its own copies, by its own rules.
	for mark in "$STATE"/*.dump; do
		[ -e "$BACKUPS/$(basename "$mark")" ] || rm -f "$mark"
	done
}

# What should be sent must have been sent within an hour.
check() {
	configured
	for file in $(to_send); do
		[ -e "$STATE/$(basename "$file")" ] || [ -z "$(find "$file" -mmin +60)" ] || { echo "Not sent: $file"; return 1; }
	done
}

fetch() { # file or "latest"
	# A key that may read, which the server itself does not need.
	if [ -n "${OFFSITE_READ_KEY_ID:-}" ]; then
		export RCLONE_CONFIG_REMOTE_ACCESS_KEY_ID="$OFFSITE_READ_KEY_ID"
		export RCLONE_CONFIG_REMOTE_SECRET_ACCESS_KEY="$OFFSITE_READ_KEY"
	fi
	name=${1%.age}
	if [ "$name" = latest ]; then
		name=$(rclone lsf --files-only "remote:$OFFSITE_BUCKET" | grep '\.dump\.age$' | sort | tail -n 1)
		name=${name%.age}
		[ -n "$name" ] || { echo "There are no backups in $OFFSITE_BUCKET" >&2; exit 1; }
	fi
	[ ! -e "/fetched/$name" ] || { echo "$name is already here"; exit 0; }
	partial=/fetched/$name.partial
	trap 'rm -f "$partial" "$partial.age"' EXIT
	# Copying a file that does not exist counts as a success for rclone, so look for the result.
	rclone copyto "remote:$OFFSITE_BUCKET/$name.age" "$partial.age" --s3-no-check-bucket &&
		[ -e "$partial.age" ] ||
		{ echo "Cannot get $name.age: no such file, or no permission to read" >&2; exit 1; }
	# Fails if a single byte was changed, so a damaged file never gets its final name.
	age --decrypt --identity /private-key --output "$partial" "$partial.age" 2>/dev/null ||
		{ echo "Cannot decrypt $name.age: wrong private key, or a damaged file" >&2; exit 1; }
	mv "$partial" "/fetched/$name"
	echo "Fetched and decrypted $name"
}

case ${1:-loop} in
once) send_new ;;
check) check ;;
fetch) fetch "${2:-latest}" ;;
storage)
	mkdir -p "/storage/$OFFSITE_BUCKET"
	exec rclone serve s3 /storage --addr :9000 --auth-key "$OFFSITE_KEY_ID,$OFFSITE_KEY"
	;;
loop)
	while true; do
		send_new || sleep 240
		sleep 60
	done
	;;
*)
	echo "Unknown command: $1" >&2
	exit 2
	;;
esac
