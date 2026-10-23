"""Extract the Economic Data pages (25 unique snapshots, 6 subfolders).

The reference is a set of dashboards built from the same Looker components:
a series table (dates as an SVG axis, values in an HTML table), cross-sectional
tables (``div.row`` blocks), long market series, and a few "COMING SOON"
placeholders.  This script decodes each page into one normalized fixture:

* ``table`` — columns + value rows, with dates paired when the axis length
  equals the table length;
* ``cross_section`` — label column + value columns (e.g. housing prices by
  currency);
* ``notes`` — the page's own explanatory text;
* ``placeholder`` — the reference prints "COMING SOON" (data may still exist);
* ``duplicate_of`` — the Manufacturing PMI export was captured twice.

Values are kept as printed (``1.40%``, ``256k``, ``8.10M``); conversion belongs
to the service so the page can never quietly reformat a capture.

Usage:
    py scripts/extract_economic_data_reference.py            # writes fixtures
    py scripts/extract_economic_data_reference.py --print    # no write
"""
from __future__ import annotations

import argparse
import html as html_lib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGES = ROOT / "pages" / "Economic Data"
OUT = ROOT / "fixtures" / "economic_data_reference"

# One entry per unique page.  ``table`` is the index of the data table in the
# export (charts repeat the same table twice; the first copy is used).  ``dates``
# is the axis the rows pair with, ``store`` the release-store key when one exists.
PAGES_CONFIG = (
    # slug, section, title, file glob, type, table, columns, store key
    ("consumer-confidence", "Economic Growth Data", "Consumer Confidence", "*Consumer Confidence*", "store", 0, ["Actual", "Forecast"], "Consumer Confidence"),
    # GDP, PCE and PPI chart tables print the outcome split: [As expected | Met,
    # Forecast, Missed / Lower than expected, Beat / Higher than expected, quarter
    # or target]. The actual sits in one outcome column, after Forecast (or equals
    # it under "As expected"), so the collapsed row reads forecast first — GDP's
    # last row is Forecast 1.5% · Beat 2.2% (store: actual 2.2, forecast 1.5).
    ("gdp-growth", "Economic Growth Data", "GDP Growth", "*GDP Growth (21*", "store", 4, ["Forecast", "Actual", "Referenced Quarter"], "GDP Growth QoQ"),
    ("retail-sales", "Economic Growth Data", "Retail Sales", "*Retail Sales*", "table", 0, ["Retail Sales MoM", "Forecast", "Revisions"], "Retail Sales MoM"),
    ("manufacturing-pmi", "Economic Growth Data", "Manufacturing PMI", "*Manufacturing PMI (21_10_2026 22：42：38)*", "table", 0, ["Manufacturing PMI", "Forecast", "Revisions", "Growth/Decline"], "Manufacturing PMIS"),
    ("services-pmi", "Economic Growth Data", "Services PMI", "*Services PMI*", "table", 0, ["Services PMI", "Forecast", "Revisions", "Growth/Decline"], "Services PMIS"),
    ("cpi", "Inflation Data", "CPI YoY", "*CPI YoY*", "table", 0, ["CPI", "CPI Forecast", "Target Inflation Rate"], "CPI YoY"),
    ("pce", "Inflation Data", "PCE YoY (USA)", "*PCE YoY*", "store", 4, ["PCE Forecast", "PCE", "Target Inflation Rate"], "PCE YoY"),
    ("ppi", "Inflation Data", "PPI YoY", "*PPI YoY*", "store", 4, ["PPI Forecast", "PPI", "Target Inflation Rate"], "PPI YoY"),
    ("interest-rates", "Interest Rates Data", "Interest Rates", "*Interest Rates (21*", "table", 0, ["Interest rate"], "Interest Rates (Fed Funds)"),
    # The ADP export's date axis belongs to the neighbouring NFP chart (Jan 10 vs
    # the ADP release on Jan 8), so dates come from the store, not the axis.
    ("adp", "Labor Market Data", "ADP (USA)", "*ADP*", "store", 2, ["Actual", "Forecast", "Revisions"], "ADP Employment Change"),
    ("job-openings", "Labor Market Data", "Job Openings (USA)", "*Job Openings*", "table", 0, ["Actual", "Forecast", "Revisions"], "JOLTS Job Openings"),
    ("nfp", "Labor Market Data", "NFP (USA)", "*NFP*", "table", 0, ["Actual", "Forecast", "Revisions"], "Non-Farm Payroll"),
    ("unemployment-claims", "Labor Market Data", "Unemployment Claims (USA)", "*Unemployment Claims*", "table", 0, ["Unemployment Claims - USA", "Forecast", "Revisions"], "Weekly Jobless Claims"),
    ("unemployment-rate", "Labor Market Data", "Unemployment Rate", "*Unemployment Rate*", "store", None, ["Unemployment Rate"], "Unemployment Rate %"),
    ("wage-growth", "Labor Market Data", "Wage Growth (USA)", "*Wage Growth*", "table", 0, ["US Average-Hourly-Earnings YoY"], None),
    ("house-price-index", "US Housing Data", "House Price Index", "*House Price Index*", "table", 0, ["Last"], None),
    ("housing-inventory", "US Housing Data", "Housing Inventory", "*Housing Inventory*", "table", 0, ["Inventory in Thousands"], None),
    ("mortgage-applications", "US Housing Data", "Mortgage Applications", "*Mortgage Applications*", "table", 0, ["Reading"], None),
    # Cross-sections and long series are captured as tables/values, not charts.
    ("global-housing-prices", "US Housing Data", "Global Housing Prices", "*Global Housing Prices*", "cross", None, ["Q-O-Q", "1 Year", "5 Years", "10 Years", "15 Years"], None),
    ("gdp-growth-forecast", "Economic Growth Data", "GDP Growth Forecast", "*GDP Growth Forecast*", "notes", None, [], None),
    ("balance-of-trade", "Economic Growth Data", "Balance of Trade", "*Balance of Trade*", "notes", None, [], None),
    ("interest-rate-projections", "Interest Rates Data", "Interest Rate Projections", "*Interest Rate Projections*", "notes", None, [], None),
    ("yield-curve", "Interest Rates Data", "US Treasury Yield Curve", "*US Treasury Yield Curve*", "notes", None, [], None),
    ("btc-gold-ratio", "Market Spreads", "BTC/Gold Ratio", "*BTC_GOLD Ratio*", "notes", None, [], None),
    ("credit-spreads", "Market Spreads", "Credit Spreads Tracker", "*Credit Spreads Tracker*", "notes", None, [], None),
)

