# Caching: the optimisation that made things slower

Redis is fast and Postgres is the slow part, so putting a cache in front of it must help. We built it
carefully, measured it, and redirects got **slower**. This is why, and why the cache stays.

## The result

Requests per second, two runs each, in the order old, new, new, old:

| Workload | Before | With cache | Cache hits |
| --- | --- | --- | --- |
| Spread over 99,000 links | 513, 513 | 347, 352 | 2% |
| 1,000 popular links | 492, 499 | 399, 461 | 75%, 78% |
| One hot link | 285, 315 | 310, 361 | 99% |

Spread traffic lost about a third. The other differences are close to the normal variation between runs,
so all we can say is that the cache did not clearly help.

## Why

The metrics showed the CPU at 100% of a core, so CPU is what a request must save. This is what each step
costs our Python process, not counting time spent waiting:

| Step | CPU |
| --- | --- |
| Look up a link in Redis | 52 µs |
| Store a link in Redis | 57 µs |
| Look up a link in Postgres, with its transaction | 550 µs |
| Count a click, with its transaction | 930 µs |
| **Before:** read and count in one transaction | **1,149 µs** |

Now add up a redirect:

- **Hit:** 52 + 930 = 982 µs. Only 15% less, because the click still has to be written.
- **Miss:** 52 + 550 + 57 + 930 = 1,589 µs. 38% *more*: the read and the click used to share one
  transaction, and now each has its own.

The lookup became ten times cheaper, but it was never the expensive part. That is **Amdahl's law**: speeding
up one part cannot save more than that part cost. And a cache that mostly misses is pure extra work.

Later we found another cost, hidden inside "with its transaction": the pool keeps
[reopening connections](../bottlenecks.md#1-connections-are-reopened-constantly), and a miss, with two
transactions, uses the pool twice.

## Why keep it?

Removing the click write from the request, as an experiment, gives:

| Workload | Before | Cache, no click write |
| --- | --- | --- |
| Spread | 513 | 668 |
| 1,000 popular links | about 495 | 2,463 |
| One hot link | about 300 | 3,024 |

With the click gone, a cache hit does not touch Postgres at all. That is the best Phase 3 could reach;
its queue costs something too. The two changes only pay off together, and
[with the queue](04-click-pipeline.md) they did: 613, 1,896 and 2,203.

## How it works

`LinkLookup` implements **cache-aside**: ask Redis; if it does not know, ask Postgres and store the answer.
Each detail prevents a specific problem.

### Entries expire, but expiry is checked on every request

An entry lives for 5 minutes. Its link may expire sooner, so the expiry date is stored too and checked each
time. The lifetime only limits how long a change made elsewhere stays unnoticed.

Nothing in the API edits or deactivates links yet. When something does, it must also update the cache;
otherwise a deactivated link keeps working for up to 5 minutes.

### Missing links are remembered too

Without that, requests for codes that do not exist would always reach Postgres, which makes for an easy
attack. They are kept for 30 seconds only. Codes that cannot exist, because of their length or characters,
are rejected before Redis or Postgres is asked.

This creates a race:

| Time | Request | Creating the link |
| --- | --- | --- |
| 1 | looks for `abc`, not found | |
| 2 | | saves `abc`, caches it |
| 3 | caches "`abc` is missing" | |

The new link would be broken for 30 seconds. So "missing" is written with Redis's `NX` option, which never
replaces an existing entry, while a found link always does.

### One query for many simultaneous misses

When the entry of a popular link expires, every request in progress misses at the same moment, and all of
them ask Postgres. This is a **cache stampede**. In `LinkLookup`, the first one starts the query and the
others wait for its result. The query is shielded, so if the first client disconnects, the others still get
their answer. With several workers there would be one query per worker, which is still few.

### Redis may fail

The cache is optional, so its failures must not become ours:

- **Timeouts** of 250 ms. A server that is down refuses quickly; one that is frozen never answers, and
  that is the more dangerous of the two.
- **No retries.** Postgres is the retry.
- **A circuit breaker.** After 5 failures in a row we stop asking Redis, and one request every 2 seconds
  checks whether it is back. Otherwise every redirect would wait for its own timeout.

Tested by freezing Redis for 4 seconds under load: 4,605 requests, no failures and no lost clicks. During
the freeze 44 requests waited for a timeout, and 1,708 skipped Redis.

### Memory is bounded

Expiry alone is not a limit: many different codes can arrive within 30 seconds. Run Redis with `maxmemory`
and the `volatile-lru` policy, so that it drops the least recently used links when full, but never the
[click queue](04-click-pipeline.md), which does not expire. The load test does this. Without a policy, a full Redis refuses writes.

## Watching it

`cache_lookups_total` counts every lookup by `result`:

| Result | Meaning |
| --- | --- |
| `hit` | Redis knew the link |
| `hit_missing` | Redis knew that there is no such link; a sudden rise suggests someone is guessing codes |
| `miss` | Postgres was asked |
| `error` | Redis failed or took too long |
| `skipped` | The circuit breaker is open |

The hit rate is the number to know:

```promql
sum(rate(cache_lookups_total{result=~"hit|hit_missing"}[1m])) / sum(rate(cache_lookups_total[1m]))
```

## What to take away

1. **Measure before optimising, and again after.** The reasoning was sound, and wrong.
2. **Find the resource that has run out.** Here it was Python's CPU, not Postgres.
3. **Know your hit rate before building a cache.** It depends on traffic. Our first workload picked from
   100,000 links at random, which no cache can help, so we added one with popular links.
4. **A cache is a second copy of the truth.** Most of the code is not about speed, but about that copy being
   old, missing or unreachable.

## Check yourself

1. A hit costs 982 µs and a miss 1,589 µs, against 1,149 µs without a cache. At what hit rate does the
   cache break even?
   *(1,589 - 607h = 1,149, so h is about 72%. We measured 75% to 78%, and saw hardly any difference.)*
2. Why not store the click count in the same cache entry?
   *(It changes with every request, so the entry would be rewritten each time, and losing Redis would lose
   clicks. A cache may be lost; a count may not.)*
