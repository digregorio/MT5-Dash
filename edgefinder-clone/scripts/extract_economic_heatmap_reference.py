"""Extract the release-impact tables behind the exported *Economic Heatmaps* pages.

The nine snapshots in ``pages/Economic Heatmaps`` are Looker DOM dumps: the
release table is a set of ``div.row`` blocks with ``span.cell-value`` cells, and
the score tables link each symbol from an ``<a>``.  This script decodes what the
page actually prints into ``fixtures/economic_heatmap_reference`` so the audit
can name the model the clone does *not* implement (see PARITY_REGISTER D-23).

What is decoded per region:

* the title (``<title>``), the page's own "Data Last Updated" stamp and the
  capture time encoded in the export's filename;
* the indicator table: rank, indicator, weight, date, surprise, actual,
  forecast and previous (8 columns; a region only prints the indicators it has);
* the gauge label/value from the SVG, plus the percentage pair printed by the
  gauge grid (eco surprise and stock surprise);
* the USD/Stocks impact pairs where the table prints a rank;
* asset and FX scores where the page has those tables (US today);
* ``raw_rows`` — every visible row, kept for traceability.

Usage:
    py scripts/extract_economic_heatmap_reference.py            # writes fixtures
    py scripts/extract_economic_heatmap_reference.py --print    # prints, no write
"""
from __future__ import annotations

import argparse
import html as html_lib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGES = ROOT / "pages" / "Economic Heatmaps"
OUT = ROOT / "fixtures" / "economic_heatmap_reference"

REGIONS = ("US", "EU", "UK", "JP", "CA", "AU", "NZ", "CH", "CN")
IMPACTS = {"Bullish", "Bearish", "Neutral"}
# Indicators the reference prints across the nine pages, in rank order.
INDICATORS = {
    "GDP Growth QoQ", "Manufacturing PMIs", "Services PMIs", "Retail Sales MoM",
    "CPI YoY", "PPI YoY", "PCE YoY", "Wage Growth YoY", "Unemployment Rate",
    "Non-Farm Payroll", "ADP", "JOLTS Job Openings", "US Initial Jobless Claims",
    "Employment Change",
}
SCORE_SYMBOL = re.compile(r"^[A-Z][A-Z0-9]{2,9}$")


def page(region: str) -> str:
    matches = [path for path in PAGES.glob("*.html")
               if f"{region} Economic Heatmap" in path.name]
    if not matches:
        raise SystemExit(f"no {region} heatmap in {PAGES}")
    return matches[0].read_text(encoding="utf-8", errors="replace")


def visible_rows(html: str) -> list[list[str]]:
    """Every logical table row: rank/label cells plus ``cell-value`` cells.

    A Looker table is split into many ``div.row`` fragments.  Slicing from one
    row start to the next (and splitting that slice on ``div.cell``) reconstructs
    the logical row, including bar titles and the cells that follow them.
    """
    starts = [match.start() for match in
              re.finditer(r'<div class="row block-\d+ index-\d+"', html)]
    rows: list[list[str]] = []
    for position, start in enumerate(starts):
        end = starts[position + 1] if position + 1 < len(starts) else start + 30000
        chunks = re.split(r'<div class="?cell\b', html[start:end])[1:]
        values: list[str] = []
        for chunk in chunks:
            opening = chunk.split(">", 1)[0]
            cell_title = re.search(r"title=([^ >]+)", opening)
            value = re.search(r"<span[^>]*class=cell-value[^>]*>(.*?)</span>", chunk, re.S)
            if value is not None:
                values.append(html_lib.unescape(re.sub(r"<[^>]+>", "", value.group(1))).strip())
            elif cell_title:
                values.append(cell_title.group(1).strip("\"'"))
        if values:
            rows.append(values)
    return rows


def snapshot(html: str) -> str | None:
    match = re.search(r"Data Last Updated:\s*([0-9/]+ [0-9:]+ [AP]M)", html)
    return match.group(1) if match else None


def title(html: str) -> str:
    match = re.search(r"<title>(.*?)</title>", html, re.S)
    return html_lib.unescape(match.group(1)).strip() if match else ""


