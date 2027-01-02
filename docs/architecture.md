# Architecture

How dot-url is put together, from the outside in. Each section can be read alone. To see it work, and break it, follow
[try it yourself](try-it-yourself.md).

1. [The big picture](#1-the-big-picture)
2. [Following a redirect](#2-following-a-redirect)
3. [Counting clicks](#3-counting-clicks)
4. [Creating a link](#4-creating-a-link)
5. [What protects the service](#5-what-protects-the-service)
6. [Inside the code](#6-inside-the-code)
7. [The data](#7-the-data)
8. [When something breaks](#8-when-something-breaks)
9. [Starting and deploying](#9-starting-and-deploying)
10. [Why it is built this way](#10-why-it-is-built-this-way)

**Colours:** blue is our code, green stores data, yellow is a ready-made tool, grey is outside the service.

## 1. The big picture

A visitor opens a short link and is sent to the long one. That has to be fast. Counting the visit can happen a
moment later, so a separate program does it.

```mermaid
flowchart TB
    visitor([Visitor or API user]):::outside
    proxy[<b>Proxy</b><br/>Caddy, HTTPS]:::tool
    api[<b>API</b><br/>2 containers]:::ours

    subgraph private [Private network]
        redis[(<b>Redis</b><br/>link cache, click queue,<br/>rate limits)]:::data
        worker[<b>Worker</b>]:::ours
        postgres[(<b>Postgres</b><br/>users, links, clicks)]:::data
        backup[<b>Backup</b>]:::tool
    end
    files[/Files in deploy/backups/]:::outside
    offsite[<b>Offsite</b><br/>encrypts and sends]:::tool
    elsewhere[/Storage in<br/>another place/]:::outside

    visitor --> proxy --> api
    api -->|nearly every request| redis
    api -->|cache misses, signups,<br/>new links| postgres
    redis -->|queued clicks| worker
    worker -->|batches| postgres
    postgres -->|every 6 hours| backup
    backup --> files --> offsite --> elsewhere

    classDef ours fill:#dbeafe,stroke:#2563eb,color:#111
    classDef data fill:#dcfce7,stroke:#16a34a,color:#111
    classDef tool fill:#fef9c3,stroke:#ca8a04,color:#111
    classDef outside fill:#f3f4f6,stroke:#6b7280,color:#111
    style private fill:none,stroke:#6b7280,stroke-dasharray:5 5
```

| Part | Job | More of them? |
| --- | --- | --- |
| Proxy | HTTPS, spreads requests over the API containers | One |
| API | Answers requests; keeps nothing that must survive | Up to 4 |
| Worker | Moves clicks from Redis to Postgres, and deletes old ones | One is plenty; more are safe |
| Redis | Fast, shared, short-lived data | One |
| Postgres | The truth | One |
| Backup | Saves Postgres to files | One |
| Offsite | Sends an encrypted copy of the first file of each day elsewhere ([how](offsite-backups.md)) | One |

The proxy faces the internet and cannot reach Redis or Postgres. The API is the only way in.

## 2. Following a redirect

The most important path: nearly all traffic is this. For a popular link, Postgres is not involved at all.

```mermaid
sequenceDiagram
    actor V as Visitor
    participant A as API
    participant R as Redis
    participant P as Postgres

    V->>A: GET /api/abc123
    A->>R: Where does abc123 lead?
    alt In the cache
        R-->>A: https://example.com
    else Not in the cache
        R-->>A: Unknown
        A->>P: Look up abc123
        P-->>A: https://example.com
        A->>R: Remember it for 5 minutes
    end
    Note over A: Missing gives 404, expired gives 410
    A->>R: Queue one click
    A-->>V: 302, go to https://example.com
```

- **Many visitors miss at once?** Only the first asks Postgres; the others wait for the same answer.
- **Unknown codes** are remembered too, for 30 seconds, so guessing codes does not reach Postgres each time.
- **An expired link stops at once,** even while cached, because the expiry date is cached with it.

More: [caching lesson](learning/03-caching.md).

## 3. Counting clicks

Many clicks on one link become a single update, so a popular link is no longer a queue for one row.

```mermaid
sequenceDiagram
    participant R as Redis queue
    participant W as Worker
    participant P as Postgres

    loop While running
        W->>R: Give me up to 500 clicks
        R-->>W: Clicks, each with its own id
        rect rgba(37, 99, 235, 0.12)
            Note over W,P: One transaction
            W->>P: Insert the clicks, skip ids that exist
            W->>P: Add the new ones to each link's total
            W->>P: Commit
        end
        W->>R: Done, delete them
    end
    Note over R,P: A crash before "Done" repeats the batch.<br/>The ids make that harmless.
```

More: [click pipeline lesson](learning/04-click-pipeline.md).

## 4. Creating a link

```mermaid
sequenceDiagram
    actor U as User
    participant A as API
    participant R as Redis
    participant P as Postgres

    U->>A: POST /api/link with an API key
    A->>P: Who owns the hash of this key?
    P-->>A: User 42
    A->>R: Has user 42 asked too often?
    R-->>A: No
    loop Until the code is free, at most 5 times
        A->>P: Insert the link with a random code
    end
    A->>R: Put the link in the cache
    A-->>U: 201, the short code
```

- **The owner comes from the key,** never from the request, so nobody can create links for someone else.
- **Postgres decides whether a code is free,** through a unique index. Checking first would let two simultaneous
  requests take the same code.

Signing up is similar: Redis checks the limit for the address, the password is hashed with Argon2 in a separate
thread, and the API key is shown once. Only hashes of the password and the key are stored.

### All endpoints

| Request | What it does | Needs | Use case |
| --- | --- | --- | --- |
| `POST /api/users` | Sign up | Nothing | `CreateUser` |
| `POST /api/link` | Create a short link | API key | `CreateShortLink` |
| `GET /api/link` | List your links, newest first | API key | `ListLinks` |
| `GET /api/{code}` | Redirect | Nothing | `ResolveShortLink` |
| `GET /api/{code}/stats` | Show the clicks | API key of the owner | `GetLinkStats` |
| `GET /health` | Say that the process is alive | Nothing | None |

## 5. What protects the service

Each request passes these checks in order. The earlier one is refused, the less it costs.

```mermaid
flowchart LR
    request([Request]):::outside
    room{Room in this<br/>process?}:::ours
    fair{Within the<br/>visitor's limit?}:::ours
    slow{Room for<br/>the slow part?}:::ours
    time{Done<br/>in time?}:::ours
    ok([Answer]):::good
    busy1[503]:::refuse
    toomany[429]:::refuse
    busy2[503]:::refuse
    busy3[503]:::refuse

    request --> room -->|yes| fair -->|yes| slow -->|yes| time -->|yes| ok
    room -->|no| busy1
    fair -->|no| toomany
    slow -->|no| busy2
    time -->|no| busy3

    classDef ours fill:#dbeafe,stroke:#2563eb,color:#111
    classDef good fill:#dcfce7,stroke:#16a34a,color:#111
    classDef refuse fill:#fee2e2,stroke:#dc2626,color:#111
    classDef outside fill:#f3f4f6,stroke:#6b7280,color:#111
```

`503` means that we are too busy, and `429` that this visitor asks too much. Not every check applies to everyone:

| Check | Limit | Redirect | With API key | Signup |
| --- | --- | --- | --- | --- |
| Room in this process | 100 requests in progress | Yes | Yes | Yes |
| The visitor's limit | 120 calls a minute per user, 10 signups an hour per address | No | Yes | Yes |
| Room for hashing | 1 running, 8 waiting | No | No | Yes |
| Room for Postgres | 15 running, 35 waiting | Not if cached | Yes | Yes |
| Done in time | 2 seconds for each query | Not if cached | Yes | Yes |

One simplification: finding the owner of an API key uses Postgres too, just before the user's limit is checked.

More: [overload lesson](learning/05-overload.md).

## 6. Inside the code

The code has four layers. An arrow means "knows about". They all point towards the domain, so the rules of the
business do not depend on FastAPI, Postgres or Redis.

```mermaid
flowchart TD
    entry[main.py and worker.py<br/>start the programs]:::outside
    container[container.py<br/>creates and connects everything]:::outside
    presentation[presentation<br/>HTTP: routes, errors, limits]:::ours
    infrastructure[infrastructure<br/>Postgres, Redis, hashing, metrics]:::data
    application[application<br/>use cases and interfaces]:::ours
    domain[domain<br/>entities, rules, exceptions]:::core

    entry --> container
    entry --> presentation
    container --> infrastructure
    presentation -->|calls use cases| application
    infrastructure -->|implements interfaces| application
    application --> domain

    classDef core fill:#ede9fe,stroke:#7c3aed,color:#111
    classDef ours fill:#dbeafe,stroke:#2563eb,color:#111
    classDef data fill:#dcfce7,stroke:#16a34a,color:#111
    classDef outside fill:#f3f4f6,stroke:#6b7280,color:#111
```

(Purple is the core. Routes also ask `container.py` for their use case, which the drawing leaves out.)

**The trick is in the middle.** `application` says what it needs, for example "something that can queue a click",
as an interface. `infrastructure` provides it. So the use cases can be tested with simple fakes, and Redis could be
replaced without touching them.

| Interface in `application/interfaces` | Real version in `infrastructure` |
| --- | --- |
| `AbstractUnitOfWork` | `database/unit_of_work.py` |
| `IShortLinkRepository`, `IUserRepository`, `IClickRepository` | `repositories/` |
| `ILinkCache` | `cache/redis_link_cache.py` |
| `IClickQueue`, `IClickConsumer` | `clicks/` |
| `IRateLimiter` | `limits/redis_rate_limiter.py` |
| `IPasswordHasher` | `security/argon2_hasher.py` |
| `AbstractIdGenerator` | `id_generation/nanoid_gen.py` |
| `IApiKeyGenRepository` | `repositories/api_key_repo_impl.py` |

`tests/unit/test_architecture.py` fails if an import breaks these rules.

### Where do I change...?

| I want to... | Look in |
| --- | --- |
| Add an endpoint | `presentation/api/v1/`, then a use case in `application/use_cases/` |
| Change a rule, such as when a link expires | `domain/entities/` |
| Change a query | `infrastructure/repositories/` |
| Change a table | `infrastructure/models/`, then a migration in `alembic/versions/` |
| Turn an error into an HTTP answer | `presentation/error_handler.py` |
| Change a limit or setting | `infrastructure/config.py`, or `container.py` for internal limits |
| Add a metric | `infrastructure/observability/metrics.py` |
| Change what is logged about a request | `presentation/middleware/request_context.py` |
| Change an objective or alert | `observability/rules.yaml`, then `make slo-test` |

## 7. The data

### Postgres: the truth

```mermaid
erDiagram
    users |o--o{ short_links : owns
    short_links ||--o{ link_clicks : receives

    users {
        uuid id PK
        varchar email UK
        varchar password_hash "Argon2"
        varchar api_key_hash UK
        boolean is_active
        timestamptz created_at
        timestamptz updated_at
    }
    short_links {
        uuid id PK
        uuid user_id FK "empty if the user is deleted"
        varchar short_code UK "at most 10 characters"
        text original_url
        boolean is_active
        integer click_count "sum of the clicks"
        timestamptz created_at
        timestamptz expires_at "empty means never"
    }
    link_clicks {
        uuid id PK "chosen during the visit"
        uuid link_id FK
        timestamptz clicked_at PK "decides the partition"
        varchar ip_hash "keyed hash, or empty"
        varchar country "not used yet"
        varchar user_agent
    }
```

`link_clicks` is split into one partition per month. The worker creates them three months ahead, and drops those
older than a year; the totals in `short_links` stay ([lesson](learning/06-postgres.md)).

Deleting a user keeps their links, without an owner. Deleting a link deletes its clicks.

### Redis: fast and temporary

| Key | Holds | Disappears |
| --- | --- | --- |
| `link:v2:<code>` | Where a code leads, or that it does not exist | After 5 minutes, or 30 seconds if missing |
| `clicks:v1` | The click queue, at most 100,000 | When the worker has stored them |
| `limit:v1:<limit>:<hash>` | When this visitor's allowance is full again | When it is full |

Only the queue holds something that exists nowhere else, so Redis writes to disk every second and never evicts it.

## 8. When something breaks

| What fails | Visitors with a popular link | Everything else | Clicks |
| --- | --- | --- | --- |
| One API container | Fine | Fine | Safe |
| Worker | Fine | Fine | Wait in the queue |
| Redis | Slower: Postgres answers | Works, without rate limits | Written directly to Postgres |
| Postgres | Fine for up to 5 minutes, from the cache | `503` within a few seconds | Wait in the queue |
| Redis and Postgres | `503` | `503` | Lost |
| Proxy | Down | Down | None arrive |
| The machine | Down | Down | Queued ones may be lost |

The first four were tested under load ([containers](deployment.md#tested-by-breaking-it),
[overload](learning/05-overload.md)). Data is restored from [backups](backups.md), or from their
[copies in another place](offsite-backups.md) if the machine is gone.

## 9. Starting and deploying

One image contains all our code. The command decides whether a container is the API, the worker or the migration.

```mermaid
flowchart LR
    postgres[(Postgres<br/>healthy)]:::data --> migrate[migrate<br/>updates the tables, then exits]:::ours
    migrate --> api[API<br/>healthy]:::ours --> proxy[Proxy]:::tool
    migrate --> worker[Worker]:::ours
    migrate --> backup[Backup]:::tool
    redis[(Redis<br/>healthy)]:::data --> api
    redis --> worker

    classDef ours fill:#dbeafe,stroke:#2563eb,color:#111
    classDef data fill:#dcfce7,stroke:#16a34a,color:#111
    classDef tool fill:#fef9c3,stroke:#ca8a04,color:#111
```

Each part waits for the ones before it. More: [deployment](deployment.md).

### Updating

New code replaces the API containers one at a time. An old one only stops once a new one works.

```mermaid
flowchart LR
    build[Build and<br/>migrate]:::ours --> start[Start one<br/>new container]:::ours --> healthy{Healthy?}:::ours
    healthy -->|yes| stop[Stop one<br/>old container]:::ours
    stop -->|old ones left| start
    stop -->|none left| worker[Replace<br/>the worker]:::ours
    healthy -->|no| keep[Remove it,<br/>keep the old version]:::refuse

    classDef ours fill:#dbeafe,stroke:#2563eb,color:#111
    classDef refuse fill:#fee2e2,stroke:#dc2626,color:#111
```

More: [updating without a pause](learning/08-rolling-updates.md).

### Watching it

All of this is optional and runs beside the service. If it stops, visitors do not notice.

```mermaid
flowchart LR
    api[API]:::ours
    worker[Worker]:::ours
    prometheus[(<b>Prometheus</b><br/>numbers and alerts)]:::tool
    grafana[<b>Grafana</b><br/>dashboard, error budget]:::tool
    jaeger[<b>Jaeger</b><br/>some requests, step by step]:::tool
    watch[<b>Backup watch</b><br/>age of the backups]:::ours
    messages[<b>Alertmanager</b><br/>messages to Telegram]:::tool
    logs[/Logs<br/>one JSON object per line/]:::outside

    prometheus -->|asks every 2 seconds| api
    prometheus -->|asks every 2 seconds| worker
    grafana --> prometheus
    prometheus -->|asks every 2 seconds| watch
    prometheus -->|alerts| messages
    api -->|1% of requests| jaeger
    worker -->|the same requests, later| jaeger
    api -->|failed and slow requests| logs
    worker --> logs

    classDef ours fill:#dbeafe,stroke:#2563eb,color:#111
    classDef tool fill:#fef9c3,stroke:#ca8a04,color:#111
    classDef outside fill:#f3f4f6,stroke:#6b7280,color:#111
```

More: [metrics](metrics.md), [messages](messages.md) and [seeing what happens](learning/07-visibility.md).

## 10. Why it is built this way

| Decision | Instead of | Because | The price |
| --- | --- | --- | --- |
| Count clicks in a worker | In the request | One link went from 300 to 2,200 requests per second | Counts lag by a moment |
| Deliver clicks at least once, with ids | Exactly once | Exactly once is not possible between two systems | An id for each click |
| Redis is optional for redirects | Required | Its outage must not be ours | Two paths to test |
| Refuse work beyond a limit | Let everyone wait | More waiting does not give more answers | Some visitors must retry |
| Split clicks by month | One large table | Old months are dropped in 3 ms | The time is part of the key |
| Hash passwords with slow Argon2 | A fast hash | It protects a stolen database | 177 ms of CPU for each signup |
| Interfaces between layers | Calling Redis and SQL directly | Testable, replaceable | More files |
| Everything on one machine | Kubernetes, microservices | No measurement asks for more yet | One machine can fail |

The code and numbers behind these are in [before and after](before-and-after.md) and [bottlenecks](bottlenecks.md), and the plan is in the [roadmap](../ROADMAP.md).
