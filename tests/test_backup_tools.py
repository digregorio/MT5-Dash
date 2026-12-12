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


def test_total_decrease_is_flagged_against_historical_max(tmp_path):
    csv_path = tmp_path / "snapshots_total.csv"
    assert check_total_not_decreased(csv_path, 1000) is True
    assert check_total_not_decreased(csv_path, 400) is False
    # Still below the historical max: must keep alerting, not re-baseline.
    assert check_total_not_decreased(csv_path, 400) is False
    assert check_total_not_decreased(csv_path, 1000) is True
    assert check_total_not_decreased(csv_path, 1001) is True


def test_backup_missing_source_raises_instead_of_creating_empty_db(tmp_path):
    import pytest

    with pytest.raises(FileNotFoundError):
        backup_db(tmp_path / "does-not-exist.sqlite", tmp_path / "backups")


def test_backup_cli_exits_nonzero_when_total_decreased(tmp_path):
    import subprocess
    import sys
    from pathlib import Path

    src = tmp_path / "live.sqlite"
    _source_db(src, n=3)
    dest_dir = tmp_path / "backups"
    integrity = tmp_path / "integrity"
    integrity.mkdir(parents=True)
    (integrity / "snapshots_total.csv").write_text("2026-12-11T00:00:00,9999\n", encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(Path(__file__).resolve().parent.parent / "tools" / "backup_ops_db.py"),
         "--source", str(src), "--dest-dir", str(dest_dir)],
        capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 1, result.stdout + result.stderr


def test_restore_check_opens_backup_and_matches_counts(tmp_path):
    src = tmp_path / "live.sqlite"
    _source_db(src, n=4)
    dest_dir = tmp_path / "backups"
    result = backup_db(src, dest_dir)
    check = restore_check(Path(result["backup_path"]), src)
    assert check["ok"] is True
    assert check["backup_count"] == check["live_count"] == 4
    assert check["backup_min_ts"] == check["live_min_ts"]


def test_restore_check_detects_sha_sidecar_mismatch(tmp_path):
    src = tmp_path / "live.sqlite"
    _source_db(src, n=2)
    dest_dir = tmp_path / "backups"
    result = backup_db(src, dest_dir)
    backup_file = Path(result["backup_path"])
    (dest_dir / (backup_file.name + ".sha256")).write_text("0" * 64 + f"  {backup_file.name}\n", encoding="utf-8")
    check = restore_check(backup_file, src)
    assert check["ok"] is False
    assert check["sha_ok"] is False
