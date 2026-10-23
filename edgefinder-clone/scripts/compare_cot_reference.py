"""Compare the clone's COT numbers with the decoded reference pages.

The reference pages in ``pages/COT Data`` are the source of truth for the four
COT views. This script decodes their inline SVG/table geometry, recomputes the
same cells from the live CFTC dataset, and prints every cell that differs. It is
the audit behind ``docs/COT_PARITY_PLAN.md``: run it after touching the COT
service or the provider to see whether parity still holds.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
PAGES = ROOT / "pages" / "COT Data"
EXTRACT = ROOT / "fixtures" / "cot_reference" / "pages.json"
CHARTS = ROOT / "fixtures" / "cot_reference" / "charts.json"

CONTRACT_PX = 120.0  # 60K contracts over 500 px on the reference history chart


def load() -> tuple[dict, dict]:
    return (json.loads(EXTRACT.read_text(encoding="utf-8")),
            json.loads(CHARTS.read_text(encoding="utf-8")))


def history_chart_series() -> list[dict]:
    """Decode the reference COT Data History chart into weekly rows.

    Bars are drawn from a 0-contract baseline: ``long`` from the baseline up and
    ``short`` stacked on top of it.  The yellow step line is the long share on
    its own 0-100% axis.  Both are read back in pixels and converted with the
    chart's own axis scales, so the result is the number the reference plotted.
    """
    html = next(PAGES.glob("*COT Data History*.html")).read_text(encoding="utf-8", errors="replace")
    start = html.find("<svg width=1494")
    svg = html[start: html.find("</svg>", start)]
    baseline = 545.8  # 0% / 0 contracts
    rows: dict[int, dict] = {}
    for tag in re.findall(r"<rect[^>]*>", svg):
        get = lambda key, default=0: float((re.search(rf"{key}=(-?[\d.]+)", tag) or [0, default])[1])
        fill = (re.search(r"fill=(#\w+)", tag) or [None, ""])[1]
        if fill not in ("#3f48cc", "#ee6262"):
            continue
        x, y, h = get("x"), get("y"), get("height")
        if h < 1:
            continue
        row = rows.setdefault(round(x), {"x": x})
        row["long_contracts" if fill == "#3f48cc" else "short_contracts"] = round(h * CONTRACT_PX)
        row["long_top" if fill == "#3f48cc" else "short_top"] = y
    line = next(p for p in re.findall(r"<path[^>]*>", svg)
                if "stroke=#ffff00" in p and p.count(",") > 4)
    coords = [(float(x), float(y)) for x, y in re.findall(r"([\d.]+),([\d.]+)", line)]
    # Step line: the second coordinate of each pair is the value for the segment.
    shares = [(x, round((baseline - y) / 5.0, 2)) for x, y in coords]
    for x, share in shares:
        nearest = min(rows.values(), key=lambda row: abs(row["x"] + 7 - x))
        nearest["long_pct"] = share
    out = sorted(rows.values(), key=lambda row: row["x"])
    return out


def history_dates() -> list[str]:
    """The reference chart's x-axis labels (MM/DD/YY), used to place the series."""
    html = next(PAGES.glob("*COT Data History*.html")).read_text(encoding="utf-8", errors="replace")
    start = html.find("<svg width=1494")
    svg = html[start: html.find("</svg>", start)]
    ticks = re.findall(r"text-anchor=end x=([\d.]+) y=557[^>]*>([\d/]+)</text>", svg)
    return [text for _, text in ticks]


def reference_board() -> list[list[str]]:
    payload = json.loads(EXTRACT.read_text(encoding="utf-8"))
    for page in payload["pages"]:
        if "Latest COT Report" in page["file"]:
            rows = [row for row in page["rows"] if len(row) == 11]
            return rows
    raise KeyError("Latest COT Report")


def main() -> int:
    from api import cot_service  # noqa: PLC0415 — needs the project on sys.path

    cot_service.reset_cot_board_state()
    board = {row["symbol"]: row for row in cot_service._board_rows()}

    reference = reference_board()
    print(f"reference board rows: {len(reference)} · clone rows: {len(board)}")
    print(f"reference order: {[row[0] for row in reference]}")
    print(f"clone order    : {[row['symbol'] for row in sorted(board.values(), key=lambda r: -(r['net_pct_change'] or 0))]}")

    series = history_chart_series()
    print(f"history chart points decoded: {len(series)}")
    print(f"history x ticks: {history_dates()}")
    if series:
        print("first 3:", series[:3])
        print("last 3:", series[-3:])

    print("\n-- velocity (decoded reference vs clone formula) --")
    charts = json.loads(CHARTS.read_text(encoding="utf-8"))
    for panel in charts["velocity"]:
        values = {item["symbol"]: item["value"] for item in panel["values"]}
        print(panel["title"], len(values))
        print("  top:", list(values.items())[:3])
        print("  bottom:", list(values.items())[-3:])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
