"""Find which formula the reference's COT Velocity panels use.

The reference bars were decoded from the page SVGs (``cot_reference_charts.json``).
This script recomputes the same 23 contracts from CFTC rows under several
candidate definitions and reports the formula with the lowest error, so the
choice in ``api/cot_service.py`` is measured rather than guessed.
"""
from __future__ import annotations

import json
from pathlib import Path

from providers.cot import CotAdapter, REFERENCE_COT_CODES

ROOT = Path(__file__).resolve().parents[1]
CHARTS = json.loads((ROOT / "fixtures" / "cot_reference" / "charts.json").read_text(encoding="utf-8"))


def share(report: dict) -> float:
    long_, short = report["noncommercial_long"], report["noncommercial_short"]
    return long_ / (long_ + short) * 100 if long_ + short else 0.0


def net_pct_change(reports: list[dict], lag: int) -> float | None:
    if len(reports) <= lag:
        return None
    now, before = reports[0]["noncommercial_net"], reports[lag]["noncommercial_net"]
    if not before:
        return None
    return (now - before) / abs(before) * 100


def share_change(reports: list[dict], lag: int) -> float | None:
    if len(reports) <= lag:
        return None
    return share(reports[0]) - share(reports[lag])


TRUNCATED = {"ETHEREU…": "ETHEREUM"}  # the SVG clips long labels with an ellipsis


def main() -> int:
    series = CotAdapter(retry_attempts=2).fetch_series(list(REFERENCE_COT_CODES.values()), weeks=20)
    panels = CHARTS["velocity"]
    lags = {"Weekly change": 1, "Monthly change": 4, "Quarterly change": 13}
    for panel in panels:
        lag = lags[panel["title"]]
        print(f"\n== {panel['title']} (lag {lag})")
        for name, fn in (("long-share p.p.", share_change), ("net % of net", net_pct_change)):
            errors = []
            for item in panel["values"]:
                symbol = TRUNCATED.get(item["symbol"], item["symbol"])
                reports = series.get(REFERENCE_COT_CODES[symbol], [])
                value = fn(reports, lag)
                if value is None:
                    continue
                errors.append((abs(round(value, 2) - item["value"]), item["symbol"],
                               round(value, 2), item["value"]))
            errors.sort(reverse=True)
            worst = errors[:3]
            print(f"  {name:16s} max err {errors[0][0]:7.2f}  mean "
                  f"{sum(e[0] for e in errors) / len(errors):6.2f}  worst {worst}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