DATE = re.compile(
    r"^(?:[A-Z][a-z]{2,8}\.? \d{1,2},? ?\d{0,4}"     # Jan 30, 2024 / Jan 2024 / Jan 5,…
    r"|[A-Z][a-z]{2} \d{1,2}"                         # Jul 1
    r"|\d{1,2}/\d{1,2}/\d{4})$"
)
NUMBER = re.compile(r"^-?[\d,.]+[kKMB%]?$|^-?[\d,.]+$")


def _text(fragment: str) -> str:
    return html_lib.unescape(re.sub(r"<[^>]+>", "", fragment)).strip()


def snapshot(html: str) -> str | None:
    match = re.search(r"Data Last Updated:\s*([0-9/]+ [0-9:]+ [AP]M)", html)
    return match.group(1) if match else None


def captured_at(path: Path) -> str | None:
    match = re.search(r"\((\d{2})_(\d{2})_(\d{4}) (\d{2})：(\d{2})：(\d{2})\)", path.name)
    if not match:
        return None
    day, month, year, hour, minute, second = match.groups()
    return f"{year}-{month}-{day}T{hour}:{minute}:{second}"


def tables(html: str) -> list[tuple[list[str], list[list[str]]]]:
    """Decoded tables; the export omits ``</td>``/``</th>``, so split on tags."""
    out = []
    for match in re.finditer(r"<table.*?</table>", html, re.S):
        raw = match.group(0)
        head_raw, _, body = raw.partition("<tbody")
        headers = [_text(cell) for cell in re.split(r"<t[dh][^>]*>", head_raw)[1:] if _text(cell)]
        rows = []
        for row in re.split(r"<tr[^>]*>", body)[1:]:
            cells = [_text(cell) for cell in re.split(r"<t[dh][^>]*>", row)[1:]]
            cells = [cell for cell in cells if cell]
            if cells:
                rows.append(cells)
        if rows:
            out.append((headers, rows))
    return out


def date_axis(html: str) -> list[str]:
    """Unique date labels, in the order the chart prints them."""
    seen: list[str] = []
    for match in re.finditer(r"<text[^>]*>(.*?)</text>", html, re.S):
        value = _text(match.group(1))
        if DATE.match(value) and value not in seen:
            seen.append(value)
    return seen


def cross_rows(html: str) -> list[list[str]]:
    """Logical Looker rows (rank/label cells + ``cell-value`` cells)."""
    starts = [match.start() for match in
              re.finditer(r'<div class="row block-\d+ index-\d+"', html)]
    rows = []
    for position, start in enumerate(starts):
        end = starts[position + 1] if position + 1 < len(starts) else start + 20000
        values = []
        for cell in re.split(r'<div class="?cell\b', html[start:end])[1:]:
            opening = cell.split(">", 1)[0]
            title = re.search(r"title=([^ >]+)", opening)
            value = re.search(r"<span[^>]*class=cell-value[^>]*>(.*?)</span>", cell, re.S)
            if value is not None:
                values.append(_text(value.group(1)))
            elif title:
                values.append(title.group(1).strip("\"'"))
        if values:
            rows.append(values)
    return rows