def captured_at(region: str) -> str | None:
    """The export's own clock, from ``... (21_10_2026 19：20：48).html``.

    The dashboard's "Data Last Updated" line is the data clock (19:18:31) and is
    the same on all nine exports; the filename is when the page itself was
    captured.  Both are kept so a snapshot is never mistaken for live data.
    """
    path = next((item for item in PAGES.glob("*.html")
                 if f"{region} Economic Heatmap" in item.name), None)
    if path is None:
        return None
    match = re.search(r"\((\d{2})_(\d{2})_(\d{4}) (\d{2})：(\d{2})：(\d{2})\)", path.name)
    if not match:
        return None
    day, month, year, hour, minute, second = match.groups()
    return f"{year}-{month}-{day}T{hour}:{minute}:{second}"


def indicators(rows: list[list[str]]) -> list[dict]:
    found: dict[int, dict] = {}
    for row in rows:
        if len(row) != 8 or not row[0].isdigit():
            continue
        rank = int(row[0])
        if rank < 1 or rank > 13 or row[1] not in INDICATORS:
            continue
        found[rank] = {
            "rank": rank,
            "indicator": row[1],
            "weight": row[2],
            "date": row[3],
            "surprise": row[4],
            "actual": row[5],
            "forecast": row[6],
            "previous": row[7],
        }
    return [found[rank] for rank in sorted(found)]


def impacts(rows: list[list[str]]) -> list[dict]:
    found: dict[int, dict] = {}
    for row in rows:
        if not row or not row[0].isdigit():
            continue
        tail = row[-2:]
        if len(tail) == 2 and all(item in IMPACTS for item in tail):
            found[int(row[0])] = {"rank": int(row[0]), "usd": tail[0], "stocks": tail[1]}
    return [found[rank] for rank in sorted(found)]


def gauges(html: str, rows: list[list[str]]) -> list[dict]:
    out: list[dict] = []
    for match in re.finditer(r"<svg([^>]*)>(.*?)</svg>", html, re.S):
        attrs, body = match.group(1), match.group(2)
        if 'viewBox="0 0 24 24"' in attrs:
            continue
        texts = [html_lib.unescape(re.sub(r"<[^>]+>", "", item)).strip()
                 for item in re.findall(r"<text[^>]*>(.*?)</text>", body, re.S)]
        share = next((item for item in texts if item.endswith("%")), None)
        if share is None:
            continue
        label = next((item for item in texts
                      if item and not item.endswith("%") and item not in {"0", "1"}), None)
        out.append({"label": label, "value": float(share.rstrip("%")),
                    "chart": re.sub(r"\s+", " ", attrs).strip()})
    pair = next((row for row in reversed(rows)
                 if len(row) >= 2 and all(item.endswith("%") for item in row[-2:])), None)
    if pair:
        out.append({"label": "gauge grid", "values": [float(item.rstrip("%")) for item in pair[-2:]]})
    return out


def scores(html: str) -> list[dict]:
    found: list[dict] = []
    for match in re.finditer(r'<div class="row block-\d+ index-\d+"[^>]*>(.*?)(?=<div class="row block-\d+ index-\d+"|$)',
                             html, re.S):
        block = match.group(1)
        symbol = re.search(r"<a[^>]*>([A-Z0-9]{3,10})</a>", block)
        value = re.search(r"<span class=cell-value[^>]*>(-?[\d.]+)</span>", block)
        if symbol and value and SCORE_SYMBOL.match(symbol.group(1)):
            found.append({"symbol": symbol.group(1), "value": float(value.group(1))})
    return found


def decode(region: str) -> dict:
    html = page(region)
    rows = visible_rows(html)
    return {
        "region": region,
        "source_page": f"{region} Economic Heatmap",
        "title": title(html),
        "snapshot": snapshot(html),
        "captured_at": captured_at(region),
        "indicators": indicators(rows),
        "impacts": impacts(rows),
        "gauges": gauges(html, rows),
        "scores": scores(html),
        "raw_rows": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--print", action="store_true", dest="print_only")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    for region in REGIONS:
        payload = decode(region)
        if args.print_only:
            print(json.dumps(payload, ensure_ascii=False, indent=1)[:2000])
            continue
        path = OUT / f"{region.lower()}.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"{path.relative_to(ROOT)}: {len(payload['indicators'])} indicators, "
              f"{len(payload['impacts'])} impacts, {len(payload['gauges'])} gauges, "
              f"{len(payload['scores'])} scores")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
