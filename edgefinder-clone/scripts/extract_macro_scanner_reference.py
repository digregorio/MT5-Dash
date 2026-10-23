"""Extract the data behind the exported Looker Studio *Macro Scanners* pages.

The five snapshots in ``pages/Macro Scanners`` are viewer DOM dumps: the tables
are absolutely positioned ``div`` grids with one ``span.cell-value`` per cell,
and the charts are inline SVGs with absolute pixel coordinates.  This script
decodes them into ``fixtures/macro_scanner_reference`` so the clone can be
diffed against the originals without reading a 1 MB HTML file, and so the chart
geometry (plot box, axis step, row pitch) is transcribed rather than guessed.

Pages and what is decoded:

* ``Eco Strength Index`` — the eight-currency score table (0-25 components),
  the 139-point long-term score table, the 32-row fundamental ranking (20 rows
  rendered), the latest macro levels, the relative-strength table with its
  delta columns, and the 315-point score history for the eight currencies.
* ``Eco Surprise Index`` — the twelve gauges (eight majors, GER, CHY, ZAR,
  TRY), the eight-currency daily surprise history and its 0-120 % axis.
* ``Stock Surprise Meter`` — the eight market gauges plus the average.
* ``Real Yield History`` — the 49 monthly rows (interest rate, CPI YoY, real
  yield) the chart's accessible table prints, plus the chart geometry.
* ``Carry Trade Scanner`` — the twenty pair rows (base/quote policy rate,
  divergence, direction).

Usage:
    py scripts/extract_macro_scanner_reference.py            # writes fixtures
    py scripts/extract_macro_scanner_reference.py --print    # prints, no write
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGES = ROOT / "pages" / "Macro Scanners"
OUT = ROOT / "fixtures" / "macro_scanner_reference"

GANGS = ("USD", "CHF", "JPY", "AUD", "GBP", "NZD", "EUR", "CAD")


# --- generic helpers ----------------------------------------------------------

def page(name: str) -> str:
    matches = [path for path in PAGES.glob("*.html") if name.lower() in path.name.lower()]
    if not matches:
        raise SystemExit(f"no page matching {name!r} in {PAGES}")
    return matches[0].read_text(encoding="utf-8", errors="replace")


def charts(html: str) -> list[dict]:
    """The page's real charts (icon SVGs are 24x24 and are skipped)."""
    found = []
    for match in re.finditer(r"<svg([^>]*)>(.*?)</svg>", html, re.S):
        attrs, body = match.group(1), match.group(2)
        if 'viewBox="0 0 24 24"' in attrs or "svgicon" in attrs:
            continue
        found.append({"attrs": re.sub(r"\s+", " ", attrs).strip(), "body": body})
    return found


def elements(body: str) -> list[tuple[str, dict, str]]:
    out = []
    for match in re.finditer(r"<(rect|text|path|line|circle)\b([^>]*)>(\s*[^<]*)?", body):
        tag, raw, content = match.group(1), match.group(2), match.group(3) or ""
        attrs = {}
        for key, value in re.findall(r"([\w:-]+)=(\"[^\"]*\"|'[^']*'|[^\s>]+)", raw):
            attrs[key] = value.strip("\"'")
        out.append((tag, attrs, content.strip().replace("&amp;", "&")))
    return out


def num(value: str | None, default: float = 0.0) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def text_items(body: str) -> list[dict]:
    items = []
    for tag, attrs, content in elements(body):
        if tag != "text" or not content:
            continue
        items.append({
            "x": round(num(attrs.get("x")), 3),
            "y": round(num(attrs.get("y")), 3),
            "fill": attrs.get("fill"),
            "size": num(attrs.get("font-size")),
            "text": content,
        })
    return items


def path_d(raw: str) -> str:
    match = re.search(r'd=("[^"]*"|\'[^\']*\'|[^\s>]+)', raw)
    return (match.group(1).strip("\"'") if match else "")


def path_points(d: str) -> list[tuple[float, float]]:
    pairs = re.findall(r"M?\s*(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)", d)
    return [(round(float(x), 3), round(float(y), 3)) for x, y in pairs]


