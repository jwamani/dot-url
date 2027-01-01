# DOT-URL

A blazing fast url-shortener service demonstrating scalable backend principles.
sample url format will be; <https://do.t/jykwb>

## what does it do

- user enters a long url like <https://some-very-long-url.com/article/whatever/comes/along>, the service generates a shorter url like <https://do.t/ted8tp>

how it all fits together, with drawings: [architecture](docs/architecture.md).

what was slow or wrong, the old code, the principle and the new code: [before and after](docs/before-and-after.md).

how much it can handle, and what gives up first: [load report](docs/load-report.md).

## components

1. API
sign up with post /api/users, shorten with post /api/link, list with get /api/link, visit get /api/{code}, count with get /api/{code}/stats

2. Database
postgres instance stores mapping btn short code and actual url.

    ```json
    {
        "id": 1,
        "short_code": "x7pr5",
        "original_url": "http://google.com/..",
        "created_at": "2026-06-1",
        "click_count": 142
    }
    ```

3. Cache (redis)
prevent heavy reads on the db.

4. Auth (api keys)
an api key per user is generated. every post must be included with the key

5. rate limiting
keep track of the request rate of a user in the cache and block if they exceed.

- follows clean architecture.

interfaces needed; link_repo.., user_repo.., cache_repo.., code_generator.

## running it

to see it work, and break it on purpose, follow [try it yourself](docs/try-it-yourself.md).

everything in containers, needing only docker: `make stack-up`, then <http://localhost:8080>. see
[deployment](docs/deployment.md).

for development:

needs [uv](https://docs.astral.sh/uv/) and postgres; the tests also need docker. redis is optional: without
it, redirects read from postgres. it is expected at `redis://localhost:6379/0`; set `REDIS_URL` to change that.

```sh
echo 'DB_URL=postgresql+asyncpg://user:password@localhost/dot_url' > .env
uv sync
uv run alembic upgrade head
uv run uvicorn src.main:app --reload
```

clicks are queued in redis, and a worker writes them to postgres. run it in a second terminal, or the counts
stop moving:

```sh
uv run python -m src.worker
```

set `IP_HASH_KEY` to a long random value to store visitors' addresses as keyed hashes. without it, no trace of
the address is stored. give redis the `volatile-lru` policy, so that it never evicts queued clicks.

sign up, then send the returned api key when creating links or reading stats. the key is shown
only once.

```sh
curl localhost:8000/api/users -H 'Content-Type: application/json' \
  -d '{"email": "you@example.com", "password": "a-long-password"}'

curl localhost:8000/api/link -H 'Content-Type: application/json' \
  -H "Authorization: Bearer $API_KEY" -d '{"original_url": "https://example.com"}'
```
