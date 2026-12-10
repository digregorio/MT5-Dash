"""One-time M15 history backfill for the value-profile 90-day window.

The VP diagnostic only reads cached M15 bars, but the live cache keeps just
~2000 bars (~21 trading days), so every older idea was excluded with
no_profile_bars. This script pages the operational worker's GET_RATES
backwards (``start`` offset) per VP symbol and upserts the closed bars with
``ICT_VP_BARS_KEEP``. Requires the dashboard worker to be running (new code)
so ``GET_RATES`` understands ``start``.

Run: py -3.14 -B scripts/vp_bars_backfill.py [--days 100]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config
from services.operational_bridge import OperationalBridge
from services.storage.sqlite_store import SQLiteStore


def _symbols() -> dict:
    raw = getattr(config, "ICT_VP_SYMBOLS", "{}")
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=100, help="How far back to fill (default: 100)")
    parser.add_argument("--page", type=int, default=1000, help="Bars per GET_RATES page (bridge cap: 1000)")
    args = parser.parse_args()
    started_at = time.monotonic()
    budget_seconds = 900.0

    bridge = OperationalBridge(config.OPERATIONAL_BRIDGE_DIR)
    store = SQLiteStore()
    keep = max(2000, int(getattr(config, "ICT_VP_BARS_KEEP", 10000)))
    total_written = 0
    for symbol in sorted(_symbols()):
        start = 0
        oldest_seen = None
        written = 0
        while True:
            queued = bridge.submit_command(
                "GET_RATES", {"symbol": symbol, "timeframe": "M15", "count": args.page, "start": start}
            )
            result = bridge.wait_for_result(queued["id"], timeout=30.0)
            if result is None:
                print(f"{symbol}: timeout at start={start}", flush=True)
                break
            if not result.get("success"):
                print(f"{symbol}: {result.get('error')} (start={start})", flush=True)
                break
            bars = (result.get("result") or {}).get("bars") or []
            if not bars:
                break
            store.upsert_bars(symbol, "M15", bars, keep=keep)
            written += len(bars)
            total_written += len(bars)
            start += len(bars)
            print(f"{symbol}: start={start} +{len(bars)} bars", flush=True)
            if time.monotonic() - started_at > budget_seconds:
                print(f"{symbol}: budget exceeded, stopping", flush=True)
                break
            if len(bars) < args.page or start >= args.days * 96 + args.page:
                break
        print(f"{symbol}: total +{written} bars upserted", flush=True)
    print(f"done: {total_written} bars total", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