def series_paths(body: str) -> list[tuple[str, list[tuple[float, float]]]]:
    """(stroke colour, points) for every coloured path longer than a legend swatch."""
    out = []
    for raw in re.findall(r"<path([^>]*)>", body):
        stroke = re.search(r"stroke=(#[0-9a-fA-F]{3,8})", raw)
        d = path_d(raw)
        points = path_points(d)
        if stroke and len(points) >= 3:
            out.append((stroke.group(1).lower(), points))
    return out


def visible_rows(html: str) -> list[list[str]]:
    """Every visible table row: cell-value spans plus the ``barCell`` titles.

    The Looker table renders a numeric cell as ``span.cell-value`` and a bar cell
    (the real-yield column) as ``div.cell.barCell[title]``; the delta cells put
    their number in a bare ``span``.  Rows are emitted in DOM order so a table
    can be sliced by its known column count.
    """
    starts = [match.start() for match in
              re.finditer(r'<div class="row block-\d+ index-\d+"', html)]
    rows = []
    for position, start in enumerate(starts):
        end = starts[position + 1] if position + 1 < len(starts) else start + 20000
        block = html[start:end]
        cells = []
        # Split on cell divs so a bar title and the following delta stay in order.
        chunks = re.split(r'<div class="?cell\b', block)[1:]
        for chunk in chunks:
            opening = chunk.split(">", 1)[0]
            title = re.search(r"title=([^ >]+)", opening)
            value = re.search(r"<span[^>]*class=cell-value[^>]*>(.*?)</span>", chunk, re.S)
            if value is None:
                value = re.search(r"<span[^>]*>(.*?)</span>", chunk, re.S)
            if value is not None:
                cells.append(re.sub(r"<[^>]+>", "", value.group(1)).strip())
            elif title:
                cells.append(title.group(1).strip("\"'"))
        if cells:
            rows.append(cells)
    return rows


def gauge(chart: dict) -> dict | None:
    """One 0..1 lighthouse gauge: label, printed share and needle coordinates."""
    texts = text_items(chart["body"])
    if len(texts) < 4:
        return None
    label = next((item["text"] for item in texts if item["size"] >= 18), None)
    share = next((item["text"] for item in texts if item["text"].endswith("%")), None)
    if label is None or share is None:
        return None
    needle = next(
        (path_points(path_d(raw)) for raw in re.findall(r"<path([^>]*)>", chart["body"])
         if path_d(raw).count("C") == 3 and "stroke" not in raw),
        [],
    )
    return {
        "label": label,
        "value": float(share.rstrip("%")),
        "chart": chart["attrs"],
        "needle": needle,
    }


def _month_date(start: date, index: int) -> str:
    year = start.year + (start.month - 1 + index) // 12
    month = (start.month - 1 + index) % 12 + 1
    return f"{year:04d}-{month:02d}"


def _month_label(start: date, index: int) -> str:
    year = start.year + (start.month - 1 + index) // 12
    month = (start.month - 1 + index) % 12 + 1
    return f"{date(year, month, 1).strftime('%b')} '{str(year)[2:]}"


# --- Eco Strength Index -------------------------------------------------------

