"""Record the release-store reading behind every Economic Heatmap row.

The store is live and untracked, so a test that reads it would change every
time a release is mined.  This script freezes the *measurement* instead: for one
``as_of`` day it records, per store key, the reading the page used (date,
actual, forecast, previous), plus the per-region status counts/ranks that the
service derived from those readings.  ``tests/test_economic_heatmaps_store_overlay.py``
replays the fixture, so a regression in the matching/vintage/revision logic
fails deterministically without depending on the current store.

Usage:
    py scripts/snapshot_heatmap_store_overlay.py                 # as_of today
    py scripts/snapshot_heatmap_store_overlay.py --as-of 2026-10-21
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from api import economic_heatmap_service as service  # noqa: E402 - needs ROOT on sys.path
OUT = ROOT / "fixtures" / "economic_heatmap_reference" / "store_overlay.json"
STATUSES = ("match", "revised", "vintage", "newer", "missing", "unmapped", "empty")


def _expected_block(table: dict) -> dict:
    return {
        "rows_with_store": table["coverage"]["rows_with_store"],
        "impact_pairs_verified": table["coverage"]["impact_pairs_verified"],
        "ranks": {
            status: [row["rank"] for row in table["rows"] if row["status"] == status]
            for status in STATUSES
        },
    }


def snapshot(as_of: str) -> dict:
    readings: dict[str, dict | None] = {}
    expected: dict[str, dict] = {}
    for region in service.REGIONS:
        payload = service.release_table(region, as_of=as_of)
        for row in payload["rows"]:
            if row["key"]:
                readings[row["key"]] = row["live"]
        expected[region] = _expected_block(payload)
    return {
        "as_of": as_of,
        "note": (
            "Recorded from the release store on the as_of day. The test replays "
            "these readings through release_table(), so it locks the matching/"
            "vintage/revision classification, not the live store contents."
        ),
        "readings": readings,
        "expected": expected,
    }


def reclassify(payload: dict) -> dict:
    """Replay the payload's own readings through the current rules.

    A classification change (the ``newer``/``revised`` order, the vintage
    window) moves ``expected`` but not the frozen readings, so the recount
    rewrites only that block — the measurement basis never drifts toward the
    current store.
    """
    original = service._live
    service._live = lambda key, as_of: payload["readings"].get(key)
    try:
        expected = {
            region: _expected_block(service.release_table(region, as_of=payload["as_of"]))
            for region in service.REGIONS
        }
    finally:
        service._live = original
    return {**payload, "expected": expected}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--as-of", default=date.today().isoformat(),
                        help="ISO date of the measurement (default: today)")
    parser.add_argument("--reclassify", action="store_true",
                        help="replay the written fixture's own readings through the current "
                             "rules and rewrite only its expected block")
    args = parser.parse_args()
    if args.reclassify:
        payload = reclassify(json.loads(OUT.read_text(encoding="utf-8")))
    else:
        payload = snapshot(args.as_of)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for region, expected in payload["expected"].items():
        counts = ", ".join(f"{status}={len(ranks)}" for status, ranks in expected["ranks"].items() if ranks)
        print(f"{region}: rows_with_store={expected['rows_with_store']} "
              f"impacts_verified={expected['impact_pairs_verified']} ({counts})")
    print(f"wrote {OUT.relative_to(ROOT)} ({len(payload['readings'])} store readings, "
          f"as_of {payload['as_of']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
