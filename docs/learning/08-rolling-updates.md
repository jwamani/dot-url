# Updating without a pause

`make stack-up` with new code stopped both API containers and then started new ones. For about four seconds there was
nobody to answer. Nothing was broken: that is simply what "stop, then start" means.

| Updating under load, two runs each | At once | One by one |
| --- | --- | --- |
| Failed | 30, 30 (every client once) | 0, 0 |
| Seconds without any answer | About 4 | 0 |
| Slowest answer | 3,036 and 3,062 ms | 308 and 276 ms |

See it yourself: [experiments 4 and 5](../try-it-yourself.md#4-update-without-anyone-noticing).

## The order is everything

`deploy/update.sh` does this for each container:

```text
start a new one  ->  wait until it is healthy  ->  tell the proxy  ->  stop an old one
```

At every moment there are at least as many working containers as before. The price is room for one more: memory,
database connections (five API containers and the worker use up to 90 of 100) and a port for its metrics.

## Saying goodbye properly

Stopping is where requests get lost. Four things work together:

1. **Docker asks first.** `docker stop` sends a signal, and only kills after 10 seconds.
2. **The server finishes its work.** uvicorn takes no new requests, and gives the running ones up to 8 seconds. That must
   be less than Docker's 10.
3. **The proxy tries elsewhere.** If a container does not accept a connection, Caddy uses another one.
4. **The proxy hears about new containers.** It asks Docker every second. It was five, which is longer than the three
   seconds it keeps trying, so it could run out of time knowing only containers that were gone.

**Why the test also sends `POST`s.** A visit can be repeated safely, so the proxy may hide a lost one by trying again. A
`POST` may have created something already, so nobody can just repeat it. Only testing visits would look better than it is.

## Two versions at the same time

During an update, old and new code run side by side, on the same database. The migration comes first, so **the old code
must work with the new tables**. Renaming a column breaks it. In steps it works:

| Release | Does |
| --- | --- |
| 1 | Adds the new column, and writes to both |
| 2 | Copies the old values, and reads the new column |
| 3 | Removes the old column, once nothing uses it |

The same holds for the click queue, where an old worker may read what a new API wrote.

## When the new version is broken

The first new container never becomes healthy, so no old one is stopped. The script shows its last lines, removes it and
ends with an error. Two details were easy to miss:

- **The name of the image.** After a failed update, `dot-url` still named the broken version. Everything ran, but the next
  command that recreates a container, such as `make restore`, would have started it. The name is now given back.
- **Interruptions.** After Ctrl+C there may be a mix of old and new containers. Both work, and running
  `make stack-update` again finishes the job.

**Going back** to an earlier version is an update like any other: `git switch --detach <commit>`, then
`make stack-update`. Migrations are not undone, which is one more reason to keep them harmless to old code.

## No readiness check

Larger systems have two checks: "am I alive?" and "should I get visitors?". We planned the second one, and do not need
it. Docker shows a new container to the proxy before it is ready, but it refuses connections until it is, and the proxy
then uses another one. Checking Postgres there would even hurt: if it is down, *all* containers would say no, and the
cached links would stop working too.

## What this does not solve

- **Postgres, Redis and the proxy** are still replaced with a short pause, by `make stack-up`.
- **A version that starts, but answers wrongly.** Large sites give it 1% of the visitors first, and compare the errors
  (a *canary release*).
- **The machine itself.** If it restarts, everything does.

## Check yourself

1. Why not stop an old container first, if there are two?
   *(The other one would have to handle everyone alone, and with only one container there would be nobody.)*
2. What goes wrong if uvicorn gets 15 seconds to finish, and Docker 10?
   *(Docker kills it after 10, in the middle of the requests that it was still finishing.)*
3. An update must delete a column. In which release?
   *(The one after the last release that uses it.)*
