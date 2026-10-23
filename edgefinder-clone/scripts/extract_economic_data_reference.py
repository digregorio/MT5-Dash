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
* ``svg_charts`` — bars/lines decoded from the chart SVG for the three
  drawing-only pages (D-26), values at the printed ticks;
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
from datetime import datetime, timedelta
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
    # These three publish only the drawing: their accessibility tables are
    # empty skeletons, so the values are decoded from the SVG geometry (kind
    # "svg", D-26 — the REF-08/REF-63 precedent).
    ("gdp-growth-forecast", "Economic Growth Data", "GDP Growth Forecast", "*GDP Growth Forecast*", "svg", None, [], None),
    ("balance-of-trade", "Economic Growth Data", "Balance of Trade", "*Balance of Trade*", "svg", None, [], None),
    ("interest-rate-projections", "Interest Rates Data", "Interest Rate Projections", "*Interest Rate Projections*", "svg", None, [], None),
    # These three plot their series with no visible table; the values are the
    # chart's own accessibility table (kind "chart", D-26).
    ("yield-curve", "Interest Rates Data", "US Treasury Yield Curve", "*US Treasury Yield Curve*", "chart", None, ["Not inverted", "Inversion", "Inversion"], None),
    ("btc-gold-ratio", "Market Spreads", "BTC/Gold Ratio", "*BTC_GOLD Ratio*", "chart", None, ["MovingAverage1"], None),
    ("credit-spreads", "Market Spreads", "Credit Spreads Tracker", "*Credit Spreads Tracker*", "chart", None, ["HYG Close", "HYG 20d MA", "TLT Close", "TLT 20d MA"], None),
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


def a11y_tables(html: str) -> list[tuple[list[str], list[list[str]]]]:
    """The chart's own accessibility tables ("A tabular representation...").

    Looker publishes every plotted point there — the columns are the series
    names and the rows are the points in x order — for chart pages that print
    no visible table at all. The export duplicates each table in the DOM, so
    the unique ones are returned in chart order.
    """
    out: list[tuple[list[str], list[list[str]]]] = []
    for match in re.finditer(
        r'<div aria-label="A tabular representation of the data in the chart\."[^>]*><table>(.*?)</table>',
        html,
        re.S,
    ):
        cells = [re.findall(r"<t[dh]>([^<]*)", row)
                 for row in re.findall(r"<tr>(.*?)(?=<tr>|\Z)", match.group(1), re.S)]
        cells = [row for row in cells if row]
        if not cells:
            continue
        entry = (cells[0], cells[1:])
        if entry not in out:
            out.append(entry)
    return out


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


# A tick label's centre sits this fraction of its font size above its baseline:
# the anchor the REF-09 re-decode proved (D-52) and the one that makes these
# charts land on exact cents instead of a constant offset.
TICK_CENTRE = 0.35


def _svg_attrs(raw: str) -> dict[str, str]:
    return {key: value.strip("\"'") for key, value in
            re.findall(r"([\w:-]+)=(\"[^\"]*\"|'[^']*'|[^\s>]+)", raw)}


def _svg_num(value: str | None) -> float:
    try:
        return float(value.replace("\u2212", "-"))  # type: ignore[union-attr]
    except (AttributeError, ValueError):
        return 0.0


def _svg_value(text: str) -> float | None:
    cleaned = text.replace("\u2212", "-").replace(",", "").rstrip("%")
    try:
        return float(cleaned)
    except ValueError:
        return None


