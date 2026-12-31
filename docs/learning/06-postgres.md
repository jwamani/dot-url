# Postgres: ask it what it is doing

Four questions, each answered by measuring. The data: 300,000 links, one user with 50,200 of them, and 2 million
clicks.

## Reading a query plan

`EXPLAIN (ANALYZE, BUFFERS)` runs a query and shows how. Read it from the inside out, and look for three things:

| Look at | Good | Suspicious |
| --- | --- | --- |
| How rows are found | `Index Scan` | `Seq Scan` on a large table, for a few rows |
| `rows` read, against rows returned | Similar | 50,000 read to return 51 |
| `Buffers` | A few | Thousands: each is 8 KB that had to be looked at |

A `Seq Scan` is not always wrong. For most of a table, or a small one, it is the fastest way.

## 1. Which indexes earn their keep?

An index makes one kind of question fast, and **every** insert slower. Six of ours answered no question of their
own:

| Dropped | Because |
| --- | --- |
| `ix_short_links_short_code`, `ix_users_email`, `ix_users_api_key_hash` | A `UNIQUE` constraint already has an index |
| `ix_short_links_active_code` | The same column again; nearly all links are active |
| `ix_short_links_user_id` | `(user_id, created_at)` starts with `user_id`, so it finds a user's links too |
| `ix_users_active` | Nothing asks for all active users |

An index on `(a, b)` works like a phone book sorted by surname and then first name: good for a surname, or both,
but useless for a first name alone.

For links, that made inserting 10% faster (2,481 → 2,243 ms for 50,000) and saved about 25 MB. For clicks, leaving
out the index on `clicked_at` made inserting 20% faster (5,131 → 4,116 ms for 200,000).

## 2. How to page through 50,000 links

| Way to reach link 45,000 | Time | Buffers |
| --- | --- | --- |
| `OFFSET 45000` | 24.4 ms | 4,319, and a sort on disk |
| `WHERE (created_at, id) < (the last one seen)` | 0.5 ms | 8 |

`OFFSET` reads every earlier row and throws it away, so each page is slower than the one before. It is also wrong
when links are added meanwhile: everything moves by one, and a link shows up twice.

**Keyset pagination** remembers the last link and continues from there, straight through the index. The `id`
matters: two links can have the same time, and without it one could be skipped. The price is that you can only go
to the next page, not to page 37.

`GET /api/link` returns `next_cursor`. It hides the time and id, so that clients do not depend on them.

## 3. A table that only grows

Every visit adds a row to `link_clicks`. Deleting old ones is slow, and does not give the space back to the disk.

So the table is **partitioned**: one table per month, that together behave like one. Removing one month:

| Way | Time |
| --- | --- |
| `DELETE` one month of rows | 440 ms, and Postgres still has to clean up |
| `DROP TABLE` a partition with all 2 million | 3 ms |

The worker checks every hour. It keeps partitions ready for three months ahead, and drops those older than
`CLICK_RETENTION_MONTHS` (12). The totals of the links keep the dropped clicks.

**The price:** a unique key must include the column that decides the partition. So the key became
`(id, clicked_at)`. Counting each click once still works, because a repeated click carries the same time.

## 4. Changing a live table

Copying 2 million rows into a new table would have stopped all clicks meanwhile. Instead, the old table **became**
the first partition:

1. Build the new unique index with `CONCURRENTLY`, which lets writes continue.
2. Add a `CHECK` that all rows are before a date, as `NOT VALID`, which is instant.
3. `VALIDATE` it: slow, but writes continue.
4. In one short transaction, rename the old table, create the partitioned one, and attach the old one to it.
   Postgres trusts the `CHECK`, so it does not have to read the table.

| Migrating 2 million clicks while writing more | |
| --- | --- |
| Whole migration | 1.7 s |
| Writes meanwhile | 3,556, none failed |
| Longest wait of a write | 18 ms |

Step 4 uses `lock_timeout`. A lock that waits also blocks everyone who comes after it, so it is better to give up
and try again.

## 5. How many connections?

50 clients asking for links that are not cached, one process, two runs each. Good answers only:

| Connections | Per second | p99 |
| --- | --- | --- |
| 5 | 518, 467 | 138, 146 ms |
| 10 | 608, 545 | 234, 236 ms |
| **15** | 551, 592 | 287, 305 ms |
| 30 | 558, 547 | 517, 487 ms |

Python's one CPU core is the limit, so more connections only add waiting. With 5 and 10, some requests were refused
because the line became full. We keep 15.

`wrk` alone would have misled us: with 2 connections it showed 1,500 requests per second, nearly all refusals.

## Check yourself

1. Would an index on `(created_at, user_id)` serve the list of a user's links?
   *(Badly. The links of one user are spread over the whole index.)*
2. Why is `clicked_at` not chosen by the worker?
   *(A repeated click would get another time, so another key, and would be counted twice.)*
3. Why three months of partitions ahead, and not one?
   *(A click without a partition cannot be stored. If the worker is broken, we have months to notice.)*
