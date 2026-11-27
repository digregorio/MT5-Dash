"""Reproducible synthetic feed/SQL benchmark. Never opens the operational DB.

Run: py -3.14 -B scripts/benchmark_ict_feed.py --rows 20000 100000
"""
from __future__ import annotations

import argparse
from contextlib import closing
import json
from pathlib import Path
import statistics
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services.storage.sqlite_store import SQLiteStore


def benchmark(size):
    with tempfile.TemporaryDirectory(prefix="ict-feed-") as directory:
        store = SQLiteStore(Path(directory) / "synthetic.sqlite")
        with closing(store._connect()) as conn:
            conn.execute("BEGIN")
            conn.executemany("INSERT INTO alerts(alert_key,type,symbol,canonical_symbol,score,created_at,payload) VALUES(?,?,?,?,?,?,?)",
                             ((f"bench:{n}", "IDEA_ARMED" if n % 10 == 0 else "SWEEP_DETECTED",
                               f"BROKER{n % 23}", f"ASSET{n % 23}", n % 101, "2026-11-27T10:00:00",
                               json.dumps({"message": "synthetic", "type": "IDEA_ARMED" if n % 10 == 0 else "SWEEP_DETECTED"})) for n in range(size)))
            conn.execute("COMMIT")
            for name, filters in [("ideas", {"category": "ideas"}), ("structure", {"category": "structure"}),
                                  ("type", {"alert_type": "SWEEP_DETECTED"}), ("symbol", {"symbol": "ASSET7"})]:
                where, params = store._alert_filter(**filters, snapshot_id=size)
                source = store._alert_source(**filters)
                plans = {}
                for operation, sql in [("count", f"SELECT COUNT(*) FROM {source} {where}"),
                                       ("page", f"SELECT id,payload FROM {source} {where} ORDER BY id DESC LIMIT 50 OFFSET 500")]:
                    plans[operation] = [row[3] for row in conn.execute("EXPLAIN QUERY PLAN " + sql, params)]
                samples = []
                for _ in range(7):
                    start = time.perf_counter()
                    store.alerts_page(**filters, limit=50, offset=500, snapshot_id=size)
                    samples.append((time.perf_counter() - start) * 1000)
                print(json.dumps({"rows": size, "query": name, "median_ms": round(statistics.median(samples), 3), "plans": plans}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, nargs="+", default=[20000, 100000])
    for size in parser.parse_args().rows:
        benchmark(size)
