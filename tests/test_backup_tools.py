"""Backup/restore tooling contract (T3.8/T3.9): verified online backup with
sha256 manifest, snapshot-total invariant CSV with decrease alert, and a
restore check that proves a backup opens and matches live counts."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

from backup_ops_db import backup_db, check_total_not_decreased
from restore_check import restore_check
from services.storage.sqlite_store import SQLiteStore


def _source_db(path: Path, n: int = 3) -> SQLiteStore:
    store = SQLiteStore(path)
    for i in range(n):
        store.append_snapshot({
            "timestamp": f"2026-03-02T10:00:0{i}", "profit": float(i),
            "account": {"account_key": "A:1:s"}, "positions": [],
        })
    return store


def test_backup_db_verified_with_manifest_and_total_csv(tmp_path):
    src = tmp_path / "live.sqlite"
    _source_db(src)
    dest_dir = tmp_path / "backups"
    result = backup_db(src, dest_dir)
    assert result["integrity"] == "ok"
    assert result["snapshots_total"] == 3
    assert result["alert"] is False
    backup_file = Path(result["backup_path"])
    assert backup_file.exists()
    assert (dest_dir / (backup_file.name + ".sha256")).exists()
    csv_lines = (tmp_path / "integrity" / "snapshots_total.csv").read_text(encoding="utf-8").splitlines()
    assert csv_lines[-1].endswith(",3")


def test_total_decrease_is_flagged(tmp_path):
    csv_path = tmp_path / "snapshots_total.csv"
    assert check_total_not_decreased(csv_path, 100) is True
    assert check_total_not_decreased(csv_path, 90) is False
    assert check_total_not_decreased(csv_path, 100) is True


def test_restore_check_opens_backup_and_matches_counts(tmp_path):
    src = tmp_path / "live.sqlite"
    _source_db(src, n=4)
    dest_dir = tmp_path / "backups"
    result = backup_db(src, dest_dir)
    check = restore_check(Path(result["backup_path"]), src)
    assert check["ok"] is True
    assert check["backup_count"] == check["live_count"] == 4
    assert check["backup_min_ts"] == check["live_min_ts"]
