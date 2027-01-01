# Bottlenecks

This was the situation after Phase 2, with notes on what fixed it. For the finished service, read the
[load report](load-report.md).

Everything known to limit the service, with evidence, so that we choose work by what it gains. Measured on
2026-12-31 after Phase 2, so "today" below means before Phase 3, on one 12-core laptop that also ran Postgres, Redis and the load generator.

## Summary

| # | Bottleneck | Evidence | Effort | Decision |
| --- | --- | --- | --- | --- |
| 1 | [Connections are reopened constantly](#1-connections-are-reopened-constantly) | 28% of CPU; popular links 445 → 690 req/s without it | Minutes | **Done** |
| 2 | [Clicks are written inside the request](#2-clicks-are-written-inside-the-request) | Popular links 2,463 req/s without it | Large | **Done** |
| 3 | [One row per link takes every click](#3-one-row-per-link-takes-every-click) | About 300 req/s with 1, 2 or 4 processes | Solved by 2 | **Done** |
| 4 | [Only one CPU core is used](#4-only-one-cpu-core-is-used) | 4 processes: 666 → 1,802 req/s | Medium | **Done** in containers |
| 5 | [SQLAlchemy's share of the CPU](#5-sqlalchemys-share-of-the-cpu) | 45% of CPU once 1 is fixed | Medium | Solved for cached redirects |
| 6 | [Nothing limits a flood of requests](#6-nothing-limits-a-flood-of-requests) | 1,000 connections: 2,124 → 1,404 req/s | Medium | **Done** |
| 7 | [Signups are expensive on purpose](#7-signups-are-expensive-on-purpose) | 31 per second, 177 ms CPU each | Small | **Limited** |
| 8 | [Every API call looks up its key](#8-every-api-call-looks-up-its-key) | 682 µs per call | Small | Measure again after 1 |
| 9 | [Redundant indexes](#9-redundant-indexes) | 3 indexes on one column | Small | **Done** |
| 10 | [The connection check](#10-the-connection-check) | 95 µs per transaction | Tiny | Leave |

Gains do not add up: fixing one changes what the others are worth.

## Where the CPU goes

One process serving 1,000 popular links, sampled while it was at 100% of a core:

| Part | Today | With a steady pool |
| --- | --- | --- |
| Logging in to Postgres (`hmac`) | 28% | 0% |
| SQLAlchemy | 31% | 46% |
| FastAPI and Starlette | 13% | 16% |
| uvicorn, event loop and the rest | about 9% | 15% |
| asyncpg | 8% | 7% |
| Redis client | 7% | 9% |
| Our code and metrics | 4% | 7% |
| **Requests per second** | **445** | **690** |

## The details

### 1. Connections are reopened constantly

**Fixed.** The pool kept 5 connections and could open 10 temporary ones (SQLAlchemy's defaults, which we
had written down without questioning). A temporary
connection is closed when it is returned and nobody is waiting. With between 5 and 15 requests at a time,
that happens constantly.

Opening one is costly by design: Postgres's password check (SCRAM) hashes the password 4,096 times, and
asyncpg does that in Python, on the event loop. Every other request waits meanwhile.

| 30 second load test | 5 + 10 temporary | 15 + 0 temporary |
| --- | --- | --- |
| Connections opened | 198 | 18 |
| Popular links | 446 req/s | 656 req/s |

Two more pairs of runs gave 445 → 690 and 391 → 666. Spread traffic (394 → 389) and the hot link
(377 → 314) did not improve in the single pair measured.

It is worst at moderate load: with only 10 requests at a time, a cached redirect used 3,867 µs of CPU
instead of the roughly 1,100 µs its parts add up to.

- **Fix:** keep all 15 connections, and count opened connections in `db_connections_opened_total` so that
  this cannot hide again. Two runs afterwards: spread 386 and 361 req/s, popular links 675 and 647, hot
  link 323 and 332.
- **Cost:** 15 connections per process stay open. Postgres allows 100 by default, which matters for item 4.

### 2. Clicks are written inside the request

Every redirect opens a transaction, updates the row and waits for the commit. This is the largest cost of a
cached redirect. With the write removed as an experiment, and today's pool:

| Workload | Today | Without the write |
| --- | --- | --- |
| Spread | about 350 | 668 |
| 1,000 popular links | about 430 | 2,463 |
| One hot link | about 335 | 3,024 |

The alternative is much cheaper:

| Way of counting one click | CPU in Python |
| --- | --- |
| Own transaction through SQLAlchemy (today) | 663 µs |
| Adding it to a Redis queue | 42 µs |
| Worker writing batches of 500 | 1.3 µs |

- **Fixed in Phase 3:** the click is queued, and a worker writes batches. Spread now reaches 613 req/s, popular
  links 1,896 and the hot link 2,203 ([lesson](learning/04-click-pipeline.md)).
- **Cost:** counts lag by a moment, and there is a queue and a worker to run, monitor and recover.

### 3. One row per link takes every click

An update locks its row until the commit, so clicks on one link are handled one at a time:

| Processes | 1,000 popular links | One hot link |
| --- | --- | --- |
| 1 | 666 req/s | 306 req/s |
| 2 | 1,253 req/s | 282 req/s |
| 4 | 1,802 req/s | 323 req/s |

(With a steady pool.) The lock is held from the update until the commit, about 3.3 ms, so the most that one
link can take is 1 ÷ 3.3 ms, about 300 clicks per second. The number of processes is not in that formula:
more hardware only makes the queue longer. This limit is in the design.

There are three ways out: hold the lock for less time (the ceiling moves a little), split the count over
several rows (ten rows, about ten times the ceiling), or take the lock less often.

- **Fixed in Phase 3,** the third way: hundreds of clicks on a link become a single update. The hot link now
  reaches 2,208, 3,732 and 5,694 req/s with 1, 2 and 4 processes.

### 4. Only one CPU core is used

Python runs our code on one core per process, and the machine has twelve. Four processes gave 2.7 times the
throughput, while sharing the machine with everything else.

- **Fixed** by [running several API containers](deployment.md), each with its own metrics port. The total number
  of connections must fit: 4 processes with 15 each is 60 of 100.
- **Why it waited:** it multiplies whatever each process does, waste included, and did nothing for item 3. Both reasons are
  gone since Phase 3.

### 5. SQLAlchemy's share of the CPU

The same click update costs 568 µs through SQLAlchemy and 93 µs through asyncpg directly.

- **Options:** raw asyncpg on the hot path, giving up typed queries and one consistent way of working.
- **Why not:** after Phase 3 a cached redirect does not use the database at all.

### 6. Nothing limits a flood of requests

There is no rate limit and no limit on waiting requests. A request may wait 30 seconds for a connection,
SQLAlchemy's default, and queries have no time limit. Under overload everyone waits instead of a few being
refused.

- **Fixed in Phase 5** with short waits, query timeouts, rate limits and early refusal
  ([lesson](learning/05-overload.md)).

### 7. Signups are expensive on purpose

Argon2 takes 55 ms and 177 ms of CPU across several cores per password, which is what protects a stolen
database. At most 4 run at once, so signups cannot use up the memory, but they do compete for CPU.

- **Limited in Phase 5,** without weakening the hash: one at a time per process, a short line, and 10 signups per
  hour for each address.

### 8. Every API call looks up its key

Creating a link used 3,971 µs of CPU, of which 682 µs was authentication. Both were measured with item 1
present, which inflates them.

- **Fix, if still worthwhile:** cache the key lookup briefly. The price is that a deactivated user keeps
  access for that long, which is a security decision and not only a performance one.

### 9. Redundant indexes

- `short_links.short_code` has three indexes where one will do. Each takes 3.8 MB per 100,000 links and
  slows down creating links. Redirects suffer little: 82% of click updates touched no index.
- `link_clicks` gets a row for each click. Its index on `link_id` was redundant, because the one on
  `(link_id, clicked_at)` answers the same queries. Phase 3 dropped it, and Phase 4 the others.

### 10. The connection check

`pool_pre_ping` asks Postgres "still there?" before each transaction, for 95 µs. It is why a restart of
Postgres causes no errors. Not worth giving up.

## Order of work

1. **Done: item 1.** Two numbers and a metric, for the largest gain per line of code in the project. Phase 3
   is measured against this healthier baseline.
2. **Done: Phase 3**, for items 2, 3 and 5.
3. **Done: item 4**, as [several API containers](deployment.md).
4. **Done: Phase 5**, for items 6 and 7.
5. **Done: Phase 4**, for item 9 ([lesson](learning/06-postgres.md)).

## How far to trust these numbers

- Identical code varies by up to 28% between runs. Items 1 to 4 are well beyond that, or repeated.
- The load generator shares the machine, so results with several processes are an underestimate.
- `wrk` waits for each answer before asking again. Real users do not, so overload would look worse.
- CPU figures per operation come from small isolated tests. They are good for comparing, not for adding up:
  item 1 was found because the sum did not match the whole.
