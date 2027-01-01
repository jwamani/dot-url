"""Tests for what Prometheus hears about the backups."""

import os
import time
from pathlib import Path

from prometheus_client import CollectorRegistry

from deploy.backup_metrics import BackupCollector, sent_folder

HOUR = 3600


def _backup(folder: Path, name: str, hours_old: float) -> float:
    made = time.time() - hours_old * HOUR
    (folder / name).touch()
    os.utime(folder / name, (made, made))
    return made


def _registry(backups: Path, sent: Path | None) -> CollectorRegistry:
    registry = CollectorRegistry()
    registry.register(BackupCollector(backups, sent, every_hours=6))
    return registry


def test_reports_the_newest_complete_backup(tmp_path: Path) -> None:
    _backup(tmp_path, "old.dump", 12)
    newest = _backup(tmp_path, "new.dump", 2)
    _backup(tmp_path, "unfinished.partial", 0)

    reported = _registry(tmp_path, None).get_sample_value("backup_newest_timestamp_seconds")

    assert reported is not None
    assert abs(reported - newest) < 1


def test_no_backup_at_all_looks_very_old_and_not_missing(tmp_path: Path) -> None:
    registry = _registry(tmp_path, None)

    assert registry.get_sample_value("backup_newest_timestamp_seconds") == 0


def test_counts_only_the_first_of_each_day_and_only_if_late(tmp_path: Path) -> None:
    backups, sent = tmp_path / "backups", tmp_path / "sent"
    backups.mkdir()
    sent.mkdir()
    _backup(backups, "dot-url-20270101T000000Z.dump", 40)
    (sent / "dot-url-20270101T000000Z.dump").touch()
    _backup(backups, "dot-url-20270102T000000Z.dump", 16)  # Forgotten.
    _backup(backups, "dot-url-20270102T060000Z.dump", 10)  # Not the first of its day.
    _backup(backups, "dot-url-20270103T000000Z.dump", 0.5)  # Still has time.

    assert _registry(backups, sent).get_sample_value("backups_not_sent") == 1


def test_says_nothing_about_copies_that_are_not_set_up(tmp_path: Path) -> None:
    assert sent_folder(tmp_path, endpoint="", bucket="") is None
    assert _registry(tmp_path, None).get_sample_value("backups_not_sent") is None


def test_folder_has_the_same_name_as_in_the_script(tmp_path: Path) -> None:
    folder = sent_folder(tmp_path, "http://offsite-storage:9000", "dot-url-backups")

    assert folder == tmp_path / "http___offsite-storage_9000_dot-url-backups"
