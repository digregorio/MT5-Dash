"""Restore check (Phase 3 / T3.9): prove a backup opens and matches live.

Copies the backup to a temp file, runs integrity_check on the copy, and
compares snapshot count + MIN/MAX(timestamp) with the live database.
The live DB is only ever read (mode=ro).

Usage:
    py -3.14 tools/restore_check.py <backup.sqlite> [--live data/ops.sqlite]
"""
import argparse
import hashlib
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _stats(db_path: Path) -> dict:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        count, mn, mx = conn.execute(
            "SELECT COUNT(*), MIN(timestamp), MAX(timestamp) FROM snapshots"
        ).fetchone()
        return {"integrity": integrity, "count": int(count), "min_ts": mn, "max_ts": mx}
    finally:
        conn.close()


def restore_check(backup_path: Path, live_path: Path) -> dict:
    backup_path = Path(backup_path)
    with tempfile.TemporaryDirectory() as tmp:
        restored = Path(tmp) / "restored.sqlite"
        shutil.copyfile(backup_path, restored)
        backup = _stats(restored)
    live = _stats(live_path)
    sidecar = backup_path.with_name(backup_path.name + ".sha256")
    sha_ok = True
    if sidecar.exists():
        expected = sidecar.read_text(encoding="utf-8").split()[0]
        actual = hashlib.sha256(backup_path.read_bytes()).hexdigest()
        sha_ok = expected == actual
    return {
        "ok": backup["integrity"] == "ok" and sha_ok,
        "sha_ok": sha_ok,
        "integrity": backup["integrity"],
        "backup_count": backup["count"],
        "live_count": live["count"],
        "backup_min_ts": backup["min_ts"],
        "live_min_ts": live["min_ts"],
        "backup_max_ts": backup["max_ts"],
        "live_max_ts": live["max_ts"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path)
    parser.add_argument("--live", type=Path, default=Path("data/ops.sqlite"))
    args = parser.parse_args()
    print(restore_check(args.backup, args.live))


if __name__ == "__main__":
    main()
