"""Synthetic benchmark: list_snapshots (payload) vs list_curve (columns).

Builds a throwaway store with 500 snapshots x 59 positions (the grid shape
behind the 15 MB /api/history response of 2026-12-11) and times both reads.
Informational only; never touches data/ops.sqlite. Run:

    py -3.14 tools/bench_history_curve.py
"""
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services.storage.sqlite_store import SQLiteStore


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        store = SQLiteStore(Path(tmp) / "bench.sqlite")
        positions = [
            {"ticket": 1000 + i, "symbol": "BTCUSD", "type": "Sell", "volume": 0.05,
             "price_open": 46000.0, "price_current": 46100.0, "profit": -1.25,
             "swap": 0.0, "tick_size": 0.01, "tick_value": 0.01, "digits": 2,
             "comment": "", "sl": 0.0, "tp": 0.0, "magic": 0}
            for i in range(59)
        ]
        for i in range(500):
            store.append_snapshot({
                "timestamp": f"2026-12-11T10:{i // 60:02d}:{i % 60:02d}",
                "profit": -10.0 + i * 0.01, "equity": 990.0 + i * 0.01,
                "balance": 1000.0,
                "account": {"account_key": "A:1:server"},
                "positions": positions,
            })

        def timed(fn):
            start = time.perf_counter()
            rows = fn()
            return rows, (time.perf_counter() - start) * 1000

        full, ms_full = timed(lambda: store.list_snapshots(limit=500))
        curve, ms_curve = timed(lambda: store.list_curve(limit=500))
        payload_bytes = store._rows("SELECT COALESCE(SUM(LENGTH(payload)),0) AS n FROM snapshots")[0]["n"]
        print(f"rows: {len(full)} payloads total: {payload_bytes} B")
        print(f"list_snapshots(500): {ms_full:8.2f} ms")
        print(f"list_curve(500):     {ms_curve:8.2f} ms")
        print(f"sample curve row: {curve[0]}")


if __name__ == "__main__":
    main()
