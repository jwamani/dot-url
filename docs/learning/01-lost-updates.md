# Lost updates: where did 93% of the clicks go?

A load test sent 2,884 redirects to one link. All of them succeeded, no error was logged, and the
click counter said 201.

## The bug

```python
model = (await session.execute(select(ShortLinkModel).where(...))).scalar_one_or_none()
model.click_count += 1
await session.flush()
```

It reads like one step, but it is three: read the count, add one in Python, write the result back.
SQLAlchemy sends `UPDATE short_links SET click_count = 6`, a fixed number worked out from a value
that may already be out of date.

| Time | Request A | Request B | Row |
| --- | --- | --- | --- |
| 1 | reads 5 | | 5 |
| 2 | | reads 5 | 5 |
| 3 | writes 6 | | 5 (A not committed) |
| 4 | | tries to write 6, waits for A's row lock | 5 |
| 5 | commits | | 6 |
| 6 | | lock released, writes 6, commits | **6, should be 7** |

This is a **lost update**.

## Why the usual protections did not help

- **It was in a transaction.** Postgres defaults to `READ COMMITTED`, which promises that you never
  read uncommitted data. It does not promise that what you read is still true when you write.
- **The row was locked.** The lock is only taken by the `UPDATE`. By then B had already decided to
  write 6, so it waited politely and then overwrote A's work.
- **`async` runs on one thread.** Every `await` lets another request run, and there was one between
  the read and the write. Several workers would cause the same bug anyway.
- **The tests passed.** They clicked once at a time. A race needs overlap to show up.

## The fix

```python
update(ShortLinkModel).where(...).values(click_count=ShortLinkModel.click_count + 1)
```

This sends `SET click_count = click_count + 1`: an instruction instead of an answer. B still waits
for A, but when the lock is released Postgres re-reads the latest row and adds to that.

| Load test, one hot link | Requests | Clicks recorded |
| --- | --- | --- |
| Before | 2,884 | 201 |
| After | 2,758 | 2,806 |

The 48 extra are requests still in flight when the load generator stopped counting.

## Testing a race reliably

Starting 50 tasks and hoping they collide can pass by luck. `test_overlapping_clicks_are_both_counted`
in `tests/integration/test_click_counting.py` forces the bad order instead:

1. The first transaction increments and does **not** commit.
2. The second starts, and the test watches `pg_locks` until it is really blocked.
3. The first commits, and the second continues.

With the old code this gives 1 every time. It needs real Postgres: the SQLite setup used before
shared a single connection, so two transactions could never overlap.

## See it yourself

Open two `psql` sessions on a scratch database, after `CREATE TABLE t (n int); INSERT INTO t VALUES (5);`

1. In both: `BEGIN; SELECT n FROM t;` Both show 5.
2. In A: `UPDATE t SET n = 6;`
3. In B: `UPDATE t SET n = 6;` It hangs, waiting for A.
4. In A: `COMMIT;` B continues. In B: `COMMIT; SELECT n FROM t;` The answer is 6.

Repeat with `SET n = n + 1` and the answer is 7.

## Other ways to fix it

| Approach | Use it when |
| --- | --- |
| Atomic `UPDATE` (used here) | The new value can be written as SQL |
| `SELECT ... FOR UPDATE` | Python must decide something between the read and the write |
| Version column, then retry | Conflicts are rare, or a user edits for a long time between the two |
| `REPEATABLE READ` or `SERIALIZABLE` | Rules span several rows; the application must retry failures |

## What this does not fix

The counter is now right, but it is still one row. Every click on a link has to take the same lock,
so clicks on a popular link queue up behind each other however many workers there are. Adding
hardware does not help. Phase 3 [moves counting out of the request](04-click-pipeline.md) for that reason.

## Check yourself

1. Would `if link.clicks_left > 0: link.clicks_left -= 1` be safe with an atomic decrement alone?
   (No: the check can be out of date too. Put it in the statement, `WHERE clicks_left > 0`, and look
   at how many rows changed.)
2. The same shape exists in "does this email exist? No? Then insert it." What fixes that one?
   (A unique constraint: let the database decide, then handle the conflict.)
