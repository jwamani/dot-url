# Seeing what happens: logs, traces and objectives

Metrics said *that* something was slow. They could not say *which* request, or *why that one*. Three more tools
answer that, and each answers a different question.

| Tool | Question | Example |
| --- | --- | --- |
| Metrics | How many, how fast? | 1% of redirects fail |
| Logs | What happened to this one? | Request `6636a3…` got a `503` after 3 s |
| Traces | Where did its time go? | 0.4 ms waiting for a connection, 0.7 ms reading |
| Objectives | Is that bad enough to act? | A month's allowance will be gone in two days |

## Logs you can search

In production, each line is one JSON object, so that a program can filter on `status` or `request_id`:

```json
{"time": "2026-12-31T23:09:56.947+00:00", "level": "warning", "message": "Slow request",
 "request_id": "6636a3446fb2491697a2ba761cf7d121", "endpoint": "redirect", "status": 503, "seconds": 3.003}
```

(One line in reality.) Every answer carries the same id in its `X-Request-ID` header. If someone reports a problem
with that id, one search finds everything:

```sh
docker compose -f deploy/compose.yaml logs --no-log-prefix api | grep 6636a3446fb2491697a2ba761cf7d121
```

Decisions behind it:

- **Normal requests are not logged.** At 2,000 per second that is a lot of lines saying "fine", and a record of who
  visited what. Metrics count them. We log failures, and requests slower than a second.
- **Refusals are not logged either,** unless slow. During a flood they would be thousands per second.
- **We make the id ourselves.** One sent by a visitor could be a copy of someone else's.
- **The name of the endpoint is logged, not the path,** because the path contains the code of someone's link.
- **Errors do not show the values of a query.** SQLAlchemy prints them by default: email addresses and password
  hashes ([before and after](../before-and-after.md#12-passwords-in-the-log)).

## Traces: one request, step by step

This is a real visit to a link that was not cached:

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

The visitor left after 3.1 ms, and the click was stored later, by another program. Both are in one trace because the
queued click carries the trace's id with it.

Try it with `make tracing-up`, visit some links, and open <http://localhost:16686>. `make stack-up` turns it off again.

- **Only some requests are traced:** 1% by default (`TRACES_SHARE`), 10% with `make tracing-up`. Tracing all of them
  cost about 35% of our throughput.
- **We choose which.** Tools like this usually obey a `traceparent` header. Visitors could then make us trace
  everything, so we ignore theirs.
- **Losing traces is fine.** They are sent in the background, and dropped if the viewer is away.

## Objectives: how good is good enough?

"Always works, always fast" cannot be reached, and does not help you decide anything. So we promise something
measurable, over 30 days:

| Objective | Promise | May go wrong |
| --- | --- | --- |
| Availability | 99.9% of requests get no server error (`5xx`) | 1 in 1,000, or 43 minutes of full outage |
| Speed | 99% of redirects take less than 100 ms | 1 in 100 |

What may go wrong is the **error budget**. While some is left, take risks and build things. When it is used up, make
the service reliable first. Our refusals under load (`503`) count as failures, because to a visitor they are.

### Alerts that are worth waking up for

An alert for each error is ignored after a week. Ours look at how *fast* the budget is being used:

| Alert | Speed | At this speed, the month's budget lasts | Look at it |
| --- | --- | --- | --- |
| `…BudgetBurnsFast` | 14.4 times too fast, over 1 hour | 2 days | Now |
| `…BudgetBurnsSlowly` | 6 times too fast, over 6 hours | 5 days | Today |

Each also checks a short period (5 or 30 minutes), so that it stops soon after the problem does. Two more watch what
the objectives cannot see: `ClicksAreNotStored` and `ClickQueueGrows`. Redirects work perfectly while the counts stop.

The rules are in `observability/rules.yaml`. An alert that never fires looks the same as one that is broken, so
`make slo-test` feeds them invented failures and checks which ones fire.

### What this does not tell you

- **Failures before our code are invisible.** If the proxy or the whole machine is down, nobody counts the failed
  requests. Only a check from *another* machine can see that.
- **Nobody is called yet.** Prometheus shows alerts at <http://localhost:9090/alerts>. Sending them to a phone needs
  Alertmanager and somewhere to send to.
- **A quiet service jumps.** With 100 visits in a day, a single failure is 1%.
- **History is needed.** The 30-day numbers mean little until there are 30 days of them.

## What it found on its first day

We froze Postgres, only to see a slow request appear in the log. The request never came back at all. The load test of
Phase 5 had missed it, because it looked at the typical request, and only the first few were stuck. The reason was a
wait without a limit inside the database driver ([the whole story](../before-and-after.md#7-frozen-database)).

Two lessons: look at the worst request and not only the typical one, and break things again after you "fixed" them.

## Check yourself

1. A user says "it was slow at about three o'clock". What do you ask for?
   *(The `X-Request-ID`. If it took more than a second, it is in the log.)*
2. Why does the worker's step not count towards the 3.1 ms?
   *(Nobody waited for it. That is the point of the queue.)*
3. Availability was 99.95% this month, and a risky change is ready. Release it?
   *(Yes. Half of the budget is left, and that is what it is for.)*
4. Why not promise 100%?
   *(Every change is a risk, so the only way to try is to stop changing anything. Visitors would not even notice: their
   own connection fails more often than that.)*