def pick_table(decoded: list[tuple[list[str], list[list[str]]]],
               columns: list[str]) -> tuple[list[str], list[list[str]]] | None:
    """The data table with the requested shape (charts repeat it)."""
    candidates = [(headers, rows) for headers, rows in decoded
                  if rows and len(rows[0]) == len(columns)]
    if not candidates:
        return None
    return max(candidates, key=lambda item: len(item[1]))


def notes(html: str) -> list[str]:
    """The page's own explanatory sentences (description, caveats, units)."""
    body = re.sub(r"<script.*?</script>", "", html, flags=re.S)
    body = re.sub(r"<style.*?</style>", "", body, flags=re.S)
    visible = html_lib.unescape(re.sub(r"<[^>]+>", " | ", body))
    parts = [part.strip() for part in re.split(r"\s*\|\s*", visible)]
    picked = []
    for part in parts:
        if len(part) < 55 or DATE.match(part) or NUMBER.match(part):
            continue
        if part in {"Privacy Policy", "Data Studio home", "Reset filters and other selections you've made"}:
            continue
        if part.startswith(("Toggle ", "arrow_drop_down", "keyboard_arrow")):
            continue
        if part.startswith("EdgeFinder Free Week"):
            continue
        if part not in picked:
            picked.append(part)
    # The navigation repeats every menu item; keep the content-area sentences.
    content = [item for item in picked if not re.match(r"^(?:Asset|Forex|Top Setups|COT|Crowd|Macro|Economic|Seasonality|Technical|Latest COT|Retail|Put|Net Options|AAII|Eco |Stock |Real Yield|Carry|GDP Growth|Services PMI|Manufacturing PMI|Retail Sales|Consumer Confidence|Balance of Trade|Inflation|Labor Market|Interest Rates Data|US Housing|Market Spreads|Scenario|AI News|Geopolitical|Market Heatmap|Economic Calendar|Data Updates|Help)", item)]
    return content[:8]


def decode(config: tuple) -> dict:
    slug, section, title, pattern, kind, table_index, columns, store_key = config
    matches = sorted(PAGES.rglob(f"{pattern}.html")) if "*" in pattern else sorted(PAGES.rglob(pattern))
    if not matches:
        raise SystemExit(f"no snapshot for {title} ({pattern})")
    path = matches[-1]
    html = path.read_text(encoding="utf-8", errors="replace")
    payload: dict = {
        "slug": slug,
        "section": section,
        "title": title,
        "source_page": path.name,
        "snapshot": snapshot(html),
        "captured_at": captured_at(path),
        "kind": kind,
        "store_key": store_key,
        "placeholder": "COMING SOON" in html,
        "notes": notes(html),
        "table": None,
        "cross_section": None,
    }
    if kind in {"table", "store"}:
        picked = pick_table(tables(html), list(columns))
        if picked is not None:
            _, rows = picked
            axis = date_axis(html)
            dated = kind == "table" and len(axis) >= len(rows)
            dates = axis[:len(rows)] if dated else [None] * len(rows)
            payload["table"] = {
                "columns": list(columns),
                "dated": dated,
                "rows": [
                    {"date": dates[index], "values": row[:len(columns)]}
                    for index, row in enumerate(rows)
                ],
            }
    elif kind == "cross":
        rows = [row for row in cross_rows(html)
                if row and re.fullmatch(r"[A-Z]{3}", row[0]) and len(row) >= len(columns)]
        payload["cross_section"] = {
            "columns": ["Currency", *columns],
            "rows": [{"label": row[0], "values": row[1:len(columns) + 1]} for row in rows],
        }
    return payload


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--print", action="store_true", dest="print_only")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    for config in PAGES_CONFIG:
        payload = decode(config)
        if args.print_only:
            print(json.dumps(payload, ensure_ascii=False, indent=1)[:1500])
            continue
        path = OUT / f"{payload['slug']}.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        table = payload["table"]
        rows = len(table["rows"]) if table else 0
        dated = sum(1 for row in table["rows"] if row["date"]) if table else 0
        cross = len(payload["cross_section"]["rows"]) if payload["cross_section"] else 0
        print(f"{payload['slug']}: {payload['kind']} rows={rows} dated={dated} cross={cross} "
              f"placeholder={payload['placeholder']} notes={len(payload['notes'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
