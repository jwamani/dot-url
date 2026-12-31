# Running the whole service in containers

```sh
make stack-up      # build, migrate, start and wait until healthy: http://localhost:8080
make stack-test    # sign up, shorten, visit, and check that the visits are counted
make stack-down    # stop, keeping the data
```

The first `stack-up` creates `deploy/.env` with random secrets. Keep that file: it is not in git, and the
database cannot be opened without its password.

## What runs

```text
visitor ─▶ proxy ─▶ api (2 containers) ─▶ postgres
           Caddy         │                   ▲
                         └──▶ redis ──▶ worker
```

| Service | Job | If it stops |
| --- | --- | --- |
| `proxy` | HTTPS, and spreading requests over the API containers | The site is down |
| `api` | Answers requests | The other containers take over |
| `worker` | Writes queued clicks to Postgres | Counts pause; the queue keeps the clicks |
| `migrate` | Updates the tables, then exits | The API and worker do not start |
| `redis` | Link cache and click queue | Slower, but working |
| `postgres` | The data | Only cached links work |
| `backup` | Saves the database every 6 hours ([guide](backups.md)) | No new backups |

`api`, `worker` and `migrate` are the **same image** with different commands, so they can never be different
versions of our code.

## Decisions worth understanding

- **Containers instead of `uvicorn --workers`.** Each process gets its own metrics port, restarts alone, and
  can be replaced one at a time.
- **The image is built in two stages.** The first has the tools to install packages; the second gets only the
  result. Dependencies are installed before our code is copied, so a code change does not reinstall them.
- **Little to gain from breaking in.** The application is not root, cannot change its own code (the file system
  is read-only) and has no special kernel permissions.
- **Two networks.** The proxy faces the internet and cannot reach Postgres or Redis. Neither publishes a port.
- **The visitor's address** comes from the proxy, which is the only one that can reach the API. Caddy replaces
  any `X-Forwarded-For` that a visitor sends, so nobody can pretend to be someone else.
- **`/health` does not check Postgres.** Restarting the API does not repair a database, and cached links work
  without it.
- **Order at startup.** Postgres is healthy, then the migrations finish, then the API and worker start.

## Scaling

Set `API_REPLICAS` in `deploy/.env` and run `make stack-up` again. The proxy finds new containers within 5
seconds. Each process opens up to 15 database connections and Postgres allows 100, so the limit is 4 API
containers and the worker: 75, with room for migrations and `psql`.

## Tested by breaking it

Two API containers, 40 connections, all on one hot link and one laptop:

| While under load | Requests answered | Failed | Clicks lost |
| --- | --- | --- | --- |
| Nothing broken (3,111 requests/s) | 12,448 | 0 | 0 |
| Kill one API container | 9,951 | 0 | 0 |
| Restart the worker | 8,329 | 0 | 0 |
| Restart Redis | 8,364 | 0 | 0 |
| Restart Postgres | 14,951 | 0 | 0 |
| Replace all API containers | 9,197 | 40 | 0 |

A link that is not cached would have failed while Postgres restarted. When an API container dies, the proxy sends
its unfinished requests to another one, so a few visits may be counted twice.

## Watching it

`make metrics-up`, then choose `stack` and `stack worker` in the `app` menu at <http://localhost:3001>. Logs:
`docker compose -f deploy/compose.yaml logs -f api worker`, one JSON object per line. Every answer has an
`X-Request-ID` header, and searching for it finds that request, if it failed or was slow.

`make tracing-up` also starts a trace viewer at <http://localhost:16686>, and traces every tenth request. It keeps the
traces in memory only. To send them elsewhere, set `TRACES_URL` and `TRACES_SHARE` in `deploy/.env`. More:
[seeing what happens](learning/07-visibility.md).

## On a server

1. Point your domain at the server, and open ports 80 and 443.
2. Install Docker, clone the repository, and run `make deploy/.env`.
3. In `deploy/.env`, set `SITE_ADDRESS=your.domain`, `HTTP_PORT=80` and `HTTPS_PORT=443`.
4. Run `make stack-up`. Caddy gets a certificate and renews it by itself.
5. To update: `make backup`, `git pull`, then `make stack-up`. The migration runs while the old version still
   answers, so it must not break it. If the old worker cannot write for a moment, its clicks wait in the queue.

## Not solved yet

- **Backups on another machine.** They are made and tested, but stay on the same disk ([guide](backups.md)).
- **Updates without a pause.** Compose replaces all API containers at about the same time, which failed 40 of
  about 9,200 requests in the test above. Replacing them one by one would avoid it.
- **One machine.** If it stops, everything stops.
- **Attacks.** Rate limits and early refusal handle crowds and greedy users, but not a flood from many machines
  ([why](learning/05-overload.md#what-this-does-not-solve)). Put a firewall or a CDN in front for that.