def svg_charts(html: str) -> list[dict]:
    """Bars and lines decoded from the export's chart SVGs (D-26).

    Balance of Trade, GDP Growth Forecast and Interest Rate Projections print
    no values as text and their accessibility tables are empty skeletons — the
    drawing is their whole data.  Each chart carrying a series is decoded from
    its geometry: a y tick's position is its label's *centre*, never its
    baseline; a bar is a rect between the zero line and its value (read at the
    edge farther from zero); a line is a polyline read at every vertex.  The
    series names come from the chart's own legend (swatch colour → label).

    Values are rounded to two decimals.  Bars are drawn on whole pixels (one
    pixel is a few hundredths of a percent), so the same series read from the
    line views — whose vertices carry the exact value — is the reference where
    both exist.
    """
    out: list[dict] = []
    charts = [body for attrs, body in
              ((match.group(1), match.group(2)) for match in re.finditer(r"<svg([^>]*)>(.*?)</svg>", html, re.S))
              if 'viewBox="0 0 24 24"' not in attrs and "svgicon" not in attrs]
    for index, body in enumerate(charts):
        texts = []
        for match in re.finditer(r"<text([^>]*)>([^<]*)</text>", body):
            attrs = _svg_attrs(match.group(1))
            content = match.group(2).strip()
            if content:
                texts.append(("text", _svg_num(attrs.get("x")), _svg_num(attrs.get("y")),
                              _svg_num(attrs.get("font-size")), content))
        rects = []
        for match in re.finditer(r"<rect([^>]*)>", body):
            attrs = _svg_attrs(match.group(1))
            if "height" in attrs:
                rects.append((_svg_num(attrs.get("x")), _svg_num(attrs.get("y")),
                              _svg_num(attrs.get("width")), _svg_num(attrs.get("height")),
                              attrs.get("fill")))
        paths = []
        for match in re.finditer(r"<path([^>]*)>", body):
            attrs = _svg_attrs(match.group(1))
            found = re.search(r'd=("[^"]*"|\'[^\']*\'|[^\s>]+)', match.group(1))
            points = re.findall(r"-?\d+(?:\.\d+)?,-?\d+(?:\.\d+)?",
                                found.group(1) if found else "")
            if points:
                paths.append((attrs.get("stroke"),
                              [(float(x), float(y)) for x, y in (pair.split(",") for pair in points)]))

        ticks = sorted((item for item in texts if _svg_value(item[4]) is not None),
                       key=lambda item: item[2])
        if len(ticks) < 2:
            continue
        top, bottom = ticks[0], ticks[-1]
        top_centre = top[2] - TICK_CENTRE * top[3]
        bottom_centre = bottom[2] - TICK_CENTRE * bottom[3]
        top_value, bottom_value = _svg_value(top[4]), _svg_value(bottom[4])
        slope = (bottom_value - top_value) / (bottom_centre - top_centre)

        def fit(y: float) -> float:
            return top_value + (y - top_centre) * slope

        categories = sorted((item for item in texts
                             if _svg_value(item[4]) is None and item[2] > bottom[2]),
                            key=lambda item: item[1])
        if not categories:
            continue

        legend: list[tuple[str, str]] = []
        swatches = [(x + width, y, fill) for x, y, width, height, fill in rects
                    if fill not in (None, "none", "#ffffff", "#bdbdbd") and height <= 20]
        swatches += [(max(x for x, _ in points), points[0][1], stroke)
                     for stroke, points in paths if len(points) == 2 and stroke]
        for _, label_x, label_y, _, label in sorted(
                (item for item in texts if _svg_value(item[4]) is None and item[2] < top[2]),
                key=lambda item: item[1]):
            near = [swatch for swatch in swatches
                    if 0 <= label_x - swatch[0] <= 60 and abs(swatch[1] - label_y) <= 16]
            if near:
                legend.append((near[0][2], label))
        if not legend:
            continue

        def category_of(x: float) -> int:
            return min(range(len(categories)),
                       key=lambda position: abs(categories[position][1] - x))

        series = []
        for color, name in legend:
            values: dict[int, float] = {}
            for x, y, width, height, fill in rects:
                if fill != color or height < 30:
                    continue
                top_value_at, bottom_value_at = fit(y), fit(y + height)
                value = top_value_at if abs(top_value_at) > abs(bottom_value_at) else bottom_value_at
                values[category_of(x + width / 2)] = round(value, 2)
            for stroke, points in paths:
                if stroke != color or len(points) < 3:
                    continue
                for x, y in points:
                    values[category_of(x)] = round(fit(y), 2)
            if values:
                series.append({
                    "name": name,
                    "color": color,
                    "values": [values.get(position) for position in range(len(categories))],
                })
        if not series:
            continue  # the small "Reading/Forecast" chart draws only its legend
        out.append({
            "chart": index,
            "kind": "line" if any(len(points) >= 3 for _, points in paths) else "bar",
            "unit": "%" if any("%" in item[4] for item in ticks) else "",
            "y_ticks": [item[4] for item in ticks],
            "categories": [item[4] for item in categories],
            "series": series,
        })
    return out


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
    elif kind == "svg":
        drawn = svg_charts(html)
        if not drawn:
            raise SystemExit(f"{slug}: the capture draws no decodable series")
        payload["svg_charts"] = drawn
    elif kind == "chart":
        decoded = a11y_tables(html)
        if not decoded:
            raise SystemExit(f"{slug}: the capture publishes no accessibility table")
        header, rows = decoded[0]
        if list(header) != list(columns):
            raise SystemExit(f"{slug}: chart columns {header}, expected {list(columns)}")
        # Rows are dated only where the capture pins them: BTC/GOLD prints its
        # window (Jul 1, 2026 - Oct 21, 2026) and the table is one row per
        # window day. The other two charts plot trading days whose rows carry
        # no date (their axes print the labels), so they stay undated — never a
        # guessed calendar.
        window = re.search(r"[A-Z][a-z]{2} \d{1,2}, \d{4} - [A-Z][a-z]{2} \d{1,2}, \d{4}", html)
        dates = [None] * len(rows)
        dated = False
        if window:
            start_text, _, end_text = window.group(0).partition(" - ")
            start = datetime.strptime(start_text, "%b %d, %Y").date()
            end = datetime.strptime(end_text, "%b %d, %Y").date()
            days = [(start + timedelta(days=offset)).isoformat()
                    for offset in range((end - start).days + 1)]
            if len(days) != len(rows):
                raise SystemExit(f"{slug}: {len(days)} window days vs {len(rows)} curve rows")
            dates, dated = days, True
        payload["table"] = {
            "columns": list(header),
            "dated": dated,
            "window": window.group(0) if window else None,
            "rows": [{"date": dates[index], "values": row} for index, row in enumerate(rows)],
        }
        payload["chart_tables"] = [
            {
                "columns": list(other_header),
                "rows": other_rows,
                "filled_cells": sum(1 for row in other_rows for cell in row if cell.strip()),
            }
            for other_header, other_rows in decoded
        ]
        payload["axis_labels"] = date_axis(html)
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
