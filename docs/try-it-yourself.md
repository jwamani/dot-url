# Try it yourself

Twelve experiments, from a first visit to breaking things on purpose. Each has the commands, what we saw, and why. The
output is real, from one laptop: your numbers will differ, but the pattern should not.

| # | Experiment | Takes |
| --- | --- | --- |
| 1 | [Shorten a link and visit it](#1-shorten-a-link-and-visit-it) | 1 minute |
| 2 | [Watch visitors live](#2-watch-visitors-live) | 1 minute |
| 3 | [Break things while they visit](#3-break-things-while-they-visit) | 2 minutes |
| 4 | [Update without anyone noticing](#4-update-without-anyone-noticing) | 2 minutes |
| 5 | [Release a broken version](#5-release-a-broken-version) | 2 minutes |
| 6 | [Freeze the database, and find the request](#6-freeze-the-database-and-find-the-request) | 1 minute |
| 7 | [Follow one visit, step by step](#7-follow-one-visit-step-by-step) | 2 minutes |
| 8 | [Make an alert fire](#8-make-an-alert-fire) | 6 minutes |
| 9 | [Measure an old version against today's](#9-measure-an-old-version-against-todays) | 3 minutes |
| 10 | [Lose the data and get it back](#10-lose-the-data-and-get-it-back) | 1 minute |
| 11 | [Lose the backups too](#11-lose-the-backups-too) | 3 minutes |
| 12 | [Get a message when it breaks](#12-get-a-message-when-it-breaks) | 5 minutes |

## Before you start

You need Docker and [uv](https://docs.astral.sh/uv/), and for experiment 9 also `wrk`. Run everything from the
project's folder.

```sh
uv sync
make stack-up      # the whole service, at http://localhost:8080
make metrics-up    # the dashboard, at http://localhost:3001 (choose "stack" in the app menu)
```

The first time takes a few minutes, for downloads. Everything here only touches these containers.

**Allow yourself more signups.** Each test signs up a user, and we only allow 10 an hour from one address. In
`deploy/.env`, set `SIGNUPS_PER_HOUR=1000`, and run `make stack-up` again. Set it back to 10 when you are done.

**If you get lost:** `make stack-up` brings everything back to normal, except a frozen container, which needs
`docker unpause dot-url-postgres-1`.

---

## 1. Shorten a link and visit it

```sh
curl localhost:8080/api/users -H 'Content-Type: application/json' \
  -d '{"email": "me@example.com", "password": "a-long-password"}'
```

Copy the `api_key` from the answer. It is shown only once.

```sh
KEY=paste-it-here
curl localhost:8080/api/link -H 'Content-Type: application/json' \
  -H "Authorization: Bearer $KEY" -d '{"original_url": "https://example.com"}'
```

Copy the `short_code`, and visit it:

```sh
CODE=paste-it-here
curl -i localhost:8080/api/$CODE
```

```text
HTTP/1.1 302 Found
Location: https://example.com/
X-Request-Id: a592846043d04a0580e67da824bdf92d
```

```sh
curl localhost:8080/api/$CODE/stats -H "Authorization: Bearer $KEY"    # "click_count":1
```

**Why:** the visit only put a note in a queue. The worker counted it a moment later
([how](architecture.md#3-counting-clicks)).

---

## 2. Watch visitors live

Open a second terminal and leave this running. You will need it for the next experiments.

```sh
make visitors
```

```text
time      visits/s  writes/s  failed   slowest
03:13:49       457       218       0    148 ms
03:13:50       474       232       0    122 ms
```

Thirty simulated clients ask all the time and never try again, so each failure is one that a real visitor would have
seen. Press Ctrl+C for the totals. (`make` then adds a line about being interrupted. That is normal.)

"Too many signups" means that you skipped the setting above: our own rate limit at work.

---

## 3. Break things while they visit

With `make visitors` running, try these in the first terminal, a few seconds apart:

```sh
docker kill dot-url-worker-1           # the program that counts
docker start dot-url-worker-1

docker restart dot-url-redis-1         # the cache and the queue
docker restart dot-url-postgres-1      # the database

docker ps --filter name=dot-url-api    # pick one of the two names
docker kill dot-url-api-1              # the name you picked
docker start dot-url-api-1
```

| Broken | What we saw | Why |
| --- | --- | --- |
| Worker | Nothing | Clicks wait in the queue |
| Redis | Slower for about two seconds, at most 672 ms | Postgres answers instead |
| Postgres | Nothing | This link is in the cache |
| One API container | One slower answer, 264 ms | The proxy tries the other one |

**0 of 19,087 requests failed.** More: [when something breaks](architecture.md#8-when-something-breaks).

Now try to win: what do you have to break *together* before visitors notice?

---

## 4. Update without anyone noticing

First the simple way, which replaces both API containers at once. Keep `make visitors` running:

```sh
docker compose -f deploy/compose.yaml up -d --no-deps --force-recreate api
```

```text
03:08:31       452       217       0    128 ms
03:08:32       170        91       0     85 ms
03:08:33         0         0       0      0 ms
03:08:34         0         0       0      0 ms
03:08:35         0         0      30   3036 ms  <-- FAILED
03:08:36         0         0       0      0 ms
03:08:37       212       101       0   2040 ms
```

About four seconds without an answer, and all 30 clients got an error. Now one by one:

```sh
make stack-update
```

```text
Starting a new API container...
03:09:15       419       205       0    153 ms
03:09:16       434       214       0    308 ms
Stopping an old one, after it has finished its requests...
03:09:19       471       229       0    260 ms
```

Not a single failure. To see it with a real change, edit something first, for example the message in
`src/presentation/middleware/load_shedding.py`. `make stack-update-test` does the visiting and the updating in one terminal.

**Why:** the new one works before the old one stops ([lesson](learning/08-rolling-updates.md)).

---

## 5. Release a broken version

```sh
echo 'raise RuntimeError("broken on purpose")' >> src/main.py
make stack-update
```

```text
Starting a new API container...
container dot-url-api-7 is unhealthy
The new version does not start. Its last words:
    raise RuntimeError("broken on purpose")
RuntimeError: broken on purpose
It is removed again, and the old version is still running.
```

Visitors noticed nothing. Repair it by deleting the last line of `src/main.py`, and check with `git diff src/main.py`,
which should print nothing.

**What it does not catch:** a version that starts well and then answers wrongly. That is what `make check` is for, and
the error budget on the dashboard.

---

## 6. Freeze the database, and find the request

A frozen database is worse than a stopped one: it accepts the question and never answers.

```sh
docker pause dot-url-postgres-1
curl -i -w '\nanswered after %{time_total} s\n' localhost:8080/api/neverseen
docker unpause dot-url-postgres-1
```

```text
HTTP/1.1 503 Service Unavailable
Retry-After: 1
X-Request-Id: 8897c9f009bd4d7eab2a3ded3d86c817

answered after 2.003642 s
```

Now find out what happened to exactly this request, with the id from *your* answer:

```sh
docker compose -f deploy/compose.yaml logs --no-log-prefix api | grep 8897c9f009bd4d7eab2a3ded3d86c817
```

```text
{"time": "2027-01-01T00:13:53.182+00:00", "level": "warning", "message": "Slow request", "endpoint": "redirect", "status": 503, "seconds": 2.002, ...}
```

**Why:** every wait has a limit ([before and after](before-and-after.md#7-frozen-database)). A link that is in the cache
still works meanwhile. Try it with your own from experiment 1, right after visiting it.

---

## 7. Follow one visit, step by step

```sh
make tracing-up
```

Visit your link from experiment 1 a hundred times, and make Redis forget it before each visit, so that Postgres is
needed. One in ten requests is traced:

```sh
for i in $(seq 100); do
  docker exec dot-url-redis-1 redis-cli unlink link:v2:$CODE >/dev/null
  curl -s -o /dev/null localhost:8080/api/$CODE
done
```

Wait a few seconds, until the traces have arrived. Open <http://localhost:16686>, choose the service
`dot-url api`, click *Find Traces*, and open one named `GET redirect`:

```text
    0.0 ms  +  3.1   api     GET redirect
    0.4 ms  +  0.2   api     redis get
    0.7 ms  +  0.4   api     postgres acquire
    1.4 ms  +  0.7   api     postgres select
    2.2 ms  +  0.2   api     postgres commit
    2.5 ms  +  0.2   api     redis set
    2.8 ms  +  0.2   api     redis queue_click
  168.2 ms  + 37.7   worker  worker store click
```

The last step belongs to another program, long after the visitor left. Normal visits have no `postgres` steps, because
the link is in the cache ([lesson](learning/07-visibility.md)).

Turn it off again:

```sh
docker compose -f deploy/compose.yaml --profile tracing rm -sf tracing
make stack-up
```

---

## 8. Make an alert fire

```sh
docker stop dot-url-worker-1
```

Redirects keep working, so nobody complains, while the counts stand still. That is what this alert is for. Open
<http://localhost:9090/alerts>: `ClicksAreNotStored` is *pending* first, and *firing* after five to six minutes.

```sh
docker start dot-url-worker-1    # it catches up with the queue, and the alert clears within about a minute
```

`make slo-test` checks all alerts in a second, by feeding them invented numbers.

---

## 9. Measure an old version against today's

Every improvement in [before and after](before-and-after.md) names a commit. Put the old code in a folder beside this
one, and run its own load test. Close other programs first, and stop the containers with `make stack-down`.

```sh
git worktree add ../dot-url-old '5200c2d^'    # before improvements 2, 4, 5, 6 and 7
cd ../dot-url-old
uv sync && make loadtest
cd ../dot-url
make loadtest
git worktree remove ../dot-url-old            # clean up
```

| Requests per second, one run each | Old | Today |
| --- | --- | --- |
| Spread over all links | 367 | 545 |
| 1,000 popular links | 413 | 1,648 |
| One hot link | 323 | 1,960 |

Below the numbers, `make loadtest` prints where the time went. In the old version, look for `acquire` (waiting for a
connection) and, for the hot link, `update` (waiting for the lock). Today both are gone for cached links.

These are lower than in the other documents, because more was running at the time. That is why you always measure both
versions on the same day. Use any other commit from that list in the same way; the oldest ones have no load test yet.

`make overload` does the same for too many visitors, a flood of signups, and a frozen Postgres or Redis. `make capacity`
finds the limits of the complete service, and which part gives up first ([our results](load-report.md)).

---

## 10. Lose the data and get it back

```sh
make stack-up                 # if you stopped it in experiment 9
make backup                   # a file in deploy/backups
make backup-test              # restore it into a throwaway database, and compare
make restore BACKUP=latest    # replace the live data with it
make stack-test
```

Anything created after the backup is gone: create a link between `make backup` and `make restore`, and it will not
exist afterwards. The replaced database is kept, and the script prints how to delete it. More: [backups](backups.md).

**See which backups are kept.** This makes 30 days of empty pretend backups in a temporary folder, and runs the real script
there. Your own backups are not touched:

```sh
folder=$(mktemp -d)
for hours in $(seq 1 6 720); do
  touch -d "$hours hours ago" "$folder/dot-url-$(date -u -d "$hours hours ago" +%Y%m%dT%H%M%SZ).dump"
done
ls "$folder" | wc -l
BACKUP_DIR=$folder sh deploy/backup.sh thin
ls "$folder"
```

```text
120
dot-url-20261218T063321Z.dump
dot-url-20261219T003321Z.dump
dot-url-20261220T003321Z.dump
...
dot-url-20261230T003321Z.dump
dot-url-20261230T063321Z.dump
dot-url-20261230T123321Z.dump
...
dot-url-20270101T003321Z.dump
```

Of 120 files, 21 are left: one a day at first, and all of them for the last two days.

---

## 11. Lose the backups too

```sh
make offsite-setup    # once
make stack-up
make offsite-test
```

```text
OK: the copy is identical to deploy/backups/dot-url-20270101T001855Z.dump
OK: dot-url-20270101T001855Z.dump restored in 1 s: 33 users, 31 links, 284244 clicks
```

Then follow [backups in another place](offsite-backups.md#1-try-it-on-this-machine): look at the encrypted files, delete
the originals, and get them back.

---

## 12. Get a message when it breaks

Keep <http://localhost:8081> open. It shows what your phone would show.

```sh
make message-test
docker stop $(docker compose -f deploy/compose.yaml ps -q api)
```

```text
🔴 The API is down: no container answers.
Run: make stack-up. If you stopped it on purpose, also run: make metrics-down
```

It came 98 seconds after stopping: one minute to be sure, and some time to notice and to collect related alerts. Repair it
with `make stack-up`, and "Solved" follows. More: [messages](messages.md).

---

## Stop everything

```sh
make stack-down      # keeps the data
make metrics-down
```
