#!/bin/sh
# Runs inside the backup container: "loop" (default), "once", "check" or "thin".
set -eu
umask 077 # Backups contain email addresses and password hashes.

DIR=${BACKUP_DIR:-/backups}
EVERY_MINUTES=$((${BACKUP_EVERY_HOURS:-6} * 60))
KEEP_DAYS=${BACKUP_KEEP_DAYS:-14}
KEEP_ALL_DAYS=2

made_within() { # minutes
	[ -n "$(find "$DIR" -name '*.dump' -mmin "-$1" | head -n 1)" ]
}

older_than() { # file, days
	[ -n "$(find "$1" -mmin "+$(($2 * 1440))")" ]
}

# Keep everything for two days, and then only the first backup of each day. Whoever goes back a week
# does not mind which hour. The first, because that one never changes once it exists.
thin() {
	previous=
	for file in "$DIR"/dot-url-*T*Z.dump; do # Sorted by name, so the oldest comes first.
		[ -e "$file" ] || continue
		day=${file%T*}
		if older_than "$file" "$KEEP_DAYS"; then
			rm "$file"
		elif [ "$day" = "$previous" ] && older_than "$file" "$KEEP_ALL_DAYS"; then
			rm "$file"
		else
			previous=$day
		fi
	done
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
	thin
	# Left behind if the container was killed halfway.
	find "$DIR" -name '*.partial' -mtime +1 -delete
}

case ${1:-loop} in
once) backup ;;
thin) thin ;;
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
