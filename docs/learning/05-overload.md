# Overload: why saying no keeps a service alive

Every service has a limit. What matters is what happens beyond it: does it keep doing what it can, or does it
do less and less while everyone waits? Ours did the second.

## Before and after

One process. Clients wait a second after a refusal, as `Retry-After` asks. Run it with `make overload`.

| Scenario | Good answers per second | Typical wait |
| --- | --- | --- |
| Popular links, 50 connections | 2,124 → 2,108 | 23 → 23 ms |
| Popular links, 1,000 connections | 1,404 → **1,983** | 217 → **47 ms** |
| New links, 1,000 connections | 396 → 471 | 1,865 → **26 ms** |
| Popular links during a signup flood | 336 → **737** | 60 → 26 ms |
| Popular links while Postgres is frozen | 1,221 → 2,234 | 10 → 8 ms |
| New links while Postgres is frozen | 0 → 0 | no answer → **refused after 1 s** (see the correction) |

"Typical wait" includes refusals, which are quick. The waits inside the application stayed under 100 ms for 99%
of answered redirects.

## The failure that surprised us

With 1,000 connections, the log said "Redis is unavailable" 101 times. Redis was fine. Our own pool had 50
connections, and requests waiting for one longer than 250 ms counted as Redis failures. So the circuit breaker
stopped using Redis, and all traffic went to Postgres, which is slower, which made the overload worse.

A protection made for one problem caused another. It only showed under load.

## Refuse early

At 2,000 requests per second, 100 requests in progress each wait 100 / 2,000 = 50 ms. With 1,000 they wait
500 ms. The number of answers per second is the same: only the waiting grows. This is **Little's law**:

> requests in progress = requests per second × time each one takes

So `LoadSheddingMiddleware` lets 100 in and answers the rest with `503` at once. Those who get in are served
quickly, and the others know immediately that they should try again later.

## Bulkheads: one leak must not sink the ship

If Postgres freezes, every request that needs it waits. Soon all 100 places are taken by waiting requests, and
cached links, which do not need Postgres at all, are refused too.

A `Bulkhead` gives each slow resource its own small, bounded line:

| Resource | At the same time | May wait | For at most |
| --- | --- | --- | --- |
| Postgres | 15 | 35 | 1 s |
| Password hashing | 1 | 8 | 2 s |

Postgres can take at most 50 of the 100 places, so half always remain for cached links.

Hashing used to run 4 at a time. One hash keeps several cores busy, so during a signup flood they took the CPU
from the redirects. With 1 instead of 2, redirects rose from 428 to 784 per second, and signups fell only from
22 to 17.

## Time limits, twice

- **Postgres stops a query after 2 seconds** (`statement_timeout`). That also ends the work, and the connection
  stays usable.
- **We stop waiting after 2.5 seconds** (`command_timeout`), in case Postgres is too stuck to do that. The
  connection may never answer again, so it is thrown away.

The worker gets 30 seconds, because nobody is waiting for it.

## Rate limits: fairness

The limits above protect the service from everyone together. Rate limits stop one person from using it all:

| What | Counted by | Limit |
| --- | --- | --- |
| Signups | Address | 10 per hour |
| Calls with an API key | User | 120 per minute |

Counting "requests in this minute" has a flaw: someone can send 120 at 11:59:59 and 120 more at 12:00:00. We
store **one time** per visitor instead: when their allowance will be full again. Each request moves it forward by
one step, and moving it too far is refused. This is known as GCRA, and behaves like a bucket that refills
steadily.

- **Atomic.** Reading and then writing would let simultaneous requests share the last place, the same mistake as
  the [lost clicks](01-lost-updates.md). Redis runs the whole script without interruption.
- **IPv6.** One customer usually has 2^64 addresses, so we count the network (`/64`), not the address.
- **If Redis is down, everyone is let through.** Refusing everyone would turn a Redis problem into an outage. The
  bulkheads still protect us.
- **Redirects are not limited.** A cached one is cheap, and a whole office or mobile network can share an address.

## `429` or `503`?

- `429 Too Many Requests`: **you** asked too much.
- `503 Service Unavailable`: **we** are too busy. It is not your fault.

Both have a `Retry-After` header, so that good clients know when to return.

## Correction: some requests still hung

"Refused after 1 s" was true for the *typical* request, which waited in line. The first few held a connection, and kept
hanging: the database driver waits without a limit when it closes a connection to a frozen server. We found that in
Phase 6, and now the slowest answer takes about 3 seconds ([before and after](../before-and-after.md#7-frozen-database)).
The typical wait had hidden it.

## What this does not solve

Refusing is cheap, not free. Clients that ignore `Retry-After` and ask again at once got refused 26,284 times per
second, and good answers fell to 579 per second. That is an attack, and it has to be stopped **before** our
process: by a firewall, or by a service such as Cloudflare in front of the server.

## Check yourself

1. Why not simply allow 1,000 requests in progress?
   *(There would be no more answers per second, and each would take ten times as long.)*
2. Why does `/health` skip the limit?
   *(A busy process is not a broken one. Marking it unhealthy would shift its load to the others, and then they
   would be next.)*
3. The click queue is full and Postgres does not answer. What happens to a visitor with a cached link?
   *(They are redirected, and we lose the click, with a warning in the log. Visitors matter more than counts.)*