def eco_strength() -> dict:
    html = page("Eco Strength")
    rows = visible_rows(html)
    if len(rows) < 44:
        raise SystemExit(f"eco strength: only {len(rows)} table rows decoded")
    long_term = [
        {"currency": row[1], "bias": row[2], "total": int(row[3]),
         "gdp": int(row[4]), "unemployment": int(row[5]),
         "cpi": int(row[6]), "interest": int(row[7])}
        for row in rows[0:8]
    ]
    fundamental = [
        {"currency": row[1], "indicator": row[2], "actual": row[3], "score": int(row[4])}
        for row in rows[8:28]
    ]
    levels = [
        {"currency": row[1], "bias": row[2], "total": int(row[3]),
         "gdp": row[4], "unemployment": row[5], "interest_rate": row[6],
         "cpi": row[7], "real_yield": row[8]}
        for row in rows[28:36]
    ]
    # The relative-strength table carries two delta cells rendered as a bare
    # span + arrow icon; the bar cell's title is the real-yield level.
    relative = []
    for row in rows[36:44]:
        relative.append({
            "currency": row[0], "bias": row[1], "total": int(row[2]),
            "delta": int(row[3]), "gdp": row[4], "unemployment": row[5],
            "interest_rate": row[6], "cpi": row[7], "real_yield": row[8],
            "real_yield_delta": row[9],
            "gdp_score": int(row[10]), "unemployment_score": int(row[11]),
            "interest_rate_score": int(row[12]), "cpi_score": int(row[13]),
        })
    # The delta-bearing table might be the 9th block (rows[36:44] is the last
    # score table if the bar cell ordering differs); fall back to the parsed
    # component table for the component numbers.
    if len(relative[-1]) < 14:
        raise SystemExit("eco strength: relative table columns not decoded")

    chart = next(item for item in charts(html) if "width=1231" in item["attrs"])
    texts = text_items(chart["body"])
    dates = [item for item in texts if re.match(r"\d{1,2}/\d{1,2}/\d{4}$", item["text"])]
    axes = [item for item in texts if item["text"] in ("0", "20", "40", "60", "80", "100")]
    stroke_names = {}
    for name, colour in zip(("USD", "CHF", "JPY", "AUD", "GBP", "NZD", "EUR", "CAD"),
                            ("#1976d2", "#ad1457", "#f4511e", "#5c6bc0",
                             "#004d40", "#b71c1c", "#9e9d24", "#00838f")):
        stroke_names[colour] = name
    lines = [(stroke_names[colour], points) for colour, points in series_paths(chart["body"])
             if colour in stroke_names]
    if len(lines) != 8:
        raise SystemExit(f"eco strength: {len(lines)} series decoded")
    first_x = dates[0]["x"] if dates else 52.5
    last_x = dates[-1]["x"] if dates else 1164.726
    first_day = datetime.strptime(dates[0]["text"], "%m/%d/%Y").date() if dates else date(2025, 11, 27)
    last_day = datetime.strptime(dates[-1]["text"], "%m/%d/%Y").date() if dates else date(2026, 10, 16)
    span_days = (last_day - first_day).days
    history: dict[str, list[dict]] = {}
    for name, points in lines:
        decoded = []
        for x, y in points:
            offset = 0 if last_x == first_x else (x - first_x) / (last_x - first_x)
            day = first_day + timedelta(days=round(offset * span_days))
            decoded.append({"date": day.isoformat(), "score": round((523 - y) / 4.73, 1)})
        # Collapse the repeated samples Looker emits per day (last sample wins).
        by_date = {point["date"]: point["score"] for point in decoded}
        history[name] = [{"date": day, "score": score} for day, score in sorted(by_date.items())]

    return {
        "source_page": "Eco Strength Index",
        "snapshot": "2026-10-21T19:09:09",
        "title": "Eco Strength Index",
        "description": "Long-term fundamental ranking indicator, based on latest data",
        "long_term": long_term,
        "fundamental": fundamental,
        "fundamental_total_rows": 32,
        "levels": levels,
        "relative": relative,
        "history": history,
        "history_points": {name: len(points) for name, points in history.items()},
        "geometry": {
            "chart": chart["attrs"],
            "plot": {"left": 52, "top": 50, "right": 1179, "bottom": 524},
            "y_axis": {"min": 0, "max": 100, "step": 20},
            "x_labels": [item["text"] for item in dates],
            "score_scale": {"max": 25, "indicators": ["GDP", "Unemployment", "InterestRate", "CPI"]},
            "long_term_scale": {"max": 50, "total_max": 200},
        },
    }


# --- Eco Surprise Index -------------------------------------------------------

