"""Tells Prometheus how old the newest backup is, and how many were not copied elsewhere.

A program of its own, because a backup that has stopped working cannot report that itself. It
looks at the names and dates of files, and never inside them.
"""

import os
import re
import signal
import threading
import time
from collections.abc import Iterable, Iterator
from pathlib import Path

from prometheus_client import CollectorRegistry, start_http_server
from prometheus_client.core import GaugeMetricFamily
from prometheus_client.registry import Collector

PORT = 9477
# As in offsite.sh: a copy may take this long before something is wrong.
TIME_TO_SEND_SECONDS = 3600


class BackupCollector(Collector):
    """Looks at the files each time that Prometheus asks."""

    def __init__(self, backups: Path, sent: Path | None, every_hours: float) -> None:
        self._backups = backups
        self._sent = sent
        self._every_hours = every_hours

    def collect(self) -> Iterator[GaugeMetricFamily]:
        times = self._times()
        yield GaugeMetricFamily(
            "backup_newest_timestamp_seconds",
            "When the newest backup was made, or 0 if there is none",
            value=max(times.values(), default=0),
        )
        yield GaugeMetricFamily(
            "backup_interval_seconds", "Time between backups", value=self._every_hours * 3600
        )
        if self._sent is not None:
            late = time.time() - TIME_TO_SEND_SECONDS
            unsent = [
                name
                for name in first_of_each_day(times)
                if times[name] < late and not (self._sent / name).exists()
            ]
            yield GaugeMetricFamily(
                "backups_not_sent",
                "Backups still without the copy elsewhere that they need",
                len(unsent),
            )

    def _times(self) -> dict[str, float]:
        times = {}
        for file in self._backups.glob("*.dump"):
            try:
                times[file.name] = file.stat().st_mtime
            except FileNotFoundError:
                continue  # Deleted between listing and looking, because it was too old.
        return times


def first_of_each_day(names: Iterable[str]) -> list[str]:
    """Pick the ones that offsite.sh sends: dot-url-20270101T001855Z.dump, one for each date."""
    first: dict[str, str] = {}
    for name in sorted(names):
        first.setdefault(name.partition("T")[0], name)
    return list(first.values())


def sent_folder(state: Path, endpoint: str, bucket: str) -> Path | None:
    """Find where offsite.sh remembers what it sent, or nothing if copies are not set up."""
    if not endpoint or not bucket:
        return None
    return state / re.sub(r"[^A-Za-z0-9.-]", "_", f"{endpoint}/{bucket}")


def main() -> None:
    environment = os.environ
    sent = sent_folder(
        Path("/state"), environment["OFFSITE_ENDPOINT"], environment["OFFSITE_BUCKET"]
    )
    registry = CollectorRegistry()
    registry.register(
        BackupCollector(Path("/backups"), sent, float(environment["BACKUP_EVERY_HOURS"]))
    )
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    start_http_server(PORT, registry=registry)
    stop.wait()


if __name__ == "__main__":
    main()
