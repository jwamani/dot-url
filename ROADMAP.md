# Roadmap

Each phase ends with `make check` passing and, where performance is involved, new numbers in the
table below. Order matters: correct first, then measured, then fast.

## Baseline (2026-12-31)

One uvicorn worker, local Postgres 18, 100,000 links, `wrk -t4 -c50 -d10s`, everything on one
12-core laptop that was also running other work. Compare trends, not absolute values.

| Workload | Requests/s | p50 | p99 |
| --- | --- | --- | --- |
| Redirects spread over all links | 586 | 79 ms | 221 ms |
| Redirects to one hot link | 521 | 87 ms | 215 ms |

The hot link served 5,215 redirects but recorded 564 clicks: **89% were lost**. `increment_clicks`
reads the count and writes it back, so concurrent requests overwrite each other.

## Phase 0: Green baseline

*Learn: strict typing, quality gates, trustworthy tests.*

- [x] Ruff, strict mypy and pytest behind `make check`
- [ ] Fix the failing tests, type errors and lint errors
- [ ] Run integration tests on Postgres; SQLite cannot show locking or concurrency bugs
- [ ] Commit a repeatable load test that verifies its own responses
- [ ] CI running the same gates

## Phase 1: Correct and secure

*Learn: race conditions, transactions, authentication, safe error handling.*

- [ ] Count clicks atomically, proven by a concurrent test
- [ ] Hash passwords with Argon2 off the event loop (stored in plaintext today)
- [ ] Store only the hash of API keys (stored in plaintext today), show the key once
- [ ] Require an API key to create links; take the owner from the key, not the request body
- [ ] Restrict stats to the link's owner
- [ ] Return 404 and 410 for missing and expired links (500 today)
- [ ] Stop sending exception text and SQL to clients
- [ ] Retry on short-code collisions; handle simultaneous signups with the same email
- [ ] Honour `is_active` on redirects
- [ ] Make `db_url` required; remove `create_all` from startup

## Phase 2: Fast redirects

*Learn: caching, invalidation, stampedes, graceful degradation.*

- [ ] Redis cache-aside for code lookups, with TTLs that never outlive the link
- [ ] Cache misses briefly, so unknown codes do not reach Postgres every time
- [ ] Collapse simultaneous misses for the same code into one query
- [ ] Keep redirecting from Postgres when Redis is slow or down
- [ ] Select only the needed columns on the hot path

## Phase 3: Click pipeline

*Learn: queues, batching, backpressure, at-least-once delivery, idempotency.*

- [ ] Move click writes out of the request through a Redis Stream
- [ ] Worker that writes batches to `link_clicks` and updates the totals
- [ ] Safe reprocessing after a crash, without counting twice
- [ ] A bounded stream, with a defined policy for when it is full
- [ ] Hash IP addresses with a secret key

## Phase 4: Postgres in depth

*Learn: query plans, index cost, pooling, zero-downtime migrations.*

- [ ] Drop redundant indexes: `short_code` has three, at about 3.8 MB each per 100,000 links
- [ ] Size the connection pool from measurements, with statement and pool timeouts
- [ ] Keyset pagination for a user's links
- [ ] Partition `link_clicks` by time, with a retention policy

## Phase 5: Survive overload

*Learn: rate limiting, load shedding, failure testing.*

- [ ] Atomic per-key rate limiting in Redis, with `429` and `Retry-After`
- [ ] Reject excess work early instead of queueing it without limit
- [ ] Liveness and readiness endpoints; graceful shutdown
- [ ] Failure tests: stop Redis, slow Postgres and exhaust the pool during load

## Phase 6: See what is happening

*Learn: metrics, tracing, service-level objectives.*

- [ ] Structured logs with request IDs and no secrets
- [ ] Prometheus metrics: rate, errors, latency, pool use, cache hits, queue lag
- [ ] OpenTelemetry traces from request to database and worker
- [ ] Objectives for redirect latency and availability, with a dashboard

## Phase 7: Ship it

*Learn: containers, horizontal scaling, capacity planning.*

- [ ] Small non-root image, and Compose for the full stack
- [ ] Several workers and instances, with the total connection count planned
- [ ] Final load report: where it saturates, what limits it, and what to do next

## Out of scope for now

Microservices, Kubernetes, sharding and a frontend. None is justified until a measurement shows a
limit that the phases above cannot fix.
