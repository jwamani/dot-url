"""Find out how much the complete service can handle, and which part gives up first.

Starts a second copy of deploy/compose.yaml, with its own empty database, and removes it again. Stop
your own first with `make stack-down`, because both need the same ports. Requires Docker and wrk,
on Linux. Takes about five minutes; use the computer for nothing else meanwhile.
"""

import json
import os
import subprocess
import sys
import time
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from statistics import mean

import httpx

from loadtests.overload import Result

ROOT = Path(__file__).parents[1]
PROJECT = "dot-url-capacity"
PORT = 8090
BASE_URL = f"http://127.0.0.1:{PORT}"
SCRIPT = Path(__file__).with_name("overload.lua")
LINKS = 200_000
SECONDS = 5
# Mirrored, so that a computer that gets hot and slow does not favour one of them.
REPLICAS = (1, 2, 4, 4, 2, 1)
# Close to the 100 that one container accepts; the same for each, so that only one thing changes.
CONNECTIONS = 96
CONNECTION_STEPS = (4, 16, 64, 128, 192, 400)
POPULAR = ("redirect", "1", "1000")
NEW = ("redirect", "1001", str(LINKS))
SERVICES = ("proxy", "api", "redis", "postgres", "worker")
COMPOSE = (
    *("docker", "compose", "--project-name", PROJECT, "--env-file", "/dev/null"),
    *("--progress", "quiet", "--file", str(ROOT / "deploy/compose.yaml")),
)
ENV = os.environ | {
    "POSTGRES_PASSWORD": "capacity",
    "IP_HASH_KEY": "capacity",
    "HTTP_PORT": f"127.0.0.1:{PORT}",
    "HTTPS_PORT": "127.0.0.1:8453",
    # The limits per visitor would stop the test and not the service.
    "SIGNUPS_PER_HOUR": "100000000",
    "API_CALLS_PER_MINUTE": "100000000",
}


def compose(*arguments: str, replicas: int = 1) -> str:
    return subprocess.run(
        [*COMPOSE, *arguments],
        env=ENV | {"API_REPLICAS": str(replicas)},
        check=True,
        stdout=subprocess.PIPE,
        text=True,
    ).stdout


def start(replicas: int) -> None:
    compose("up", "--detach", "--wait", "proxy", "api", "worker", replicas=replicas)
    time.sleep(2)  # The proxy looks for new containers every second.


def sql(query: str) -> str:
    psql = ("psql", "-U", "dot_url", "-v", "ON_ERROR_STOP=1", "-tAc", query)
    return compose("exec", "-T", "postgres", *psql).strip()


def redis(*command: str) -> str:
    return compose("exec", "-T", "redis", "redis-cli", *command).strip()


def queued() -> int:
    return int(redis("xlen", "clicks:v1"))


def forget_links() -> None:
    scan = "redis-cli --scan --pattern 'link:*' | xargs -r -n 1000 redis-cli unlink >/dev/null"
    compose("exec", "-T", "redis", "sh", "-c", scan)


class Usage:
    """Reads how much CPU time and memory each part has used, from the kernel."""

    def __init__(self) -> None:
        self._groups = {
            service: [
                Path(f"/sys/fs/cgroup/system.slice/docker-{container}.scope")
                for container in compose("ps", "--quiet", "--no-trunc", service).split()
            ]
            for service in SERVICES
        }

    def cpu_seconds(self) -> dict[str, float]:
        return {
            service: sum(int((group / "cpu.stat").read_text().split()[1]) / 1e6 for group in groups)
            for service, groups in self._groups.items()
        }

    def megabytes(self) -> dict[str, float]:
        return {
            service: sum(int((group / "memory.current").read_text()) / 1e6 for group in groups)
            for service, groups in self._groups.items()
        }


def busy_seconds() -> float:
    """Return the CPU time used by the whole computer since it started."""
    ticks = [int(value) for value in Path("/proc/stat").read_text().split("\n")[0].split()[1:]]
    return (sum(ticks[:8]) - ticks[3] - ticks[4]) / os.sysconf("SC_CLK_TCK")


