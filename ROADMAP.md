# Roadmap

To see what each phase gave, [try it yourself](docs/try-it-yourself.md).

Each phase ends with `make check` passing and, where performance is involved, new numbers in the
table below. Order matters: correct first, then measured, then fast.

[Before and after](docs/before-and-after.md) shows the old code, the principle and the new code of each improvement.

## Baseline (2026-12-31)

From `make loadtest`: one uvicorn worker, Postgres 18 in Docker, 100,000 links, 50 connections for
10 seconds, everything on one 12-core laptop that was also running other work. Compare trends, not
absolute values.

| Workload | Requests/s | p50 | p99 | Failures | Clicks recorded |
| --- | --- | --- | --- | --- | --- |
| Spread over all links | 481 | 94 ms | 317 ms | 0 | 4866 of 4818 |
| One hot link | 288 | 149 ms | 364 ms | 0 | 201 of 2884 |

The hot link **lost 93% of its clicks**, fixed in Phase 1. `increment_clicks` read the count and
wrote it back, so concurrent requests overwrote each other. A small excess, as in the first row, is
normal: those requests were still in flight when the timer stopped.

### After Phase 1

Old and new code on the same idle laptop, two runs each in the order old, new, new, old. Both runs
are shown because the spread between them matters.

| Workload | Before: requests/s | After: requests/s | Before: clicks kept | After: clicks kept |
| --- | --- | --- | --- | --- |
| Spread over all links | 541, 524 | 479, 549 | all | all |
| One hot link | 319, 408 | 375, 330 | 7%, 8% | all |

Counting correctly has no measurable cost. Identical code varies by up to 28% between runs, so a
smaller change than that proves nothing without more runs. Compare Phase 2 with the "after" columns.

## Phase 0: Green baseline

*Learn: strict typing, quality gates, trustworthy tests.*

- [x] Ruff, strict mypy and pytest behind `make check`
- [x] Fix the failing tests, type errors and lint errors
- [x] Run integration tests on Postgres; SQLite cannot show locking or concurrency bugs
- [x] Commit a repeatable load test that verifies its own responses
- [x] CI running the same gates (takes effect once pushed)

## Phase 1: Correct and secure

*Learn: race conditions, transactions, authentication, safe error handling.*

- [x] Count clicks atomically, proven by a concurrent test ([lesson](docs/learning/01-lost-updates.md))
- [x] Hash passwords with Argon2 off the event loop
- [x] Store only the hash of API keys, show the key once
- [x] Require an API key to create links; take the owner from the key, not the request body
- [x] Restrict stats to the link's owner
- [x] Return 404 and 410 for missing and expired links
- [x] Stop sending exception text and SQL to clients
- [x] Retry on short-code collisions; handle simultaneous signups with the same email
- [x] Honour `is_active` on redirects
- [x] Make `db_url` required
- [x] Remove `create_all` from startup

## Phase 2: Fast redirects

*Learn: caching, invalidation, stampedes, graceful degradation.*

- [x] Redis cache-aside for code lookups, never redirecting after the link expires
- [x] Cache misses briefly, so unknown codes do not reach Postgres every time
- [x] Collapse simultaneous misses for the same code into one query
- [x] Keep redirecting from Postgres when Redis is slow or down
- [x] Select only the needed columns on the hot path

**Result:** correct and resilient, but not faster yet. Requests per second, before and after:

| Workload | Before | After | Without the click write |
| --- | --- | --- | --- |
| Spread | 513, 513 | 347, 352 | 668 |
| 1,000 popular links | 492, 499 | 399, 461 | 2,463 |
| One hot link | 285, 315 | 310, 361 | 3,024 |

The click write outweighs everything the cache saves ([lesson](docs/learning/03-caching.md)). Phase 3's
target is the last column. The pool fix below has since made popular links faster than before the cache;
links that are not cached stay slower until Phase 3.

## Before Phase 3

[Bottlenecks](docs/bottlenecks.md) lists what limits the service, with evidence and priorities.

- [x] Keep a steady connection pool, and count opened connections in a metric
- [x] Measure a new baseline

| Workload (two runs) | Requests/s | p50 | p99 |
| --- | --- | --- | --- |
| Spread | 386, 361 | 114, 124 ms | 345, 352 ms |
| 1,000 popular links | 675, 647 | 64, 68 ms | 195, 181 ms |
| One hot link | 323, 332 | 138, 132 ms | 307, 316 ms |

## Phase 3: Click pipeline

*Learn: queues, batching, backpressure, at-least-once delivery, idempotency.*

