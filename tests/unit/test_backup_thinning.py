"""Tests for which backups are deleted. A mistake here would only show when one is needed."""

import os
import subprocess
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path

SCRIPT = Path(__file__).parents[2] / "deploy/backup.sh"
# In the middle of a period, so that no backup is exactly as old as a limit.
NEWEST = datetime.now(UTC).replace(microsecond=0) - timedelta(hours=3)


def _backup(folder: Path, made: datetime) -> Path:
    file = folder / f"dot-url-{made:%Y%m%dT%H%M%SZ}.dump"
    file.touch()
    os.utime(file, (made.timestamp(), made.timestamp()))
    return file


def _thin(folder: Path) -> list[datetime]:
    environment = {"PATH": os.environ["PATH"], "BACKUP_DIR": str(folder), "BACKUP_KEEP_DAYS": "14"}
    subprocess.run(["/bin/sh", str(SCRIPT), "thin"], env=environment, check=True)  # noqa: S603
    return sorted(
        datetime.strptime(file.name, "dot-url-%Y%m%dT%H%M%SZ.dump").replace(tzinfo=UTC)
        for file in folder.glob("*.dump")
    )


def test_keeps_all_of_two_days_and_then_one_a_day(tmp_path: Path) -> None:
    for number in range(4 * 30):
        _backup(tmp_path, NEWEST - timedelta(hours=6 * number))

    kept = _thin(tmp_path)

    now = datetime.now(UTC)
    recent = [made for made in kept if now - made < timedelta(days=2)]
    older = [made for made in kept if now - made >= timedelta(days=2)]
    assert len(recent) == 8
    # Depends on the time of day: the limits rarely fall on midnight.
    assert 11 <= len(older) <= 13
    assert len({made.date() for made in older}) == len(older)
    assert now - kept[0] < timedelta(days=14)
    assert all(later - earlier < timedelta(hours=30) for earlier, later in pairwise(kept))


def test_stays_at_about_twenty_while_weeks_go_by(tmp_path: Path) -> None:
    """In real life it runs after each backup, and not once after a month."""
    times = [NEWEST - timedelta(hours=6 * number) for number in reversed(range(4 * 30))]
    for number, today in enumerate(times):
        _backup(tmp_path, today)
        # The script reads the real clock, so the files get older instead.
        for file in tmp_path.iterdir():
            made = datetime.strptime(file.name, "dot-url-%Y%m%dT%H%M%SZ.dump").replace(tzinfo=UTC)
            pretended = (made + (NEWEST - today)).timestamp()
            os.utime(file, (pretended, pretended))

        kept = _thin(tmp_path)

        assert kept[-8:] == times[max(0, number - 7) : number + 1]
        assert all(later - earlier < timedelta(hours=30) for earlier, later in pairwise(kept))
        if number >= 4 * 14:
            assert 19 <= len(kept) <= 21
            assert timedelta(days=12.5) < today - kept[0] < timedelta(days=14)


def test_the_only_backup_of_a_day_stays(tmp_path: Path) -> None:
    only = _backup(tmp_path, NEWEST - timedelta(days=9))
    newest = _backup(tmp_path, NEWEST)

    _thin(tmp_path)

    assert only.exists()
    assert newest.exists()


def test_other_files_are_left_alone(tmp_path: Path) -> None:
    long_ago = (NEWEST - timedelta(days=5)).timestamp()
    for name in ("notes.txt", "before-the-big-change.dump"):
        (tmp_path / name).touch()
        os.utime(tmp_path / name, (long_ago, long_ago))

    subprocess.run(  # noqa: S603
        ["/bin/sh", str(SCRIPT), "thin"],
        env={"PATH": os.environ["PATH"], "BACKUP_DIR": str(tmp_path)},
        check=True,
    )

    assert len(list(tmp_path.iterdir())) == 2
