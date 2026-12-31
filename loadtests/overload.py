"""Measure what visitors get while the service has more to do than it can handle.

Each scenario adds one kind of trouble. "Good" answers per second and their waiting time matter;
a quick refusal is much better than a slow answer or none. Clients wait a second after a refusal,
except where the scenario says otherwise. Requires Docker and wrk.
"""

import json
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from pydantic import BaseModel
from testcontainers.community.postgres import PostgresContainer
from testcontainers.community.redis import RedisContainer

from loadtests.redirects import (
    BASE_URL,
    LINKS,
    disposable_services,
    running_app,
    running_worker,
)

SECONDS = 5
SCRIPT = Path(__file__).with_suffix(".lua")
POPULAR = ("redirect", "2", "1001")
# Two halves, because links used by one scenario are cached for the next.
NEW = ("redirect", "1002", str(LINKS // 2))
MORE_NEW = ("redirect", str(LINKS // 2 + 1), str(LINKS))


class Result(BaseModel):
    good: int
    refused: int
    failed: int
    seconds: float
    p50_ms: float
    p99_ms: float


def start(connections: int, *arguments: str, patient: bool = True) -> subprocess.Popen[str]:
    clients = "patient" if patient else "impatient"
    # The timeout is how long wrk waits before it counts a request as failed.
    command = ["wrk", "-t2", f"-c{connections}", f"-d{SECONDS}s", "--timeout", "5s"]
    return subprocess.Popen(
        [*command, "-s", str(SCRIPT), BASE_URL, "--", clients, *arguments],
        stdout=subprocess.PIPE,
        text=True,
    )


def report(name: str, process: subprocess.Popen[str]) -> None:
    output, _ = process.communicate(timeout=SECONDS + 30)
    line = next(line for line in output.splitlines() if line.startswith("RESULT "))
    result = Result.model_validate(json.loads(line.removeprefix("RESULT ")))
    print(
        f"| {name} | {result.good / result.seconds:.0f} | {result.refused / result.seconds:.0f} "
        f"| {result.failed} | {result.p50_ms:.0f} ms | {result.p99_ms:.0f} ms |",
        flush=True,
    )


@contextmanager
def frozen(service: PostgresContainer | RedisContainer) -> Iterator[None]:
    """Stop a service from answering while its connections stay open, as in a disk stall."""
    container = service.get_wrapped_container()
    container.pause()
    try:
        yield
    finally:
        container.unpause()


def main() -> int:
    with (
        disposable_services() as services,
        running_app(services.env),
        running_worker(services.env),
    ):
        print("| Scenario | Good/s | Refused/s | Failed | p50 | p99 |")
        print("| --- | --- | --- | --- | --- | --- |")
        start(50, *POPULAR).communicate()  # Fills the cache.
        report("Popular links, 50 connections", start(50, *POPULAR))
        report("Popular links, 1,000 connections", start(1000, *POPULAR))
        report("The same, ignoring Retry-After", start(1000, *POPULAR, patient=False))
        report("New links, 1,000 connections", start(1000, *NEW))
        time.sleep(3)  # Let the backlog of the previous scenario drain.

        signups = start(200, "signup")
        report("Popular links during a signup flood", start(20, *POPULAR))
        report("The signup flood itself", signups)
        time.sleep(3)

        with frozen(services.postgres):
            uncached = start(50, *MORE_NEW)
            report("Popular links, Postgres frozen", start(20, *POPULAR))
            report("New links, Postgres frozen", uncached)
        time.sleep(2)
        report("Popular links, Postgres back", start(50, *POPULAR))
        with frozen(services.redis):
            report("Popular links, Redis frozen", start(50, *POPULAR))
        time.sleep(2)
        report("Popular links, Redis back", start(50, *POPULAR))
    return 0


if __name__ == "__main__":
    sys.exit(main())