- [x] Drop the redundant `link_id` index on `link_clicks` before filling the table
- [x] Move click writes out of the request through a Redis Stream
- [x] Worker that writes batches to `link_clicks` and updates the totals
- [x] Safe reprocessing after a crash, without counting twice
- [x] A bounded stream, with a defined policy for when it is full
- [x] Hash IP addresses with a secret key

**Result** ([lesson](docs/learning/04-click-pipeline.md)), two runs each:

| Workload | Before: requests/s | After: requests/s | After: p99 |
| --- | --- | --- | --- |
| Spread | 386, 361 | 613, 615 | 270, 262 ms |
| 1,000 popular links | 675, 647 | 1,896, 1,858 | 84, 88 ms |
| One hot link | 323, 332 | 2,203, 2,169 | 34, 32 ms |

The hot link now gains from more processes: 2,208, 3,732 and 5,694 requests per second with 1, 2 and 4.

## Phase 4: Postgres in depth

*Learn: query plans, index cost, pooling, zero-downtime migrations.*

- [x] Drop redundant indexes
- [x] Size the connection pool from measurements
- [x] Keyset pagination for a user's links (`GET /api/link`)
- [x] Partition `link_clicks` by month, and drop months older than a year

**Result** ([lesson](docs/learning/06-postgres.md)): link 45,000 of a user in 0.5 instead of 24.4 ms, a month of clicks
removed in 3 instead of 440 ms, and 2 million clicks migrated while writes waited at most 18 ms.

## Phase 5: Survive overload

*Learn: rate limiting, load shedding, failure testing.*

- [x] Atomic rate limits in Redis, per user and per address, with `429` and `Retry-After`
- [x] Reject excess work early instead of queueing it without limit
- [x] Time limits for connections and queries
- [x] Liveness endpoint and graceful shutdown
- [x] Readiness endpoint: decided against ([why](docs/learning/08-rolling-updates.md#no-readiness-check))
- [x] Failure tests: freeze Redis, freeze Postgres and exhaust the pool during load (`make overload`)

**Result** ([lesson](docs/learning/05-overload.md)): with 1,000 connections, good answers rose from 1,404 to 1,983 per
second and the typical wait fell from 217 to 47 ms. A frozen Postgres no longer leaves visitors without an answer.

- [ ] Stop floods before they reach the application, with a firewall or a CDN

## Phase 6: See what is happening

*Learn: metrics, tracing, service-level objectives.*

- [x] Structured logs with request IDs and no secrets
- [x] Prometheus metrics for requests, database operations and the pool, with a Grafana dashboard
  ([guide](docs/metrics.md)), done early so that the other phases can be measured
- [x] Metrics for the cache
- [x] Metrics for queue lag, added along with the click pipeline
- [x] OpenTelemetry traces from request to database and worker (`make tracing-up`)
- [x] Objectives for redirect latency and availability, with a dashboard and tested alerts
- [x] Send alerts as messages, to a stand-in for Telegram for now ([guide](docs/messages.md))
- [ ] Use the real Telegram ([steps](docs/messages.md#4-get-them-on-your-phone))
- [ ] Check the service from another machine, and notice when this one is silent
- [ ] Check what the 30 day rules cost Prometheus once there are 30 days of data

**Result** ([lesson](docs/learning/07-visibility.md)): one trace follows a visit into the worker, at no measurable cost with
1% of requests traced. It also exposed requests that hung while Postgres was frozen; they now get an answer within 3 s.

## Phase 7: Ship it

*Learn: containers, horizontal scaling, capacity planning.*

- [x] Small non-root image, and Compose for the full stack ([guide](docs/deployment.md)), done early
- [x] Backups, with a tested restore ([guide](docs/backups.md))
- [x] Encrypted copies of the backups, with a tested way back ([guide](docs/offsite-backups.md)); test storage for now
- [ ] Send them to Backblaze ([steps](docs/offsite-backups.md#3-switch-to-backblaze))
- [x] A message when a backup is late ([guide](docs/messages.md))
- [x] Replace containers one by one, so that updates fail no requests ([lesson](docs/learning/08-rolling-updates.md))
- [x] Several API containers, with the total connection count planned
- [x] Final load report: where it saturates, what limits it, and what to do next ([report](docs/load-report.md))
- [x] Keep 20 backups instead of 60: all of 2 days, then one a day ([why](docs/before-and-after.md#15-too-many-backups))
- [ ] Save finished months of clicks only once, because backups fill the disk long before the processor is full

**Result:** 2,800 visits per second with 2 API containers and 4,000 with 4, limited by the API's processor time. But at an
average of 1 visit per second, a year of clicks needs 11 GB in the database and 51 GB in backups (153 GB before we kept fewer).

## Out of scope for now

Microservices, Kubernetes, sharding and a frontend. None is justified until a measurement shows a
limit that the phases above cannot fix.
