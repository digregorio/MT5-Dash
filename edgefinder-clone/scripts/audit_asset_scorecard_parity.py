"""Measure the Asset Scorecard clone rows against the 25 reference captures.

This is the audit behind ``docs/PARITY_REGISTER.md`` REF-66/D-53: it rebuilds
the one Top Setups table, compares each row with the Asset Scorecard capture of
the same asset, and compares the row with the 06:18 Top Setups snapshot.

The crowd book is frozen to ``fixtures/crowd_reference/fxssi_book.json`` so the
number only moves when the code or the macro vintage moves, not because FXSSI
answered differently between two runs. Live macro is used when a FRED key is
configured; ``--fixture`` blanks the keys and serves the labelled development
rows instead (the suite's mode).

Usage:
    py scripts/audit_asset_scorecard_parity.py
    py scripts/audit_asset_scorecard_parity.py --fixture
    py scripts/audit_asset_scorecard_parity.py --out fixtures/asset_scorecard_reference/audit.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

REFERENCE = ROOT / "fixtures" / "asset_scorecard_reference" / "asset_scorecard.json"
SNAPSHOT = ROOT / "fixtures" / "contracts" / "v1" / "top_setups_reference_2026-10-22T0618.json"
CROWD_BOOK = ROOT / "fixtures" / "crowd_reference" / "fxssi_book.json"

GROWTH = ("gdp", "mpmi", "spmi", "retail", "cnsmr")
INFLATION = ("cpi", "ppi", "pce", "rates")
JOBS = ("nfp", "urate", "claims", "adp", "jolts")
GROUPS = {"growth": GROWTH, "inflation": INFLATION, "jobs": JOBS}
GROUP_SECTION = {"growth": "eco_growth", "inflation": "inflation", "jobs": "jobs_market"}
GROUP_VERY_AT = {"growth": 2, "inflation": 3, "jobs": 2}
MACRO_LABELS = {
    "gdp": "GDP", "mpmi": "Manufacturing PMI", "spmi": "Services PMI",
    "retail": "Retail Sales", "cnsmr": "Consumer Confid.", "cpi": "CPI YoY",
    "ppi": "PPI YoY", "pce": "PCE YoY", "rates": "Interest Rates",
    "nfp": "Non-Farm Payroll", "urate": "Unemployment Rate %",
    "claims": "Weekly Jobless Claims", "adp": "ADP Employment Change",
    "jolts": "JOLTS Job Openings",
}
CURRENCY_CANONICAL = {"AUD", "CAD", "CHF", "EUR", "GBP", "JPY", "NZD"}


def _word(value: int | None) -> str | None:
    if value is None:
        return None
    return "Bullish" if value > 0 else "Bearish" if value < 0 else "Neutral"


def _chip(value: int | None, very_at: int) -> str | None:
    if value is None:
        return None
    if value >= very_at:
        return "Very Bullish"
    if value > 0:
        return "Bullish"
    if value == 0:
        return "Neutral"
    if value > -very_at:
        return "Bearish"
    return "Very Bearish"


def _sum(values) -> int:
    return sum(value for value in values if value is not None)


def _row_symbols(capture: dict) -> dict[str, str]:
    """Reference display name -> the Top Setups row that carries it."""
    return {
        name: name if canonical in CURRENCY_CANONICAL else canonical
        for name, canonical in capture["canonical_symbols"].items()
    }


def _parity(assets: dict[str, dict], symbols: dict[str, str], rows: dict[str, dict]) -> dict:
    counts: Counter = Counter()
    totals: Counter = Counter()
    for name, asset in assets.items():
        row = rows[symbols[name]]
        identity = asset["identity"]
        for panel in ("Total Score", "Technical Score", "Sentiment Score", "ECO Score"):
            key = {"Total Score": "score", "Technical Score": "technical_score",
                   "Sentiment Score": "sentiment_score", "ECO Score": "eco_score"}[panel]
            totals[panel] += 1
            counts[panel] += asset["scores"][panel] == row[key]
        for group, keys in GROUPS.items():
            reference_sum = _sum(identity[f"{group}_marks"].values())
            totals[f"{group}_sum"] += 1
            counts[f"{group}_sum"] += row[f"{group}_score"] == reference_sum
            totals[f"{group}_word"] += 1
            counts[f"{group}_word"] += (
                _chip(row[f"{group}_score"], GROUP_VERY_AT[group])
                == asset["sections"][GROUP_SECTION[group]])
        comparisons = {
            "trend_word": (_word(row["cells"]["trend"]["value"]), asset["sections"]["trend_reading"]),
            "trend_mark": (row["cells"]["trend"]["value"], identity["technical_marks"]["Trend reading"]),
            "seasonality_word": (_word(row["cells"]["seasonality"]["value"]), asset["sections"]["seasonality"]),
            "cot_word": (_word(row["cells"]["cot"]["value"]), asset["sections"]["cot_data"]),
            "cot_net": (row["cells"]["cot"]["components"]["net"], identity["sentiment_marks"]["COT Net Positioning"]),
            "cot_change": (row["cells"]["cot"]["components"]["change"], identity["sentiment_marks"]["COT Weekly Change"]),
            "crowd_mark": (row["cells"]["crowd"]["value"], identity["sentiment_marks"]["Sentiment Bias"]),
        }
        for key, (clone, reference) in comparisons.items():
            totals[key] += 1
            counts[key] += clone == reference
        base = (row["inputs"]["cot"] or {}).get("base") or {}
        if asset["cot"]["long_value"] is not None:
            totals["cot_book"] += 1
            counts["cot_book"] += (
                base.get("long_pct") == asset["cot"]["long_value"]
                and base.get("short_pct") == asset["cot"]["short_value"])
        crowd = row["inputs"]["crowd"]
        if asset["crowd"]["long_value"] is not None:
            totals["crowd_book"] += 1
            counts["crowd_book"] += (
                crowd.get("long_pct") == asset["crowd"]["long_value"]
                and crowd.get("short_pct") == asset["crowd"]["short_value"])
        for group, keys in GROUPS.items():
            labels = dict(zip(keys, (MACRO_LABELS[key] for key in keys)))
            for key, label in labels.items():
                reference = identity[f"{group}_marks"].get(label)
                if reference is not None:
                    totals["macro"] += 1
                    counts["macro"] += row["cells"][key]["value"] == reference
    return {key: {"matches": counts[key], "total": totals[key]} for key in totals}


def _snapshot_comparison(assets: dict[str, dict], symbols: dict[str, str],
                         rows: dict[str, dict], snapshot: dict) -> dict:
    columns = snapshot["columns"]
    counts: Counter = Counter()
    totals: Counter = Counter()
    full: list[str] = []
    scores: list[str] = []
    for name in assets:
        reference = snapshot["rows"][name]
        row = rows[symbols[name]]
        clone = {key: row["cells"][key]["value"] for key in columns}
        printed = {key: reference[key] for key in columns}
        if clone == printed and row["score"] == reference["score"] and row["bias"] == reference["bias"]:
            full.append(name)
        if row["score"] == reference["score"]:
            scores.append(name)
        for key in columns:
            totals[key] += 1
            counts[key] += clone[key] == printed[key]
    return {
        "full_rows": sorted(full),
        "score_matches": sorted(scores),
        "columns": {key: {"matches": counts[key], "total": totals[key]} for key in columns},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", action="store_true", help="blank the keys and use labelled fixtures")
    parser.add_argument("--out", type=Path, help="write the measurement JSON here")
    args = parser.parse_args()

    if args.fixture:
        for key in ("MARKET_DATA_API_KEY", "FRED_API_KEY", "SENTIMENT_API_KEY",
                    "OPTIONS_API_KEY", "VYCEAI_API_KEY"):
            os.environ[key] = ""
        os.environ["OPTIONS_PROVIDER"] = "tradier"

    from api import options_service
    from api import scorecard_service
    from providers import sentiment

    sentiment.freeze_adapters(json.loads(CROWD_BOOK.read_text(encoding="utf-8")))
    # The listed-options crowd of the OPTIONS_PROXY_MAP symbols would otherwise
    # read the worker's store mid-run and move one crowd cell between two runs
    # (D-12, D-45): serve the frozen books instead.
    options_service.freeze_options_books(json.loads(
        (ROOT / "fixtures" / "crowd_reference" / "options_books.json").read_text(encoding="utf-8")))

    capture = json.loads(REFERENCE.read_text(encoding="utf-8"))
    snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    symbols = _row_symbols(capture)
    table = scorecard_service.get_top_setups(limit=500, refresh=True)
    rows = {row["symbol"]: row for row in table["rows"]}
    missing = sorted(set(symbols.values()) - set(rows))
    if missing:
        raise SystemExit(f"Top Setups lacks the reference rows: {missing}")

    payload = {
        "measured_at": datetime.now(timezone.utc).isoformat(),
        "macro_mode": "live" if scorecard_service.macro_service.macro_provider_enabled() else "fixture",
        "crowd_book": str(CROWD_BOOK.relative_to(ROOT)),
        "reference": str(REFERENCE.relative_to(ROOT)),
        "snapshot": str(SNAPSHOT.relative_to(ROOT)),
        "parity": _parity(capture["assets"], symbols, rows),
        "snapshot_0618": _snapshot_comparison(capture["assets"], symbols, rows, snapshot),
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
