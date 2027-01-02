# Prometheus and Grafana

How to measure a running service, find out why it is slow, and hear about problems before users do.
The examples use this project, but the method applies to any service. For a one-page summary of our
own metrics, see [metrics.md](../metrics.md).

1. [What each tool does](#1-what-each-tool-does)
2. [Installing them](#2-installing-them)
3. [The data: metrics, labels and series](#3-the-data-metrics-labels-and-series)
4. [Asking questions with PromQL](#4-asking-questions-with-promql)
5. [Integrating with an application](#5-integrating-with-an-application)
6. [Using Grafana](#6-using-grafana)
7. [Diagnosing a problem](#7-diagnosing-a-problem)
8. [Monitoring and alerts](#8-monitoring-and-alerts)
9. [When the tools themselves misbehave](#9-when-the-tools-themselves-misbehave)
10. [Before production](#10-before-production)
11. [Exercises](#11-exercises)

## 1. What each tool does

```text
 FastAPI app                  Prometheus                     Grafana
 counts and times   <-------  fetches /metrics    <-------   asks for data and
 things in memory   every 2s  and stores history   PromQL    draws the graphs
 127.0.0.1:9464               127.0.0.1:9090                 127.0.0.1:3001
```

- **The application** keeps running totals in memory and shows them as plain text at `/metrics`. It
  knows nothing about Prometheus.
- **Prometheus** is a time series database. It fetches ("scrapes") that page on a schedule, stores
  every number with a timestamp, and answers queries.
- **Grafana** stores no metrics. It sends queries to Prometheus and draws the answers.

Prometheus **pulls**; the application does not push. So a stopped Prometheus cannot slow the
application down, and a scrape that fails is itself a signal that the application is down.

### Metrics, logs and traces

| Tool | Answers | Example |
| --- | --- | --- |
| Metrics | How much, how often, how slow, since when? | p99 rose at 14:05 |
| Logs | What exactly happened in this case? | This request failed with this error |
| Traces | Where did this one request spend its time? | 40 ms of it waiting for a lock |

Metrics are cheap because they are totals: a million requests cost the same memory as ten. The price
is that individual requests are gone. Metrics tell you where to look; logs and traces tell you what
happened there.

## 2. Installing them

Nothing is installed on the system. Both run as Docker containers, from images on Docker Hub:

```sh
docker pull prom/prometheus:v3.17.0
docker pull grafana/grafana:13.4.1-slim
```

You do not have to run those yourself. `observability/compose.yaml` names the images, and Compose
downloads whatever is missing:

```sh
make metrics-up      # docker compose -f observability/compose.yaml up -d
make metrics-down    # stop and remove the containers; the stored history is kept
```

To undo everything, history included: `docker compose -f observability/compose.yaml down --volumes`.

| File in `observability/` | Purpose |
| --- | --- |
| `compose.yaml` | Which images to run, and with what settings |
| `prometheus.yaml` | What to scrape, and how often |
| `grafana/provisioning/datasources/` | Tells Grafana where Prometheus is |
| `grafana/provisioning/dashboards/` | Tells Grafana which folder holds dashboards |
| `grafana/dashboards/dot-url.json` | The dashboard itself |

Four choices in `compose.yaml` are worth understanding:

- **Pinned versions.** `latest` could change under you between two runs.
- **`network_mode: host`.** The application listens on `127.0.0.1`, meaning "this machine only".
  Inside a normal container, `127.0.0.1` is the container itself, so Prometheus could not reach the
  application. Sharing the host's network solves that, on Linux.
- **Named volumes and retention limits.** Containers are disposable, so the history lives in a
  volume, capped at 30 days or 1 GB, whichever is reached first.
- **The slim Grafana image.** It takes 838 MB instead of 1.47 GB because it has no data source plugins.
  We need one, for Prometheus, so the container installs it on the first start and keeps it in a volume.
  That first start needs the internet and can take a minute or two; later ones take seconds and work
  offline.

The configuration that connects Prometheus to the application is short:

```yaml
global:
  scrape_interval: 2s        # 15s to 60s is usual; ours is short to catch 10 second load tests

scrape_configs:
  - job_name: dot-url
    static_configs:
      - targets: ["127.0.0.1:9464"]
        labels: {app: development}   # added to every metric from this target
```

Check that it works at <http://localhost:9090/targets>. Each target should be `UP`. The `loadtest`
target is `DOWN` unless a load test is running, and that is normal.

## 3. The data: metrics, labels and series

Run the application, then `curl localhost:9464/metrics`. After five requests for a missing link:

```text
# HELP http_request_duration_seconds Time to handle a request, by endpoint
# TYPE http_request_duration_seconds histogram
http_request_duration_seconds_bucket{endpoint="redirect",le="0.0025",method="GET",status="404"} 0.0
http_request_duration_seconds_bucket{endpoint="redirect",le="0.005",method="GET",status="404"} 4.0
http_request_duration_seconds_bucket{endpoint="redirect",le="0.05",method="GET",status="404"} 5.0
http_request_duration_seconds_count{endpoint="redirect",method="GET",status="404"} 5.0
http_request_duration_seconds_sum{endpoint="redirect",method="GET",status="404"} 0.0493
```

(Some buckets are left out.) A line is a **name**, some **labels** in braces, and a **value**. Each
distinct combination of name and labels is one **time series**, stored separately.

### The metric types

| Type | Behaviour | Example here | How to query it |
| --- | --- | --- | --- |
| Counter | Only goes up; back to 0 on restart | `process_cpu_seconds_total` | Always through `rate()` |
| Gauge | Goes up and down | `db_pool_connections` | Directly |
| Histogram | Counts values into size ranges | `http_request_duration_seconds` | `rate()`, then an average or a percentile |

There is also a Summary, which calculates percentiles inside the application. They cannot be
combined across processes, so prefer histograms.

### How a histogram works

It never stores individual times. It keeps three kinds of counter:

- `_bucket{le="0.005"}`: how many requests took 5 ms **or less** (`le` is "less than or equal")
- `_count`: how many requests there were
- `_sum`: their total time

Buckets are cumulative. Above, 4 requests took at most 5 ms and all 5 took at most 50 ms, so exactly
one took between the two. That is all Prometheus knows: a percentile is **estimated** by assuming that
values are spread evenly inside a bucket. Put bucket limits near the values you care about.

The average is `0.0493 / 5`, or 9.9 ms, although four of the five took under 5 ms. One slow first
request doubled it. This is why averages are not enough.

### Cardinality: the one way to break Prometheus

Every combination of label values is its own series, held in memory by both sides. For one histogram:

```text
5 endpoints x 4 statuses x 17 lines per histogram =         340 series   fine
100,000 short codes      x 17 lines per histogram =   1,700,000 series   trouble
```

**Labels must come from small, fixed sets.** Never a short code, user id, email, IP address or raw
URL. That is why our middleware labels requests with the endpoint's name, `redirect`, and not its
path. It also calls every unknown path `unmatched`; otherwise a bot trying random URLs could fill the
memory. Details about a single request belong in logs.

## 4. Asking questions with PromQL

Try these at <http://localhost:9090/query>, on the Graph tab, while `make loadtest` runs.

### Selecting

```promql
db_pool_connections
```

```promql
db_pool_connections{app="loadtest", state="in_use"}
```

Matchers are `=`, `!=`, `=~` (regular expression) and `!~`.

### `rate()`: turning a counter into a speed

A raw counter is rarely useful: "48,210 requests since the last restart". `rate()` gives the average
increase per second over a window, and copes with restarts:

```promql
rate(http_request_duration_seconds_count[1m])
```

The window, `[1m]`, needs at least two scrapes inside it and preferably four or more. Longer windows
are smoother and slower to react. In Grafana use `[$__rate_interval]`, which picks a safe window.

### Combining series

`rate()` returns one result per label combination. Aggregate to get the view you want:

```promql
sum by (endpoint, status) (rate(http_request_duration_seconds_count[1m]))
```

Always `rate()` first, then `sum()`. The other way round, one process restarting would look like a
drop in the total and corrupt the rate.

### Averages

Time spent, divided by the number of operations:

```promql
sum by (operation) (rate(db_operation_duration_seconds_sum[1m]))
/
sum by (operation) (rate(db_operation_duration_seconds_count[1m]))
```

### Percentiles

```promql
histogram_quantile(0.99, sum by (le) (rate(http_request_duration_seconds_bucket[1m])))
```

p99 is the time that 99% of requests beat. Keep `le` in the `by (...)`, because the calculation needs
the buckets. To split it, add labels next to it: `sum by (le, endpoint)`.

Never average percentiles from several processes: the result has no meaning. Sum the buckets and
calculate the percentile once, as above.

### Shares and saturation

The share of requests that failed on our side (no result means no traffic; 0 means no failures):

```promql
(sum(rate(http_request_duration_seconds_count{status=~"5.."}[1m])) or vector(0))
/
sum(rate(http_request_duration_seconds_count[1m]))
```

How full the connection pool is, where 1 is completely full:

```promql
sum by (app) (db_pool_connections{state="in_use"}) / sum by (app) (db_pool_connections_limit)
```

CPU cores in use:

```promql
rate(process_cpu_seconds_total[1m])
```

Database operations per request, which reveals a request that runs too many queries:

```promql
sum(rate(db_operation_duration_seconds_count{operation="select"}[1m]))
/
sum(rate(http_request_duration_seconds_count[1m]))
```

### Common mistakes

| Mistake | What happens | Instead |
| --- | --- | --- |
| Graphing a counter directly | A line that only climbs | `rate()` |
| `rate()` on a gauge | Nonsense | Use the gauge itself, or `deriv()` |
| `rate(sum(...))` | An error, or wrong after a restart | `sum(rate(...))` |
| Window shorter than two scrapes | Empty graph | A longer window |
| Dropping `le` before `histogram_quantile` | No result | Keep `le` in `by (...)` |
| Trusting p99 on little traffic | Jumps around | A longer window; check the request rate too |

## 5. Integrating with an application

### How it is wired here

| Step | File |
| --- | --- |
| Define every metric in one place | `src/infrastructure/observability/metrics.py` |
| Time each HTTP request | `src/presentation/middleware/metrics.py` |
| Time each query and count connections | `src/infrastructure/observability/database.py` |
| Time waiting for a connection, and commits | `src/infrastructure/database/unit_of_work.py` |
| Serve `/metrics` on its own port | `src/infrastructure/observability/server.py` |
| Connect it all | `src/container.py`, `src/main.py` |

Four ideas are worth taking to other projects:

1. **Instrument the edges, not the business code.** The middleware sees every request, and SQLAlchemy's
   `before_cursor_execute` and `after_cursor_execute` events see every query. No use case mentions
   metrics, and new endpoints are measured automatically.
2. **Measure waiting separately from working.** "The database took 75 ms" is misleading if 68 ms of it
   was the queue for a connection. That is why `acquire` is its own operation.
3. **Read gauges at scrape time.** `set_function(pool.checkedout)` asks the pool when Prometheus asks us,
   so the number cannot drift the way a hand-kept count can.
4. **Serve metrics privately.** They reveal traffic, errors and internals, so they have their own port,
   bound to this machine only.

### The smallest possible version

For another project, this is enough to start:

```python
from prometheus_client import Counter, Histogram, start_http_server

ORDERS = Counter("orders_total", "Orders placed", ["payment_method"])
CHARGE_TIME = Histogram("charge_duration_seconds", "Time to charge a card")

start_http_server(9464, addr="127.0.0.1")

with CHARGE_TIME.time():
    charge_card()
ORDERS.labels("card").inc()
```

### Adding a metric: a cache, as an example

1. **Start from a question.** "How often does the cache save us a query?" If you cannot name the
   question, you do not need the metric.
2. **Choose the type.** Counting events: a counter. Something that rises and falls: a gauge. A duration
   or size: a histogram.
3. **Choose the labels**, and list every value they can take: `result` is `hit`, `miss` or `error`.
4. **Name it** with the unit: `_seconds`, `_bytes`, and `_total` for counters. Use base units, so
   seconds and not milliseconds.
5. **Define it** in `Metrics`:

   ```python
   self.cache_lookups = Counter(
       "cache_lookups_total", "Cache lookups, by result", ["result"], registry=self.registry
   )
   ```

6. **Record it** in the infrastructure code: `metrics.cache_lookups.labels("hit").inc()`.
7. **Test it** with `metrics.registry.get_sample_value(...)`, as `test_database_metrics.py` does.
8. **Graph it**, and check that the graph answers the question from step 1.

## 6. Using Grafana

Open <http://localhost:3001>. No login is needed, and the dot-url dashboard is the home page.

- **Time range** (top right): start with 15 minutes. Drag across a graph to zoom in on a moment.
- **`app` menu** (top left): the development server, load tests, or both.
- **Hover** to read exact values. **Click a name in the legend** to show only that line.
- **The "i" beside a panel's title** says what it means.

| Panel | Healthy | Worrying |
| --- | --- | --- |
| Requests per second | Follows your traffic | Sudden drop, or a new status such as 500 |
| Request time | Flat; p99 within a few times p50 | p99 pulling away from p50 |
| Average time per operation | Flat, low | One line climbing alone |
| p99 per operation | Flat | Spikes that the average hides |
| Operations per second | A steady multiple of requests | Rising faster than requests |
| Database connections | Well below `limit` | `in_use` flat against `limit` |
| Requests in progress | Low and steady | Climbing while traffic is steady |
| CPU cores used | Below about 70% of a core | Flat at about 100% |

### Changing the dashboard

The dashboard is a file in the repository, so changes are reviewed and nobody's graphs get lost. That
is why the browser is view-only. To change it:

1. For a small change, edit `observability/grafana/dashboards/dot-url.json`. Grafana reloads it by
   itself within moments. Each panel's query is its `expr`.
2. For a larger one, set `GF_AUTH_ANONYMOUS_ORG_ROLE: Editor` in `compose.yaml` and run
   `make metrics-up`. Build the panel in the browser, export the dashboard as JSON, replace the file,
   and set the role back to `Viewer`.

### Building a useful dashboard

- Put what users feel at the top (traffic, errors, latency) and causes below (database, CPU).
- One question per panel, with the unit set. Eight panels that get read beat forty that do not.
- Show the limit next to the usage. "12 connections" means nothing without "of 15".

## 7. Diagnosing a problem

### Two checklists

**RED**, for anything that serves requests, tells you whether users are affected:
**R**ate, **E**rrors, **D**uration.

**USE**, for anything with a capacity (CPU, pool, disk), tells you why:
**U**tilisation, **S**aturation (is work queueing for it?), **E**rrors.

### The method

1. **Confirm it.** Look at RED. Is it all endpoints or one? All requests or only p99?
2. **Find when it started.** Zoom to the moment. What changed: a deploy, traffic, a job?
3. **Split the time.** Which database operation grew? If none did, the time is in Python.
4. **Look for what is full.** CPU near one core? `in_use` at the limit?
5. **Separate cause from symptom.** Things that queue make everything behind them look slow. Follow the
   queue to what is holding it up.
6. **Predict, then change one thing.** "If I am right, removing X lowers `update` and leaves `select`
   alone." If that does not happen, the theory was wrong, even if things got faster.
7. **Measure again** under the same conditions.

### What the patterns mean

| What you see | Likely cause | Confirm with | Not the fix |
| --- | --- | --- | --- |
| CPU at 100% of a core, everything slower | Python is the limit | Every operation grew, even trivial ones | Tuning SQL, a bigger pool |
| `acquire` high, pool full, CPU low | Something holds connections too long | The next slowest operation | A bigger pool |
| `update` high, `select` low | Waiting for a row lock | `pg_stat_activity`, below | An index |
| `select` high, CPU low | Slow query or missing index | `EXPLAIN (ANALYZE, BUFFERS)` | More workers |
| `commit` high | Disk is slow or overloaded | Commits per second | A cache for reads |
| Selects per request rising | One query per item in a loop | The code of that endpoint | A faster database |
| p50 fine, p99 bad | Some requests queue: locks, cold cache, pauses | p99 per operation | Improving the average |
| Requests in progress climbing | Arrivals are outpacing completions | CPU and pool | Longer timeouts |
| Rate falls, errors do not rise | Requests are not arriving, or are stuck | Requests in progress, `up` | |

When metrics point at Postgres, ask Postgres who is waiting for whom:

```sql
SELECT pid, wait_event_type, wait_event, pg_blocking_pids(pid) AS blocked_by, left(query, 60)
FROM pg_stat_activity
WHERE state <> 'idle' AND pid <> pg_backend_pid();
```

`wait_event_type = 'Lock'` means that it is waiting for another transaction, named in `blocked_by`.

### Worked example: one table, two different problems

`make loadtest` gave these averages per redirect after Phase 1:

| Step | Spread over all links | One hot link |
| --- | --- | --- |
| acquire | 68.5 ms | 100.8 ms |
| select | 6.3 ms | 0.5 ms |
| update | 3.4 ms | 40.5 ms |
| commit | 7.7 ms | 2.7 ms |
| CPU, one core | 101% | 71% |

**First impression:** `acquire` is 70% of the time in both, so the pool is too small. Make it bigger.

**Applying the method:** the pool is full, but what is holding the connections?

- *Spread:* CPU is at its limit. A finished query waits for Python to get round to it, and its
  connection waits too. A larger pool gives the same busy core more to juggle.
- *Hot link:* CPU is available, and `select` is fast, so Postgres is healthy. Only `update` is slow:
  every request wants the same row lock. A larger pool lengthens the queue for that lock.

One symptom, two causes, and the obvious fix helps neither. The real ones are less work per request
(or more workers), and taking the click update out of the request.

**Predictions to test:** caching the lookup should lower CPU per request for spread traffic and barely
change the hot link. Moving clicks out of the request should remove `update` from the hot link.

**What happened:** the first prediction was wrong. The cache made spread traffic slower, for reasons
explained in [the caching lesson](03-caching.md). Writing predictions down is what makes this visible.

**Correction, found later:** for spread traffic, the pool was part of the cause after all. Temporary
connections were being reopened constantly, and logging in to Postgres costs a lot of CPU. "The CPU is
full" was right, but the next question should have been "full of what?", which takes a profiler. See
[bottlenecks](../bottlenecks.md#1-connections-are-reopened-constantly).

### Traps

- **Durations are recorded when a request ends.** One that is stuck does not appear in the latency graph
  at all. Watch requests in progress as well.
- **Time waiting is not time working.** We measure in Python, so a "slow" query may be a fast query whose
  answer waited for the event loop. Check CPU before blaming Postgres.
- **A slow server hides its own problem.** `wrk` waits for each answer before asking again, so when the
  server slows down, it is also asked less. Real users do not wait politely.
- **Two lines moving together** does not say which one caused the other.

## 8. Monitoring and alerts

Diagnosis is when you look. Monitoring is when the system tells you. Prometheus evaluates **alert
rules** and passes firing alerts to a separate program, Alertmanager, which sends the emails or
messages. **Neither is set up in this project yet**: it belongs with the objectives in Phase 6. This is
what a rules file would look like:

```yaml
groups:
  - name: dot-url
    rules:
      - alert: ApplicationDown
        expr: up{app="development"} == 0
        for: 1m
        annotations:
          summary: Prometheus cannot reach the application

      - alert: HighErrorRate
        expr: |
          sum(rate(http_request_duration_seconds_count{status=~"5.."}[5m]))
            / sum(rate(http_request_duration_seconds_count[5m])) > 0.01
        for: 5m
        annotations:
          summary: More than 1% of requests are failing

      - alert: SlowRedirects
        expr: |
          histogram_quantile(0.99, sum by (le) (
            rate(http_request_duration_seconds_bucket{endpoint="redirect"}[5m]))) > 0.25
        for: 10m
        annotations:
          summary: The slowest 1% of redirects take more than 250 ms

      - alert: ConnectionPoolFull
        expr: |
          sum by (app) (db_pool_connections{state="in_use"})
            / sum by (app) (db_pool_connections_limit) > 0.9
        for: 5m
        annotations:
          summary: Requests are about to queue for database connections
```

`for` means that the condition must hold that long, so a brief spike wakes nobody. To enable the rules,
mount the file into the Prometheus container and name it under `rule_files:` in `prometheus.yaml`.
Firing alerts then show at <http://localhost:9090/alerts>.

### Good alerts

- **Alert on what users feel** (errors, slow responses, down), not on every cause. High CPU with fast
  responses is a machine earning its keep.
- **Every alert needs an action.** If the response is "ignore it", delete it. People stop reading noisy
  alerts, including the one that matters.
- **Early warnings** such as a filling disk or pool are useful, but as a message and not a phone call at
  night.

### Objectives

"Is 200 ms good?" has no answer until you choose one. A **service level objective** is that choice, such
as "99.9% of redirects succeed, and 99% take under 100 ms, over 30 days". The 0.1% you allow to fail is
the **error budget**, about 43 minutes of full outage in 30 days. While there is budget left, take
risks and ship; when it is gone, work on reliability.

## 9. When the tools themselves misbehave

| Symptom | Check |
| --- | --- |
| `make metrics-up` fails while pulling | Docker Hub or the network; run it again, finished layers are kept |
| Target is `DOWN` | Is the application running? Does `curl localhost:9464/metrics` answer? |
| "Address already in use" at startup | Another copy of the application has port 9464; set `METRICS_PORT` |
| Target `UP`, graph empty | Was there traffic? Is the time range right? Is the `rate()` window long enough? |
| Metric missing | Labelled series first appear when that label value is first used |
| Grafana does not open | `docker logs dot-url-metrics-grafana-1`. On the first start it may still be downloading its plugin. Is port 3001 taken? |
| Panel shows an error | Run its query at <http://localhost:9090/query>: this separates Grafana from PromQL |

After changing `prometheus.yaml`, restart it:
`docker compose -f observability/compose.yaml restart prometheus`.

## 10. Before production

- **Several workers.** Each process has its own totals. Behind one port, each scrape would reach a random
  worker and the counters would appear to jump up and down. Give each worker its own port and target, or
  use the client library's multiprocess mode. Until Phase 7 we run one worker.
- **Access.** Keep `/metrics`, Prometheus and Grafana on a private network. Our Grafana has no login,
  which is only acceptable because it listens on this machine alone.
- **Scrape interval.** Use 15 seconds or more. Ours is 2 only for the sake of short load tests.
- **Watch the watcher.** If Prometheus is down, no alert fires. Something outside it must check.
- **Postgres and Redis** have ready-made exporters, which publish their own metrics to Prometheus in the
  same way. Ours only show the database as the application experiences it.

## 11. Exercises

Run `make metrics-up` first.

1. **Read a histogram.** Start the application, request a missing link ten times, and work out the
   average time from `curl localhost:9464/metrics` by hand.
   *Answer: `_sum` divided by `_count` for `status="404"`.*

2. **Find the limit.** Graph CPU and pool usage while `make loadtest` runs. The first ten seconds are
   spread traffic, the next ten the hot link. What differs?
   *Answer: the pool is full in both, but only spread traffic uses the whole CPU core.*

3. **Watch an invisible problem.** Create a link. In `psql`, run
   `BEGIN; UPDATE short_links SET click_count = click_count WHERE short_code = 'yourcode';` and leave it
   open. Request the link: it hangs. What do latency, requests in progress and `in_use` show? Then run
   the `pg_stat_activity` query from section 7, and finally `ROLLBACK;`.
   *Answer: latency shows nothing until the request ends. Requests in progress and `in_use` both read 1.
   `pg_stat_activity` shows a `Lock` wait and who is blocking. After the rollback, a single very slow
   `update` appears.*

4. **Test the obvious fix.** Raise `CONNECTIONS` in `connection.py` to 30 and run `make loadtest`. Write
   down your prediction first. Then put it back.
   *Measured for the hot link: `acquire` fell from 101 to 54 ms, but `update` rose from 41 to 83 ms, and
   throughput stayed at about 330 requests per second. The queue moved from the pool to the row lock; it
   did not shrink.*

5. **Write a query.** What share of redirects took under 100 ms in the last five minutes?
   *Answer: the matching bucket divided by the count.*

   ```promql
   sum(rate(http_request_duration_seconds_bucket{endpoint="redirect", le="0.1"}[5m]))
   /
   sum(rate(http_request_duration_seconds_count{endpoint="redirect"}[5m]))
   ```

## Further reading

- [Prometheus documentation](https://prometheus.io/docs/), above all the pages on histograms, naming and
  instrumentation
- [Grafana documentation](https://grafana.com/docs/grafana/latest/)
- [Google's SRE books](https://sre.google/books/), free online, for objectives and alerting