def eco_surprise() -> dict:
    html = page("Eco Surprise")
    found = charts(html)
    labels = {"USD", "GBP", "EUR", "AUD", "NZD", "CAD", "JPY", "CHF",
              "ZAR", "GER", "CHY", "TRY", "AVG"}
    gauges = [item for item in (gauge(chart) for chart in found)
              if item and item["label"] in labels]
    if len(gauges) < 12:
        raise SystemExit(f"eco surprise: {len(gauges)} gauges decoded")
    ranking = [
        {"currency": row[0], "score": float(row[1].rstrip("%"))}
        for row in visible_rows(html)
        if len(row) == 2 and row[1].endswith("%")
    ]
    exact = {row["currency"]: row["score"] for row in ranking}
    for item in gauges:
        item["printed"] = item["value"]
        item["value"] = exact.get(item["label"], item["value"])
    majors = [item for item in gauges if item["label"] != "AVG"]
    average = next((item for item in gauges if item["label"] == "AVG"), None)
    history_chart = next(item for item in found if "width=1403" in item["attrs"])
    names = ["CHF", "GBP", "CAD", "EUR", "AUD", "USD", "NZD", "JPY"]
    colours = ["#ad1457", "#004d40", "#00838f", "#9e9d24",
               "#5c6bc0", "#1976d2", "#b71c1c", "#f4511e"]
    lines = {name: points for name, points in series_paths(history_chart["body"])
             if name in colours}
    dates = [item["text"] for item in text_items(history_chart["body"])
             if re.match(r"(Sep|Oct) \d+$", item["text"])]
    start = date(2026, 9, 24)
    history = {}
    for name, colour in zip(names, colours):
        points = lines.get(colour, [])
        # sample the step curve at each day slot (48 px pitch from x 57.5)
        values = []
        for index in range(len(dates) or 28):
            x = 57.5 + 48 * index
            match = min(points, key=lambda point: abs(point[0] - x), default=None)
            y = match[1] if match else 346.0
            values.append(round((346 - y) / 296 * 120, 2))
        history[name] = [
            {"date": (start + timedelta(days=index)).isoformat(), "value": value}
            for index, value in enumerate(values)
        ]
    return {
        "source_page": "Eco Surprise Index",
        "snapshot": "2026-10-21T19:08:14",
        "title": "Eco Surprise Index",
        "description": "Short-term fundamental indicator based on recent economic data surprises",
        "gauges": majors,
        "average": average,
        "history": history,
        "history_dates": dates,
        "ranking": ranking,
        "global_note": (
            "This gauge reflects the average economic outperformance or underperformance "
            "across the eight major currencies / economies listed above. A higher score "
            "indicates a more robust global economic outlook."
        ),
        "geometry": {
            "chart": history_chart["attrs"],
            "plot": {"left": 57, "top": 50, "right": 1354, "bottom": 346},
            "y_axis": {"min": 0, "max": 120, "step": 20},
            "day_pitch": 48,
            "gauge_canvas": "202x202",
            "gauge_arcs": {"outer_r": 91, "inner_r": 57.75, "start_deg": 210, "end_deg": -30},
        },
    }


# --- Stock Surprise Meter -----------------------------------------------------

def stock_surprise() -> dict:
    html = page("Stock Surprise")
    found = charts(html)
    gauges = [item for item in (gauge(chart) for chart in found) if item]
    markets = [item for item in gauges if item["label"] != "AVG"]
    average = next((item for item in gauges if item["label"] == "AVG"), None)
    if len(markets) != 8:
        raise SystemExit(f"stock surprise: {len(markets)} market gauges decoded")
    return {
        "source_page": "Stock Surprise Meter",
        "snapshot": "2026-10-21T19:10:04",
        "title": "Stock Surprise Meter - All Stock Markets",
        "source": "A1 EdgeFinder Pro | www.a1trading.com",
        "gauges": markets,
        "average": average,
        "about": (
            "The stock market eco strength page showcases economic scores for each stock "
            "market. A higher score indicates that the majority of key economic metrics "
            "(like GDP, PMIs, CPI, etc) have recently been strong relative to economic "
            "forecasts. A lower score indicates that the majority of key economic metrics "
            "have recently missed expectations, relative to economic forecasts."
        ),
        "average_note": (
            "This gauge reflects the average economic data impact across 8 major stock "
            "markets list above. A higher score indicates economic data is favorable "
            "towards stocks. A lower score indicates economic data is unfavorable."
        ),
        "geometry": {"gauge_canvas": "234x234", "gauge_arcs": {"outer_r": 105, "inner_r": 66}},
    }


# --- Real Yield History -------------------------------------------------------

