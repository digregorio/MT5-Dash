"""Diff harness: clone Top Setups table vs the reference golden snapshot.

Usage (from the project root)::

    py scripts/tools/top_setups_diff.py            # fixture mode (hermetic)
    py scripts/tools/top_setups_diff.py --live     # whatever the .env enables
    py scripts/tools/top_setups_diff.py --live --golden path/to/snapshot.json

Prints, per factor column, how many of the 54 reference rows match the golden
mark, plus Score/Bias agreement and the rows missing on either side. The
default golden is ``fixtures/contracts/v1/top_setups_reference.json`` — the
snapshot of ``pages/Top Setups.html`` captured 2026-10-20 01:10; ``--golden``
points the same harness at a later capture (the 23:41 snapshot keeps the
macro columns frozen and moves only trend/crowd). A live run will naturally
diverge where market data moved since the capture, so read the per-column
rates as *rule* precision, not data freshness.

The module is a tool, not a test: ``tests/test_top_setups_reference.py`` locks
the same numbers at their measured values.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

DEFAULT_GOLDEN = ROOT / "fixtures" / "contracts" / "v1" / "top_setups_reference.json"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="use the configured providers instead of fixtures")
    parser.add_argument("--cached", action="store_true",
                        help="read the worker's persisted table instead of recomputing it")
    parser.add_argument("--golden", default=str(DEFAULT_GOLDEN),
                        help="golden snapshot JSON (default: the canonical fixture)")
    args = parser.parse_args()
    golden_payload = json.loads(Path(args.golden).read_text(encoding="utf-8"))
    columns = golden_payload["columns"]
    if not args.live:
        for key in ("MARKET_DATA_API_KEY", "FRED_API_KEY", "SENTIMENT_API_KEY", "OPTIONS_API_KEY"):
            os.environ[key] = ""
        os.environ.setdefault("OPTIONS_PROVIDER", "tradier")
        import config
        config.MARKET_DATA_API_KEY = None
        config.FRED_API_KEY = None
        config.OPTIONS_API_KEY = None
        # Blank keys alone are not hermetic: a provider flag left on lets the
        # services read the last-good caches this machine persisted, which is
        # not the same measurement the test suite (fixture backbone) records.
        config.LIVE_PROVIDER_ENABLED = False
        # FXSSI is keyless: freeze the same crowd book conftest serves, so the
        # harness and tests/test_top_setups_captures.py print the same numbers.
        from providers import sentiment
        sentiment.freeze_adapters(json.loads(
            (ROOT / "fixtures" / "crowd_reference" / "fxssi_book.json").read_text(encoding="utf-8")))

    # The listed-options crowd reads the worker's collected chain volumes, and
    # the worker merges intraday points into that store: unfrozen, two runs an
    # hour apart could flip one crowd cell (D-12, D-45). Freeze those books too
    # — including on --live, where the noise was measured.
    from api import options_service
    options_service.freeze_options_books(json.loads(
        (ROOT / "fixtures" / "crowd_reference" / "options_books.json").read_text(encoding="utf-8")))

    from api.scorecard_service import get_top_setups

    # The table the worker persisted is a snapshot of an older code state; the
    # harness must diff the code as it is now, so it recomputes unless the
    # caller explicitly asks for the persisted artifact.
    rows = get_top_setups(limit=500, refresh=not args.cached)["rows"]
    golden_rows = golden_payload["rows"]
    ours = {row.get("display_name") or row["symbol"]: row for row in rows}

    print(f"reference rows: {len(golden_rows)} | clone rows: {len(ours)}")
    missing = sorted(set(golden_rows) - set(ours))
    extra = sorted(set(ours) - set(golden_rows))
    if missing:
        print("missing in clone:", ", ".join(missing))
    if extra:
        print("extra in clone:", ", ".join(extra))

    score_match = bias_match = cells_match = cells_total = 0
    per_column = {key: 0 for key in columns}
    for name, golden in golden_rows.items():
        row = ours.get(name)
        if row is None:
            continue
        score_match += int(row["score"] == golden["score"])
        bias_match += int(row["bias"] == golden["bias"])
        for key in columns:
            value = (row["cells"].get(key) or {}).get("value")
            cells_total += 1
            if value == golden[key]:
                per_column[key] += 1
                cells_match += 1

    common = len(set(golden_rows) & set(ours))
    print(f"\ncommon rows: {common}")
    print(f"score match: {score_match}/{common} · bias match: {bias_match}/{common}")
    print(f"cell match: {cells_match}/{cells_total}")
    print("\nper column:")
    for key in columns:
        print(f"  {key:12s} {per_column[key]:3d}/{common}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
