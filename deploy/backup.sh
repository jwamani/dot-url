#!/bin/sh
# Runs inside the backup container: "loop" (default), "once" or "check".
set -eu
umask 077 # Backups contain email addresses and password hashes.

DIR=/backups
EVERY_MINUTES=$((${BACKUP_EVERY_HOURS:-6} * 60))
KEEP_DAYS=${BACKUP_KEEP_DAYS:-14}

made_within() { # minutes
	[ -n "$(find "$DIR" -name '*.dump' -mmin "-$1" | head -n 1)" ]
}

backup() {
	name=dot-url-$(date -u +%Y%m%dT%H%M%SZ)
	partial=$DIR/$name.partial
	# Only a complete, readable file gets the final name. Reading all of it finds damage that
	# looking at the table of contents would miss.
	if pg_dump --format=custom --lock-wait-timeout=60s --file="$partial" &&
		pg_restore --file=/dev/null "$partial"; then
		mv "$partial" "$DIR/$name.dump"
		echo "Saved $name.dump ($(du -h "$DIR/$name.dump" | cut -f1))"
	else
		rm -f "$partial"
		echo "BACKUP FAILED" >&2
		return 1
	fi
	# Only after a success, so that a long series of failures never deletes the last good copy.
	find "$DIR" -name '*.dump' -mtime "+$KEEP_DAYS" -delete
	# Left behind if the container was killed halfway.
	find "$DIR" -name '*.partial' -mtime +1 -delete
}

case ${1:-loop} in
once) backup ;;
# Unhealthy when a backup is an hour late.
check) made_within $((EVERY_MINUTES + 60)) ;;
loop)
	while true; do
		# Going by the age of the newest file means that restarts neither skip nor repeat one.
		made_within "$EVERY_MINUTES" || backup || sleep 240
		sleep 60
	done
	;;
*)
	echo "Unknown command: $1" >&2
	exit 2
	;;
esac