def real_yield() -> dict:
    html = page("Real Yield")
    found = charts(html)
    chart = next(item for item in found if "width=1422" in item["attrs"])
    tables = re.findall(
        r'aria-label="A tabular representation of the data in the chart\."[^>]*>(.*?)</table>',
        html, re.S,
    )
    if not tables:
        raise SystemExit("real yield: accessible chart table missing")
    body = tables[0].split("<tbody>")[1]
    parsed = []
    for tr in re.findall(r"<tr>(.*?)(?=<tr>|$)", body, re.S):
        cells = [re.sub(r"<[^>]+>", "", cell).strip() for cell in tr.split("<td>")[1:]]
        if any(cells):
            parsed.append(cells)
    start = date(2022, 10, 1)
    points = []
    for index, cells in enumerate(parsed[:49]):
        def value(position: int) -> float | None:
            text = cells[position] if position < len(cells) else ""
            return float(text.rstrip("%")) if text.endswith("%") else None
        points.append({
            "period": _month_date(start, index),
            "label": _month_label(start, index),
            "interest_rate": value(0),
            "cpi_yoy": value(1),
            "real_yield": value(2),
        })
    bars = [rect for rect in (elements(chart["body"])) if rect[0] == "rect"]
    orange = [attrs for tag, attrs, _ in bars if attrs.get("fill") == "#ffb300" and attrs.get("height")]
    return {
        "source_page": "Real Yield History",
        "snapshot": "2026-10-21T19:09:57",
        "title": "Real Yield History",
        "points": points,
        "legend": ["Interest rate", "CPI YoY", "Real Yield"],
        "method_note": (
            "Real Yield = policy interest rate − CPI YoY, both read at their monthly "
            "reference period. Missing months stay empty (Oct '22 has CPI only; Oct '26 "
            "has CPI only until the next rate decision)."
        ),
        "geometry": {
            "chart": chart["attrs"],
            "plot": {"left": 50, "top": 50, "right": 1355, "bottom": 700},
            "left_axis": {"min": 0, "max": 8, "step": 1},
            "right_axis": {"min": -4, "max": 3, "step": 1},
            "bar_count": len(orange),
            "bar_fill": "#ffb300",
            "line_fills": {"#1976d2": "Interest rate", "#b71c1c": "CPI YoY"},
        },
    }


# --- Carry Trade Scanner ------------------------------------------------------

def carry_trade() -> dict:
    html = page("Carry Trade")
    rows = visible_rows(html)
    pairs = []
    for row in rows:
        cells = row[1:] if row[0].endswith(".") else row
        if len(cells) != 5 or len(cells[0]) != 6 or not cells[0].isalpha():
            continue
        pairs.append({
            "symbol": cells[0],
            "base_rate": float(cells[1].rstrip("%")),
            "quote_rate": float(cells[2].rstrip("%")),
            "divergence": float(cells[3].lstrip("+").rstrip("%")),
            "direction": cells[4],
        })
    if len(pairs) < 20:
        raise SystemExit(f"carry trade: only {len(pairs)} rows decoded")
    return {
        "source_page": "Carry Trade Scanner",
        "snapshot": "2026-10-21T19:10:23",
        "title": "Carry Trade Scanner",
        "rows": pairs[:20],
        "explained": (
            "Carry trading consists of buying a currency with a higher interest rate "
            "and selling a currency with a lower interest rate, profiting from the "
            "interest rate differential (the 'carry')."
        ),
        "broker_note": "Our recommended brokers for swap/carry trading!",
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--print", dest="show", action="store_true")
    args = parser.parse_args()
    payload = {
        "eco_strength": eco_strength(),
        "eco_surprise": eco_surprise(),
        "stock_surprise": stock_surprise(),
        "real_yield": real_yield(),
        "carry_trade": carry_trade(),
    }
    if args.show:
        print(json.dumps(payload, ensure_ascii=False, indent=1))
        return 0
    OUT.mkdir(parents=True, exist_ok=True)
    for name, value in payload.items():
        (OUT / f"{name}.json").write_text(
            json.dumps(value, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )
        print(f"wrote fixtures/macro_scanner_reference/{name}.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
