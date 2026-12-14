"""Snapshot retention contract (zero-loss, operator decision R1).

Regression for D-01 (2026-12-11 review): append_snapshot used to trim to the
newest 10,000 rows every 500 inserts, silently deleting account history.
The default must never trim.
"""
from services.storage.sqlite_store import SQLiteStore


def _count(store) -> int:
    return store._rows("SELECT COUNT(*) AS n FROM snapshots")[0]["n"]


def test_append_snapshot_never_trims_by_default(tmp_path):
    # 10,500 rows crosses the old 10,000 cap and a trim boundary (every 500
    # inserts) while keeping the per-insert-connection cost tolerable.
    store = SQLiteStore(tmp_path / "ops.sqlite")
    for i in range(10500):
        store.append_snapshot({
            "timestamp": f"2026-03-02T10:{i // 60:02d}:{i % 60:02d}.{i:06d}",
            "profit": i, "equity": 100 + i, "balance": 100,
            "account": {"account_key": "A:1:s"}, "positions": [],
        })
    assert _count(store) == 10500
