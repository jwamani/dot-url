# Backups

A backup that has never been restored is a hope, not a backup. So restoring is one command here, and CI runs it.

```sh
make backup                   # save now; it also happens by itself every 6 hours
make backup-test              # restore the newest one into a throwaway database
make restore BACKUP=latest    # replace the live data; or name a file from deploy/backups
```

## Two questions to ask of any backup

| Question | Name | Here |
| --- | --- | --- |
| How much can we lose? | Recovery point (RPO) | Up to 6 hours of changes |
| How long until we are back? | Recovery time (RTO) | 10 seconds with 63,559 clicks; it grows with the data |

Change the first with `BACKUP_EVERY_HOURS` in `deploy/.env`. To lose only seconds, Postgres can archive every
change as it happens (WAL archiving, for example with pgBackRest). That is more to run and to understand, and
worth it once six hours of lost links would really hurt.

## How a backup is made

The `backup` container runs `pg_dump`, which reads one consistent moment while everything keeps working.

- **A file only gets its final name once it is complete and has been read back in full.** Half a backup never
  looks like a whole one.
- **All backups of the last 2 days are kept, and then only the first of each day, for 14 days.** That makes about 20
  files. Days are counted in UTC. Backups you make by hand follow the same rule, so copy one elsewhere to keep it.
- **Old files are only deleted after a new backup succeeded.** If backups break, the last good one stays.
- **The container turns `unhealthy`** when a backup is an hour late. See it with
  `docker compose -f deploy/compose.yaml ps`. You also get a [message](messages.md).
- **They are normal files in `deploy/backups`,** not in a Docker volume, so `docker compose down -v` spares them.
  Only you can read them, because they contain email addresses and password hashes.

## How a restore works

1. Load the backup into a new database, beside the live one. A damaged file fails here, and nothing has changed.
2. Stop the API and the worker, and swap the names of the two databases in one transaction.
3. Clear the cached links, run any missing migrations, and start again.

Visitors only notice step 2 onwards. The old database is kept as `dot_url_before_<time>`, because restoring the
wrong file is an easy mistake. Going back is another swap, and the script prints how to delete it.

## If the database is lost

1. **Look at the files first:** `ls -l deploy/backups`. Pick one from before the loss, by name. Do not use `latest`:
   the new, empty database is backed up too, so the newest file may contain nothing.
2. **Copy that file somewhere else,** so that it cannot be deleted for being old.
3. `make stack-up`, which creates an empty database if the volume is gone.
4. `make restore BACKUP=<that file>`, then `make stack-test`.

## Tested

| What went wrong | Result |
| --- | --- |
| The database volume was deleted | All 6 users, 13 links and 90,179 clicks were back |
| Restoring while under load | 10 of 40,594 requests failed |
| A backup cut in half | Refused by the test and by the restore; live data unchanged |
| `pg_dump` could not log in | Reported as failed; older backups kept |

## They grow faster than the database

Each backup holds everything again, including clicks from months ago that never change. With 20 of them, they take about 5
times as much space as the clicks in the database. It was 14 times when we kept all of them for 14 days
([before and after](before-and-after.md#15-too-many-backups)). The [load report](load-report.md#space) has the numbers.

See which ones are kept, with 30 days of empty pretend backups in a temporary folder:
[experiment 10](try-it-yourself.md#10-lose-the-data-and-get-it-back).

## What this does not protect against

- **Losing the machine or its disk.** These backups are on the same disk as the database. Encrypted copies go to
  [another place](offsite-backups.md), once you have set that up.
- **Losing `deploy/.env`.** It is not in the backups. Keep a copy of `IP_HASH_KEY` in a password manager; without
  it, returning visitors look new.
- **Clicks waiting in Redis,** normally a fraction of a second's worth.
