# Before and after

Every improvement in this project, told the same way:

1. **Before:** the code as it really was, and what it measured.
2. **Principle:** the idea that explains the problem.
3. **After:** the code that applies it. Comments with `◀` point at the lines where you can see the principle.
4. **Result:** the same measurement again.

| # | Improvement | Principle | Before | After |
| --- | --- | --- | --- | --- |
| 1 | [Lost clicks](#1-lost-clicks) | Send the change, not the answer | 7% of clicks kept | All kept |
| 2 | [Database connections](#2-database-connections) | Reuse what is expensive to create | 446 req/s | 656 req/s |
| 3 | [Link cache](#3-link-cache) | A cache only saves the work it replaces | 492 req/s | **399 req/s, slower** |
| 4 | [Click queue](#4-click-queue) | Do later what nobody waits for, in batches | 323 req/s | 2,203 req/s |
| 5 | [Too many visitors](#5-too-many-visitors) | Refuse early instead of letting everyone wait | 217 ms wait | 47 ms wait |
| 6 | [Signups](#6-signups) | Keep slow work in its own compartment | 336 req/s | 737 req/s |
| 7 | [Frozen database](#7-frozen-database) | Limit every wait, also while cleaning up | No answer | `503` within 3 s |
| 8 | [Redis blamed by mistake](#8-redis-blamed-by-mistake) | Limits must fit each other | 101 false alarms | 0 |
| 9 | [Long lists](#9-long-lists) | Jump to the place, do not count up to it | 24.4 ms | 0.5 ms |
| 10 | [Indexes](#10-indexes) | Every index is paid for on every write | 2,481 ms | 2,243 ms |
| 11 | [Old clicks](#11-old-clicks) | Store together what is removed together | 440 ms | 3 ms |
| 12 | [Passwords in the log](#12-passwords-in-the-log) | Assume that every error gets logged | Values printed | Values hidden |
| 13 | [The cost of tracing](#13-the-cost-of-tracing) | Pay only for what you use | About 8% slower | No measurable cost |
| 14 | [Updates](#14-updates) | Bring the new one before you take the old one away | 30 of 30 clients failed | 0 failed |
| 15 | [Too many backups](#15-too-many-backups) | Keep many recent copies, and few old ones | 60 files | 20 files |

**See the old code yourself.** Each "before" names a commit. `5200c2d^` means "just before commit 5200c2d":

```sh
git show 5200c2d^:src/infrastructure/database/connection.py   # the old file
git show 5200c2d                                              # what changed
```

To run the old code and measure it, follow [experiment 9](try-it-yourself.md#9-measure-an-old-version-against-todays).

`...` marks lines left out, and the `◀` comments exist only here.

**About the numbers.** All from one laptop that also ran the databases and the load generator, so compare pairs and
not single values. The same code varies by up to 28% between runs; where there were two runs, both are shown.

---

## 1. Lost clicks

**Before**, commit `aa70b4b`, `src/infrastructure/repositories/link_repository.py`:

```python
    async def increment_clicks(self, code: str) -> None:
        result = await self._session.execute(
            select(ShortLinkModel).where(ShortLinkModel.short_code == code)
        )
        model = result.scalar_one_or_none()
        if model:
            model.click_count += 1  # ◀ adds in Python, to a number that may be old by now
            await self._session.flush()  # ◀ sends "SET click_count = 6"
```

Two visitors read 5, and both write 6. One click is gone, without any error.

**Principle: send the change, not the answer.** Reading, adding and writing are three steps, and others can come in
between. Let the database do it in one, while it holds the row.

**After**, commit `4ad8c15`, `src/infrastructure/repositories/link_repository.py`:

```python
            update(ShortLinkModel)
            .where(ShortLinkModel.short_code == code)
            .values(click_count=ShortLinkModel.click_count + 1)  # ◀ "SET click_count = click_count + 1"
```

| One hot link, two runs | Before | After |
| --- | --- | --- |
| Clicks kept | 7%, 8% | all, all |
| Requests per second | 319, 408 | 375, 330 (no real difference) |

The worker now adds many clicks at once (improvement 4), and the principle is still there.

**Today**, `src/infrastructure/repositories/click_repository.py`:

```python
    "UPDATE short_links SET click_count = click_count + added.clicks "
```

[Full lesson](learning/01-lost-updates.md)

---

## 2. Database connections

**Before**, commit `5200c2d^`, `src/infrastructure/database/connection.py`:

```python
POOL_SIZE = 5
MAX_OVERFLOW = 10  # ◀ ten more, each closed again after use
```

With 5 to 15 requests at a time, connections were opened and closed constantly. Each one logs in, which hashes the
password 4,096 times in Python. That was 28% of all our CPU time, and it looked like "Python is slow".

**Principle: reuse what is expensive to create.** A pool only helps if connections stay in it.

**Today**, `src/infrastructure/database/connection.py`:

```python
CONNECTIONS = 15
...
        pool_size=CONNECTIONS,  # ◀ all 15 stay open
...
        max_overflow=0,  # ◀ none are temporary
```

| 1,000 popular links | Before | After |
| --- | --- | --- |
| Connections opened in 30 s | 198 | 18 |
| Requests per second, three pairs | 446, 445, 391 | 656, 690, 666 |

[Details](bottlenecks.md#1-connections-are-reopened-constantly)

---

## 3. Link cache

This one made things **slower**, and is here because that taught more than a success.

**Before**, commit `de18909^`, `src/application/use_cases/resolve_short_link.py`:

```python
        async with self._uow as uow:
            link = await uow.links.get_by_code(code)  # ◀ the read that a cache can save
            ...
            await uow.links.increment_clicks(code)  # ◀ the write that it cannot
            await uow.commit()
```

**Principle: a cache only saves the work it replaces.** The read was the cheap half. The write remained, and now needed
a transaction of its own, plus a visit to Redis.

**Today**, `src/application/link_lookup.py`:

```python
        cached = await self._cache.get(code)  # ◀ usually ends here, without Postgres
        if cached is not None:
            return cached.target

        task = self._loading.get(code)  # ◀ someone is already asking Postgres? Wait for that answer
        if task is None:
            task = asyncio.create_task(self._load(code))
```

| Requests per second, two runs | Before | With the cache | Cache, and no click write (experiment) |
| --- | --- | --- | --- |
| Spread over all links | 513, 513 | 347, 352 | 668 |
| 1,000 popular links | 492, 499 | 399, 461 | 2,463 |
| One hot link | 285, 315 | 310, 361 | 3,024 |

The last column showed what to do next: get rid of the write.

[Full lesson](learning/03-caching.md)

---

## 4. Click queue

**Before**, commit `57d026b^`, `src/application/use_cases/resolve_short_link.py`:

```python
        async with self._uow as uow:
            await uow.links.increment_clicks(code)  # ◀ locks the link's row
            await uow.commit()  # ◀ the visitor waits for the disk, and the next one for the lock
        return target
```

The lock is held for about 3.3 ms, so one link could never take more than about 300 clicks per second. More
processes did not help: they only waited in the same line.

**Principle: do later what nobody waits for, in batches.** A visitor wants to arrive, not to be counted.

**Today**, `src/application/use_cases/resolve_short_link.py` only leaves a note:

```python
        await self._recorder.record(target.link_id, visitor)  # ◀ adds to a queue in Redis: 42 µs of CPU
        return target
```

**Today**, `src/application/click_writer.py`, in another program:

```python
        clicks = await self._consumer.read()  # ◀ up to 500 at once
...
        async with self._uow_factory() as uow:
            await uow.clicks.record(clicks)  # ◀ one update per link, however many clicks it got
            await uow.commit()
...
        await self._consumer.acknowledge()  # ◀ only after the commit, so a crash loses nothing
```

A crash between the last two steps delivers the clicks again. Each click has an id, so Postgres skips repeats.

**Today**, `src/infrastructure/repositories/click_repository.py`:

```python
    "ON CONFLICT (id, clicked_at) DO NOTHING RETURNING link_id"
```

| Requests per second, two runs | Before | After |
| --- | --- | --- |
| Spread over all links | 386, 361 | 613, 615 |
| 1,000 popular links | 675, 647 | 1,896, 1,858 |
| One hot link | 323, 332 | 2,203, 2,169 |
| One hot link with 1, 2 and 4 processes | 306, 282, 323 | 2,208, 3,732, 5,694 |

The last row matters most: before, more hardware was useless. Now it helps.

[Full lesson](learning/04-click-pipeline.md)

---

## 5. Too many visitors

**Before**, commit `55e4bdb^`, `src/main.py`: the problem is what is missing. Nothing between the server and the
routes says no.

```python
app = FastAPI(lifespan=lifespan)
...
app.include_router(link.router, prefix="/api")  # ◀ reached by every request, however many there are
```

All 1,000 connections were accepted and shared one CPU core. Everyone waited, and some gave up.

**Principle: refuse early instead of letting everyone wait.** Accepting more work does not get more done. It only makes
the line longer.

**Today**, `src/presentation/middleware/load_shedding.py`:

```python
MAX_IN_PROGRESS = 100
...
        if self._in_progress >= self._limit:
            self._refused.inc()
            await self._refusal(scope, receive, send)  # ◀ prepared in advance, so saying no is cheap
            return
        self._in_progress += 1
```

| 1,000 connections, popular links | Before | After |
| --- | --- | --- |
| Good answers per second | 1,404 | 1,983 |
| Typical wait | 217 ms | 47 ms |
| Failed without an answer | 20 | 0 |

Only good answers count here. Refusals are fast, so counting them would make any numbers look great.

[Full lesson](learning/05-overload.md)

---

## 6. Signups

**Before**, commit `e02e344^`, `src/infrastructure/security/argon2_hasher.py`:

```python
MAX_CONCURRENT_HASHES = 4  # ◀ four at a time, each using several cores
...
        self._slots = asyncio.Semaphore(MAX_CONCURRENT_HASHES)  # ◀ and no limit on how many wait
```

Hashing a password is slow on purpose, which protects a stolen database. But a crowd signing up took the CPU
from everyone who only wanted to follow a link.

**Principle: keep slow work in its own compartment,** like the walls in a ship (a *bulkhead*). One can fill up while
the rest stays afloat.

**Today**, `src/container.py`:

```python
        Bulkhead, "password_hashing", metrics, running=1, waiting=8, max_wait=2.0
```

**Today**, `src/infrastructure/limits/bulkhead.py`:

```python
        if self._waiting >= self._max_waiting:
            raise self._refusal()  # ◀ the line is full: refuse this signup, not the redirects
...
            async with asyncio.timeout(self._max_wait):  # ◀ nobody waits for longer than this
                await self._slots.acquire()
```

| Redirects during a flood of signups | Before | After |
| --- | --- | --- |
| Per second | 336 | 737 |
| Typical wait | 60 ms | 26 ms |

"After" includes the limits of improvement 5. Going from two hashes at a time to one was measured alone: 428 → 784.

---

## 7. Frozen database

A database that is down says so. A frozen one accepts the connection and never answers, which is worse.

**Before**, commit `74fcfc9^`, `src/infrastructure/database/connection.py`:

```python
        db_url,
        pool_pre_ping=True,
        pool_recycle=3600,
        pool_size=CONNECTIONS,  # ◀ no time limit for connecting or for queries anywhere
```

**Principle: limit every wait, also while cleaning up.** A wait without a limit lasts exactly as long as someone else's
problem.

**Today**, `src/infrastructure/database/connection.py`:

```python
            "timeout": CONNECT_TIMEOUT_SECONDS,  # ◀ for connecting
...
            "server_settings": {"statement_timeout": str(int(query_timeout * 1000))},  # ◀ Postgres stops the query
...
            "command_timeout": query_timeout + 0.5,  # ◀ and if even that fails, we stop waiting
```

**We thought this was finished, and it was not.** The load test showed refusals after about a second, because most
requests were refused while waiting in line. The first few, which held a connection, still hung. Freezing the real
containers again in Phase 6 showed it: no answer within 10 seconds. With a limit on getting a connection, our first
attempt, there was still none after 25.

The reason was in the cleanup. To close a connection politely, the driver first asks Postgres to cancel the query,
and it waits for that without a limit, whatever timeout we give it.

**Today**, `src/infrastructure/database/connection.py`:

```python
        async with asyncio.timeout(limit):  # ◀ closing has a limit too
            await super().close(timeout=timeout)
```

**Today**, `src/infrastructure/database/unit_of_work.py`:

```python
                async with asyncio.timeout(CONNECTION_TIMEOUT_SECONDS):  # ◀ one limit for all the steps together
                    await self._session.connection()
```

| Postgres frozen, link not cached | No limits | Phase 5 | Now |
| --- | --- | --- | --- |
| Most requests under load | No answer | `503` after 1 s | `503` after 1 s |
| The first request | No answer | No answer within 10 s | `503` after 3.0 s |

`tests/integration/test_frozen_database.py` freezes a real Postgres. Without the limit on closing, it hangs.

---

## 8. Redis blamed by mistake

**Before**, commit `a17fb7d^`, `src/infrastructure/cache/connection.py`:

```python
MAX_CONNECTIONS = 50  # ◀ but up to 100 requests are let in
```

Under load, requests waited too long for one of *our own* connections. That raised the same error as a dead Redis,
so the circuit breaker switched a healthy cache off, just when it was needed most.

**Principle: limits must fit each other.** What you let in must fit through every step that follows.

**Today**, `src/infrastructure/cache/connection.py`:

```python
MAX_CONNECTIONS = 100  # ◀ the same as MAX_IN_PROGRESS in improvement 5
```

| During the overload test | Before | After |
| --- | --- | --- |
| Warnings that Redis is unavailable | 101 | 0 |

---

## 9. Long lists

**Before**, commit `3579c4b^`, `src/infrastructure/repositories/link_repository.py`:

```python
            select(ShortLinkModel).where(ShortLinkModel.user_id == user_id)
        )
        models = result.scalars().all()  # ◀ all of them, even if there are 50,000
```

No endpoint used this yet. The usual next step is pages with `OFFSET 45000`, which reads 45,000 rows to throw them
away. We measured that instead of building it, so the "before" number is for the usual way, not for code we ran.

**Principle: jump to the place, do not count up to it.** An index is sorted. Remember the last link you showed, and
continue from there (*keyset pagination*).

**Today**, `src/infrastructure/repositories/link_repository.py`:

```python
            query = query.where(
                position < tuple_(literal(after.created_at), literal(after.link_id))  # ◀ "older than this one"
            )
        newest_first = (ShortLinkModel.created_at.desc(), ShortLinkModel.id.desc())
        models = await self._session.scalars(query.order_by(*newest_first).limit(limit))  # ◀ one page
```

| Reaching link 45,000 of one user | `OFFSET` | Keyset |
| --- | --- | --- |
| Time | 24.4 ms | 0.5 ms |
| Blocks of 8 KB read | 4,319 | 8 |

[Full lesson](learning/06-postgres.md)

---

## 10. Indexes

**Before**, commit `43ca9c2^`, `src/infrastructure/models/short_link.py`:

```python
    short_code: Mapped[str] = mapped_column(String(MAX_CODE_LENGTH), unique=True, nullable=False)  # ◀ makes an index
...
            "ix_short_links_short_code", "short_code", unique=True  # ◀ the same one again
...
        Index("ix_short_links_user_id", "user_id"),  # ◀ covered by the next one, which starts with user_id
        Index(
            "ix_short_links_user_created", "user_id", "created_at"
...
            "ix_short_links_active_code",  # ◀ short_code for the third time
```

**Principle: every index is paid for on every write.** It speeds up some reads and slows down every insert, so it must
name the query it serves.

**Today**, `src/infrastructure/models/short_link.py`:

```python
        # The links of a user, newest first
        Index("ix_short_links_user_created", "user_id", "created_at"),
```

| Inserting 50,000 links | Before | After |
| --- | --- | --- |
| Time | 2,481 ms | 2,243 ms |

About 10%, and less disk space. They were removed with `CONCURRENTLY`, so nobody had to wait for it.

---

## 11. Old clicks

**Before**, commit `d92d1ad^`: nothing removed old clicks, so the table would have grown forever. The obvious way is
`DELETE ... WHERE clicked_at < ...`, which visits every row. That is what we measured as "before".

**Principle: store together what is removed together.** With one partition per month, removing a month means throwing
away a whole file.

**Today**, `src/infrastructure/clicks/partitions.py`:

```python
            if end <= oldest:
                await connection.execute(text(f"DROP TABLE {name}"))  # ◀ a month at once, without reading it
```

| Removing old clicks | `DELETE` | `DROP` a partition |
| --- | --- | --- |
| Time | 440 ms for a month | 3 ms for 2 million clicks |
| Afterwards | Postgres must still clean up | Nothing |

[Full lesson](learning/06-postgres.md)

---

## 12. Passwords in the log

**Before**, commit `7ac98f9^`, `src/infrastructure/database/connection.py`:

```python
    engine = create_async_engine(
        db_url,
        pool_pre_ping=True,  # ◀ nothing here says that errors contain the values of the query
```

A failed signup would have written this to the log:

```text
[parameters: ('someone@example.com', '$argon2id$...')]
```

**Principle: assume that every error gets logged,** and logs are read, copied and kept by more people than the database.

**Today**, `src/infrastructure/database/connection.py`:

```python
        hide_parameters=True,  # ◀ errors show the query, and never its values
```

The test `test_errors_never_contain_the_values_of_a_query` failed before this line and passes with it.

---

## 13. The cost of tracing

Tracing shows the steps of one request ([lesson](learning/07-visibility.md)). It is off by default, and samples 1% of
requests when it is on.

**Before:** our first version asked OpenTelemetry to decide about each request. It was never committed, so there is no
old code to show. It did part of the work of a trace for all requests, including the 99% that were not kept.

**Principle: pay only for what you use.** Decide first, with something cheap, and skip everything else.

**Today**, `src/presentation/middleware/request_context.py`:

```python
        if random() >= self._traces_share:  # ◀ almost every request leaves here
            await self._handle(scope, receive, send, current, None)
            return
        with _tracer.start_as_current_span(scope["method"], context=Context()) as span:
```

| 1,000 popular links, two runs | Without Phase 6 | Tracing off | 1% traced |
| --- | --- | --- | --- |
| First version | 2,101, 2,027 req/s | 1,964, 1,834 | 1,824, 1,777 |
| Now | 2,074, 2,090 req/s | 2,086, 1,992 | 2,064, 1,993 |

These differences are smaller than the 28% that runs can vary, but the first version was slower in every run. What is
left cannot be told apart from noise. Tracing *every* request cost about 35% (first version), which is why we do not.

---

## 14. Updates

**Before**, commit `fb36163`, `Makefile`: one command for starting and for updating.

```make
stack-up: deploy/.env | deploy/backups
	$(STACK) up -d --build --wait
```

Compose stopped both API containers, and then started new ones. In between, nobody answered.

**Principle: bring the new one before you take the old one away,** and only once it has shown that it works.

**Today**, `deploy/update.sh`:

```sh
		if ! stack up --detach --no-deps --no-recreate --no-build --scale "api=$(($(count) + 1))" \
			--wait --wait-timeout "$START_LIMIT" api; then
...
			echo "It is removed again, and the old version is still running." >&2
...
	docker stop "$container" >/dev/null
```

| Updating under load, two runs each | Before | After |
| --- | --- | --- |
| Failed | 30, 30 (every client once) | 0, 0 |
| Seconds without any answer | About 4 | 0 |
| Slowest answer | 3,036, 3,062 ms | 308, 276 ms |

[Full lesson](learning/08-rolling-updates.md)

---

## 15. Too many backups

**Before**, commit `92ea19d`, `deploy/backup.sh`: every backup was kept for 14 days.

```sh
	find "$DIR" -name '*.dump' -mtime "+$KEEP_DAYS" -delete
```

Four a day for 14 days should be 56. It was 60, because `find` counts only full days, so "more than 14" starts at 15. Each
file holds all clicks again.

**Principle: keep many recent copies, and few old ones.** You may want this morning's backup instead of last night's. Nobody
minds whether one from 11 days ago was made at 06:00 or at 12:00.

**Today**, `deploy/backup.sh`:

```sh
		if older_than "$file" "$KEEP_DAYS"; then
			rm "$file"
		elif [ "$day" = "$previous" ] && older_than "$file" "$KEEP_ALL_DAYS"; then # ◀ old, and not the first of its day
			rm "$file"
```

| 30 days of backups, replayed through both scripts | Before | After |
| --- | --- | --- |
| Files kept | 60 | 20 |
| Most you can lose | 6 hours | 6 hours |
| How far back you can go | 14 days | 13 to 14 days |
| Backups for a year at 1 visit per second (calculated) | 153 GB | 51 GB |

The price: after two days, you can only go back to the start of a day. And the [copies elsewhere](offsite-backups.md) are
now made once a day, so losing the whole machine costs up to a day instead of 6 hours.

---

## The principles together

| Question to ask | Seen in |
| --- | --- |
| Can someone come in between these two steps? | 1, 4 |
| Is anyone waiting for this right now? | 4 |
| What is this really spending its time on? | 2, 3, 13 |
| What happens with 1,000 of these at once? | 5, 6, 8 |
| What if the answer never comes? | 7 |
| How much does it read that it does not need? | 9, 11 |
| What does this cost when nobody looks at it? | 10, 13 |
| Who can read this? | 12 |
| Who does the work while this is being replaced? | 14 |
| What does keeping this cost, and who will ever want it? | 11, 15 |
