# Reading the metrics

Metrics say how many and how fast. For a single request, use logs and traces, and to decide whether a problem is bad
enough to act, use the objectives: [seeing what happens](learning/07-visibility.md).

A short reference. For how Prometheus and Grafana work, and how to diagnose with them, read the
[full guide](learning/02-prometheus-and-grafana.md).

| View | Use it for | How |
| --- | --- | --- |
| Terminal | Before and after comparisons | `make loadtest` prints a breakdown per redirect; `make overload` shows failures |
| Grafana | Watching the service over time | `make metrics-up`, then <http://localhost:3001> |
| Error budget | Is the service good enough? | The two panels at the top of the dashboard |
| Alerts | What needs attention | <http://localhost:9090/alerts>; `make slo-test` checks the rules |
| Messages | The same, without having to look | <http://localhost:8081>, or [your phone](messages.md) |
| Traces | Where one request spent its time | `make tracing-up`, then <http://localhost:16686> |
| Raw | Checking that a metric exists | `curl localhost:9464/metrics` while the app runs, 9466 for the worker |

Grafana shows the development server and load tests; choose with the `app` menu. Stop it with
`make metrics-down`, which keeps the history. It needs Docker on Linux.

## What is measured

| Metric | Meaning |
| --- | --- |
| `http_request_duration_seconds` | Time per request, by method, endpoint and status |
| `http_requests_in_progress` | Requests being handled now |
| `db_operation_duration_seconds` | Time per database operation, by `operation` |
| `db_pool_connections` | Connections `in_use` and `idle` |
| `db_pool_connections_limit` | Most connections the pool will open (15) |
| `db_connections_opened_total` | Connections opened; should stop growing after startup |
| `cache_lookups_total` | Cache lookups, by `result` ([meanings](learning/03-caching.md#watching-it)) |
| `cache_operation_duration_seconds` | Time per Redis operation: `get`, `set`, `queue_click` or `rate_limit` |
| `requests_refused_total` | Work turned away, by `reason` ([why](learning/05-overload.md)) |
| `clicks_queued_total` | Clicks offered to the queue, by `result`; anything but `queued` went to Postgres |
| `clicks_written_total` | Clicks that the worker stored |
| `click_queue_length` | Clicks waiting, as reported by the worker |
| `backup_newest_timestamp_seconds`, `backups_not_sent` | Age of the newest backup, and how many still lack the copy elsewhere that they need |
| `process_cpu_seconds_total` | CPU time used; its rate is the number of cores in use |

| `operation` | What it covers |
| --- | --- |
| `acquire` | Waiting for a free connection, plus the check that it is still alive |
| `select` | Reads. The first query of a transaction also carries its `BEGIN` |
| `insert`, `update`, `delete` | Writes, including any wait for a row lock |
| `commit`, `rollback` | Ending the transaction; a commit waits for the disk |

## How to read a slow request

1. **Is CPU near 100% of one core?** Then Python is the limit. Every step looks slow, because a
   finished query still has to wait its turn on the event loop. Do less work per request, or add
   workers. Tuning Postgres will not help.
2. **Is `acquire` high?** Connections are all taken. Ask what is holding them before making the pool
   bigger: it is usually a slow step further down.
3. **Is `update` high but `select` low?** Suspect lock waits: requests are queueing for one row.
4. **Is `commit` high?** The disk is the limit. Batch the writes.

Times are measured in Python, so they include waiting for the event loop. They say how long the
request waited, not how long Postgres worked.

Averages hide slow requests; look at p99 as well. Percentiles are estimates, only as precise as the
histogram buckets in `metrics.py`.

## Worked example: the redirect after Phase 1

| Step | Spread over all links | One hot link |
| --- | --- | --- |
| acquire | 68.5 ms | 100.8 ms |
| select | 6.3 ms | 0.5 ms |
| update | 3.4 ms | **40.5 ms** |
| commit | 7.7 ms | 2.7 ms |
| everything else | 6.8 ms | 1.2 ms |
| CPU, one core | **101%** | 71% |

`acquire` is the largest in both, but it is a symptom, with two different causes:

- **Spread:** Python is out of CPU. Connections come back late because the code using them is waiting
  for its turn. A bigger pool would only move the queue.
- **One hot link:** there is CPU to spare. Every request holds a connection while it waits for the
  same row lock, so the pool runs dry. A bigger pool would only lengthen the queue for the lock.

**Correction, found later:** for spread traffic, the pool was part of the cause after all. Temporary
connections were being reopened constantly, and logging in to Postgres costs a lot of CPU. "The CPU is
full" was right, but the next question should have been "full of what?", which takes a profiler. See
[bottlenecks](bottlenecks.md#1-connections-are-reopened-constantly).

## Adding a metric

Define it in `Metrics`, and keep labels to small fixed sets: never a short code, user id or URL. Each
distinct value becomes its own time series, held in memory until the process stops.

Metrics are served on a separate local port, so the public API never exposes them. With several
containers, [each has its own port](deployment.md).