def load(
    connections: int, *arguments: str, seconds: int = SECONDS
) -> tuple[Result, dict[str, float]]:
    """Send as much as possible, and return the answers and the CPU cores that each part used."""
    usage = Usage()
    before, busy = usage.cpu_seconds(), busy_seconds()
    started = time.monotonic()
    threads = min(connections, 4)
    output = subprocess.run(
        [
            *("wrk", f"-t{threads}", f"-c{connections}", f"-d{seconds}s", "--timeout", "5s"),
            *("-s", str(SCRIPT), BASE_URL, "--", "patient", *arguments),
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    elapsed = time.monotonic() - started
    after = usage.cpu_seconds()
    cores = {service: (after[service] - before[service]) / elapsed for service in SERVICES}
    cores["computer"] = (busy_seconds() - busy) / elapsed
    line = next(line for line in output.splitlines() if line.startswith("RESULT "))
    return Result.model_validate(json.loads(line.removeprefix("RESULT "))), cores


def show(name: str, runs: list[tuple[Result, dict[str, float]]]) -> None:
    results = [result for result, _ in runs]
    rates = ", ".join(f"{result.good / result.seconds:,.0f}" for result in results)
    cores = " | ".join(f"{mean(used[part] for _, used in runs):.1f}" for part in runs[0][1])
    print(
        f"| {name} | {rates} | {mean(r.p50_ms for r in results):.0f} ms "
        f"| {mean(r.p99_ms for r in results):.0f} ms | {sum(r.refused for r in results)} "
        f"| {sum(r.failed for r in results)} | {cores} |",
        flush=True,
    )


def heading(title: str) -> None:
    print(f"\n{title}\n\n| | Good/s | p50 | p99 | Refused | Failed | ", end="")
    print(" | ".join((*SERVICES, "computer")), "|\n|" + " --- |" * (len(SERVICES) + 7), flush=True)


def wait_for_worker() -> None:
    deadline = time.monotonic() + 60
    while queued() and time.monotonic() < deadline:
        time.sleep(0.2)


def measure_scaling() -> None:
    runs: dict[tuple[str, int], list[tuple[Result, dict[str, float]]]] = defaultdict(list)
    for replicas in REPLICAS:
        start(replicas)
        load(CONNECTIONS, *POPULAR, seconds=2)  # Warm up, and fill the cache.
        runs["popular links", replicas].append(load(CONNECTIONS, *POPULAR))
        wait_for_worker()
        forget_links()
        runs["new links", replicas].append(load(CONNECTIONS, *NEW))
        wait_for_worker()
    heading(f"More containers ({CONNECTIONS} connections, two runs)")
    for (name, replicas), results in sorted(runs.items(), key=lambda run: (run[0][0], run[0][1])):
        show(f"{name}, {replicas} API", results)


def measure_crowds() -> None:
    start(2)
    load(CONNECTIONS, *POPULAR, seconds=2)
    heading("More visitors (popular links, 2 API containers)")
    for connections in CONNECTION_STEPS:
        show(f"{connections} connections", [load(connections, *POPULAR)])
        wait_for_worker()


def measure_writing() -> None:
    heading("Writing (2 API containers)")
    account = {"email": "owner@example.com", "password": "long-password"}
    key = httpx.post(f"{BASE_URL}/api/users", json=account).raise_for_status().json()["api_key"]
    show("creating links, 32 connections", [load(32, "create", key) for _ in range(2)])
    show("signing up, 4 connections", [load(4, "signup", run) for run in ("a", "b")])


def measure_worker() -> None:
    wait_for_worker()
    compose("stop", "worker")
    load(CONNECTIONS, *POPULAR, seconds=10)
    waiting = queued()
    compose("start", "worker")
    while queued() == waiting:
        time.sleep(0.05)
    started, usage = time.monotonic(), Usage()
    first, before = queued(), usage.cpu_seconds()
    while (left := queued()) > first * 0.1:
        time.sleep(0.05)
    elapsed = time.monotonic() - started
    after = usage.cpu_seconds()
    cores = {part: (after[part] - before[part]) / elapsed for part in ("worker", "postgres")}
    print(
        f"\nThe worker stored {(first - left) / elapsed:,.0f} clicks per second from a queue of "
        f"{waiting:,}, using {cores['worker']:.1f} cores, and Postgres {cores['postgres']:.1f}."
    )


def measure_space() -> None:
    wait_for_worker()
    clicks = int(sql("SELECT count(*) FROM link_clicks"))
    parts = "pg_partition_tree('link_clicks') WHERE isleaf"
    click_bytes = int(sql(f"SELECT sum(pg_total_relation_size(relid)) FROM {parts}"))  # noqa: S608
    links = int(sql("SELECT count(*) FROM short_links"))
    link_bytes = int(sql("SELECT pg_total_relation_size('short_links')"))
    memory = ", ".join(f"{part} {used:.0f} MB" for part, used in Usage().megabytes().items())
    print(f"\n{clicks:,} clicks take {click_bytes / clicks:.0f} bytes each on disk, ", end="")
    print(f"and {links:,} links {link_bytes / links:.0f} bytes each.\nMemory at the end: {memory}.")


@contextmanager
def second_copy() -> Iterator[None]:
    compose("build", "--quiet", "migrate")
    try:
        start(1)
        sql(
            "INSERT INTO short_links (id, short_code, original_url) "  # noqa: S608
            "SELECT gen_random_uuid(), 'c' || n, 'https://example.com/' || n "
            f"FROM generate_series(1, {LINKS}) AS n"
        )
        sql("VACUUM ANALYZE short_links")
        yield
    finally:
        # Only what this file started: the project has a name of its own.
        compose("down", "--volumes", "--timeout", "5")


def main() -> int:
    if subprocess.run(
        ["docker", "ps", "--quiet", "--filter", "label=com.docker.compose.project=dot-url"],
        check=True,
        capture_output=True,
    ).stdout:
        raise SystemExit("Your own copy is running. Stop it first with: make stack-down")
    with second_copy():
        measure_scaling()
        measure_crowds()
        measure_writing()
        measure_worker()
        measure_space()
    return 0


if __name__ == "__main__":
    sys.exit(main())
