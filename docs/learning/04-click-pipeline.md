# The click pipeline: counting without waiting

One popular link could take about 300 clicks per second, whatever hardware we gave it. Now it takes 2,200 with
one process and 5,700 with four. The database did not get faster. We ask it less often.

## The problem

An `UPDATE` locks its row until the commit. Each click held that lock for about 3.3 ms, and only one can hold
it at a time:

> most clicks per second on one link = 1 ÷ time the lock is held ≈ 300

The number of processes is not in that formula, so more of them only made the queue longer.

## The design

```text
redirect ──▶ Redis Stream ──▶ worker ──▶ Postgres
 42 µs       clicks:v1        up to 500 clicks in one transaction
```

The redirect adds the click to a queue and answers. A separate process, `python -m src.worker`, takes up to
500 clicks at a time, inserts them into `link_clicks`, and adds them to the totals. 500 clicks on one link
used to take its lock 500 times. Now they take it once.

## The result

Two runs each, one application process:

| Workload | Before | After |
| --- | --- | --- |
| Spread | 386, 361 req/s | 613, 615 req/s |
| 1,000 popular links | 675, 647 req/s | 1,896, 1,858 req/s |
| One hot link | 323, 332 req/s | 2,203, 2,169 req/s |

The hot link, by number of processes:

| Processes | Before | After |
| --- | --- | --- |
| 1 | 306 req/s | 2,208 req/s |
| 2 | 282 req/s | 3,732 req/s |
| 4 | 323 req/s | 5,694 req/s |

The limit is now CPU, which more processes can add to. The totals were complete within 0.2 seconds of the end
of each run.

## At least once, counted once

The worker does two things that cannot be done in one step: commit to Postgres, and tell Redis that the
clicks are done. It can die in between. The order decides what happens then:

| Order | After a crash in between |
| --- | --- |
| Tell Redis, then commit | The clicks are **lost** |
| Commit, then tell Redis | The clicks are delivered **again** |

Repeating can be made harmless, and losing cannot, so we commit first. This is **at-least-once delivery**.

To make repeating harmless, each click gets a random id when the visit happens. The worker inserts with
`ON CONFLICT (id) DO NOTHING RETURNING link_id`, and adds only the rows that were really inserted to the
totals. Both happen in one transaction, so they cannot disagree. An operation that can be repeated without
changing the result is called **idempotent**.

## When a worker dies

Workers read as members of a **consumer group**. Redis remembers which clicks each one received and has not
acknowledged. Clicks left for 30 seconds are taken over by another worker, or by the same one after a restart.

## When the queue is full

A worker that is down must not let the queue eat all of Redis's memory, so it holds at most 100,000 clicks.
What to do at the limit is a decision:

| Policy | Price |
| --- | --- |
| Drop the oldest clicks | Clicks are lost silently |
| Refuse the redirect | Visitors suffer because of our statistics |
| Write directly to Postgres (used here) | Slow again, as before the queue |

The same path is used when Redis is down. A click may then be stored twice, if Redis took it but answered too
late, and its id makes that harmless as well.

## Tested by breaking it

During one 10 second load test on the hot link, the worker was killed three times with `SIGKILL`, and Redis was
frozen for 2 seconds:

- 13,365 answers, no failures.
- 13,412 clicks counted, and 13,412 rows stored. The 47 extra were in flight when the timer stopped.
- About 900 clicks went directly to Postgres while Redis was frozen.

## Details that are easy to miss

- **Deadlocks.** Two batches that lock the same links in different orders wait for each other forever. The
  links are locked in order of their id.
- **One bad click must not block the rest.** A click that cannot be read is logged and discarded, and clicks
  on deleted links are skipped. Otherwise the worker would try the same batch forever.
- **Acknowledged is not deleted.** Entries stay in a stream until `XDEL`, and would fill it up.
- **Privacy.** There are few enough IPv4 addresses to hash them all, so a plain hash hides nothing. Addresses
  are hashed with the secret `IP_HASH_KEY`. Without that key, they are not stored at all.

## What it costs

- **Totals lag** by a fraction of a second, or for as long as the worker is down.
- **Redis now holds data that exists nowhere else.** If it loses its memory, queued clicks are gone: normally a
  fraction of a second's worth, up to 100,000 if the worker was down. Redis's append-only file (`appendonly
  yes`) reduces that to about one second.
- **The eviction policy matters.** Use `volatile-lru`, which only drops entries that expire: cached links, but
  not the queue. With `allkeys-lru` Redis could drop the whole queue.
- **Another process** to run and watch. Without it, redirects work but the totals stop.

## Watching it

| Question | Query |
| --- | --- |
| Is the worker keeping up? | `click_queue_length` should return to about 0 |
| Is it running at all? | `up{app=~".*worker"}` should be 1 |
| Are clicks avoiding the queue? | `sum by (result) (rate(clicks_queued_total{result!="queued"}[1m]))` should be 0 |

The worker reports the queue length, so when it stops, so does that number. Check `up` first.

## Check yourself

1. Why is the id created during the visit, and not by the worker?
   *(A repeated click would get a new id each time, and be counted again.)*
2. Why not add the size of the batch to the total?
   *(Some of its clicks may already have been counted by a worker that crashed.)*
3. Would two workers double the hot link's limit?
   *(No, they would share its lock again. But each turn now counts up to 500 clicks, so the limit is far away.)*
