"""Freeze one FXSSI Current Ratio book for the test suite.

FXSSI needs no key, so blanking credentials (``conftest.py``) does not keep the
crowd column offline: the suite used to read whatever book the feed — or its
24-hour disk copy — held at run time, which is why a pinned Top Setups count
moved by one cell between two runs on the same day. This script parses the
worker's disk copy of the page (``data/cache/feeds/fxssi_current_ratio.cache``)
into ``fixtures/crowd_reference/fxssi_book.json``; ``conftest.py`` serves that
book to every adapter, so a measurement pinned in a test can only move when the
code moves.

Usage::

    py scripts/snapshot_fxssi_book.py            # write the fixture
    py scripts/snapshot_fxssi_book.py --print    # stdout only
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from providers.sentiment import parse_fxssi  # noqa: E402

CACHE = ROOT / "data" / "cache" / "feeds" / "fxssi_current_ratio.cache"
OUT = ROOT / "fixtures" / "crowd_reference" / "fxssi_book.json"


def build() -> dict:
    payload = json.loads(CACHE.read_text(encoding="utf-8"))
    observed = datetime.fromtimestamp(float(payload["stored_at"]), tz=timezone.utc).isoformat()
    readings = parse_fxssi(payload["body"], observed)
    if not readings:
        raise SystemExit("the cached FXSSI page parsed to no reading")
    return {
        "source": "FXSSI Current Ratio (worker disk copy)",
        "observed_at": observed,
        "note": (
            "Frozen crowd book for the test suite. It is the disk copy the worker held when the "
            "22/10/2026 captures were measured; it is not a reference print and no page serves it."
        ),
        "book": {
            symbol: {"long_pct": item.long_pct, "short_pct": item.short_pct, "source_signal": item.source_signal}
            for symbol, item in sorted(readings.items())
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--print", dest="print_only", action="store_true")
    args = parser.parse_args()
    payload = build()
    text = json.dumps(payload, ensure_ascii=False, indent=1) + "\n"
    if args.print_only:
        print(text)
    else:
        OUT.write_text(text, encoding="utf-8")
        print(f"fxssi book  {OUT.relative_to(ROOT)} · {len(payload['book'])} symbols · observed {payload['observed_at']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
