# Load report

How much the finished service can handle, what gives up first, and what to do about it. Measured on 2027-01-01.

## In short

| Question | Answer |
| --- | --- |
| How many visits can it handle, as it runs by default? | About **2,800 per second**, with 99% answered within 100 ms |
| And at most on this laptop? | About **4,000 per second**, with 4 API containers |
| What limits the speed? | Our Python code in the API. Each container fills one processor core |
| What happens beyond that? | Waiting visitors, then quick refusals. Nothing broke |
| What will run out first in real life? | **The disk, because of the backups.** At only 1 visit per second, a year of clicks needs about 62 GB |
| What to do next? | Stop saving the same old clicks in every backup |

The surprise is the second half: we made the service fast enough for 240 million visits a day, but this laptop could only
*store* about 100,000 a day for a year.

Repeat it with `make stack-down`, then `make capacity`. It takes under four minutes.

## What was tested

The complete service from `deploy/compose.yaml`, with an empty database of its own: proxy, API, worker, Redis and Postgres.
`wrk` sent as many requests as it could, for 5 seconds per step, and each answer was checked. Everything ran on one laptop
(i5-1235U: 2 fast and 8 slow cores), including `wrk`.

## Speed

### More containers

96 connections, averages of four runs:

| API containers | Popular links | Compared to one | New links | Compared to one |
| --- | --- | --- | --- | --- |
| 1 | 1,603 per second | | 571 per second | |
| 2 | 2,857 | 1.8 times | 917 | 1.6 times |
| 4 | 4,067 | 2.5 times | 1,346 | 2.4 times |

Four are not four times as fast. The likely reason is the laptop: it has only two fast cores, and the other parts need some
too. Equal cores should come closer.

"New" links are not in the cache, so Postgres is asked. They are the worst case, and rare in real life.

### Who is busy?

Processor cores in use, with popular links:

| API containers | API | Proxy | Redis | Postgres | Worker |
| --- | --- | --- | --- | --- | --- |
| 1 | **1.0 of 1** | 0.4 | 0.1 | 0.1 | 0.0 |
| 2 | **2.1 of 2** | 0.6 | 0.2 | 0.1 | 0.1 |
| 4 | **4.1 of 4** | 1.0 | 0.3 | 0.2 | 0.1 |

The API is always full, and nothing else is close. That was different before: in the [first version](before-and-after.md),
a single popular link was limited by its row in Postgres, and more processes did not help at all.

### More visitors

Popular links, 2 containers, averages of two runs:

| Connections | Good answers per second | Typical | Slowest 1% | Refused |
| --- | --- | --- | --- | --- |
| 4 | 2,057 | 2 ms | 4 ms | 0 |
| 16 | 3,005 | 5 ms | 9 ms | 0 |
| 64 | 2,809 | 22 ms | 37 ms | 0 |
| 128 | 2,663 | 46 ms | 99 ms | 0 |
| 192 | 2,724 | 68 ms | 139 ms | 0 |
| 400 | 2,700 | 81 ms | 773 ms | 812 |

**From 16 connections on, more visitors only means more waiting.** That is what "full" looks like: the second column stands
still, and the others grow. Our objective (99% within 100 ms) holds until about 128. At 400, the limit of 100 per container
refuses some, and the speed for the others stays the same.

### Writing

| With 2 API containers | Per second | Limited by |
| --- | --- | --- |
| Creating links | 454 | The API's processor time |
| Signing up | 27 | Argon2, slow on purpose: it used 7 cores |
| Storing clicks (the worker) | 9,800 | Not reached: at most 4,067 arrive |

## Space

This is where the real limit is. 2 million realistic clicks took:

| | Per click |
| --- | --- |
| In the database, with indexes | 346 bytes |
| In **each** backup | 81 bytes |

We keep about 20 backups (all of the last 2 days, then one a day), and each holds *all* clicks again. So one click costs 346
bytes in the database, and 20 × 81 = 1,620 bytes in backups: **5 times as much**.

When this report was first written, it was 60 backups and 14 times as much. This table is why we
[changed it](before-and-after.md#15-too-many-backups).

Calculated from that, with clicks kept for 12 months:

| Visits, on average | Database | One backup | All 20 backups | Before, with 60 |
| --- | --- | --- | --- | --- |
| 0.1 per second (8,640 a day) | 1.1 GB | 0.3 GB | 5 GB | 15 GB |
| 1 per second (86,400 a day) | 11 GB | 2.6 GB | **51 GB** | 153 GB |
| 10 per second | 109 GB | 26 GB | **511 GB** | 1,533 GB |

- **This laptop** has 78 GB free. That is enough for an average of about 1.2 visits per second.
- **Backblaze's free 10 GB** hold 30 days of backups only until there are about 4 million clicks, at one a day.
- **Restoring** 2 million clicks took 14 seconds. A year at 1 visit per second should take about 4 minutes.

## What to do next

In this order, because it is the order in which the limits arrive:

| # | Step | Gain | Effort |
| --- | --- | --- | --- |
| 1 | Save finished months only once. They never change | At 1 visit per second: about 7 GB of backups instead of 51 | Medium |
| 2 | Until then: lower `CLICK_RETENTION_MONTHS`, for example to 3 | A quarter of the space. Totals stay, old details go | One setting |
| 3 | Set `API_REPLICAS=4` if it gets busy | 1.4 times the visits on this laptop | One setting |
| 4 | Smaller clicks: the address hash as 32 bytes instead of 64 letters, each browser name stored once | Maybe a third less | Medium |
| 5 | More than one machine | More speed, and no single point of failure | Large |

### After the API, what is next?

These are estimates from the numbers above, and not measurements:

| Limit | At about | Way out |
| --- | --- | --- |
| Database connections | 4 API containers (up to 90 of 100 during an update) | A connection pooler, such as PgBouncer |
| The worker | 9,800 visits per second | A second worker, which is already safe |
| Redis, which mostly uses one core | 13,000 visits per second | A second Redis for the queue |

### What is not worth doing

- **A bigger Postgres, or tuning it.** It is almost idle.
- **More workers.** One does more than twice of what the API can send.
- **Rewriting the redirect.** A profile, rough because measuring slowed the service down, shows no single slow step: about a
  third is talking to Redis, and most of the rest is the framework. There is nothing like the 28% that the connections once
  cost. Another container is cheaper than another framework.

## How far to trust this

- **The load came from the same laptop.** `wrk` and the other programs took 1 to 2 cores. With 4 containers, a separate server
  should do better.
- **No HTTPS and no real network.** Encryption costs the proxy extra, and real visitors are slower and come and go.
- **Short runs.** Nothing here shows what happens after hours or days.
- **An average is not a peak.** If you expect 100 visits per second on average, plan for several times that.
- **The test clicks were invented:** 500,000 visitors and 200 browsers. Real ones may pack a bit better or worse.
