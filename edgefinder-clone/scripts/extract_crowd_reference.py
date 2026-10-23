"""Extract the data behind the exported Looker Studio *Crowd Sentiment* pages.

The snapshots in ``pages/Crowd Sentiment`` are viewer DOM dumps: each widget is
an absolutely positioned ``div`` and each chart is an inline SVG with absolute
pixel coordinates.  This script decodes them into ``fixtures/crowd_reference``
so the clone's numbers can be diffed against the originals without eyeballing a
1 MB HTML file, and so the chart geometry (plot box, bar pitch, axis steps) can
be rebuilt at the same coordinates instead of guessed.

Decoding rules, all confirmed by re-deriving the printed labels:

* ``Retail Sentiment`` — 100 % stacked Long/Short bars, x 132..1331 for 100 %,
  row pitch 36 px, labels printed at the Long edge and at the fixed Short edge
  (x 1375).  The 222x782 stripe is the *Contrarian Signal* column: solid blocks
  red above 60 % long, blue below 40 %, grey in between.
* ``Retail Sent. History`` — the Long/Short chart is stacked from a 222 baseline
  (Long) and a 41 top (Short); the combo chart carries the price line on the
  right axis (0.01 per 61.67 px) and the net positioning bars on their own
  ~2.99 px/% scale.
* ``AAII Sentiment`` — the weekly survey percentages are printed next to every
  point, so the values are read from the text, not measured.
* ``Put-Call Ratio`` — the line is a 5-day MA on a 0.8..1.5 axis (0.1 per
  100 px); the two horizontal lines are the High Put / High Call thresholds.
* ``Net Options Volume`` and ``Put & Call Walls`` — table rows plus the bar
  geometry of their charts.

Usage:
    py scripts/extract_crowd_reference.py            # writes the fixtures
    py scripts/extract_crowd_reference.py --print    # prints, writes nothing
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGES = ROOT / "pages" / "Crowd Sentiment"
OUT = ROOT / "fixtures" / "crowd_reference"


# --- generic SVG/HTML helpers -------------------------------------------------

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


def rects(body: str) -> list[dict]:
    out = []
    for tag, attrs, _ in elements(body):
        if tag != "rect" or "height" not in attrs:
            continue
        out.append({
            "x": round(num(attrs.get("x")), 3),
            "y": round(num(attrs.get("y")), 3),
            "w": round(num(attrs.get("width")), 3),
            "h": round(num(attrs.get("height")), 3),
            "fill": attrs.get("fill"),
        })
    return out


def path_d(raw: str) -> str:
    """The `d` attribute of a path tag (Looker leaves it unquoted)."""
    match = re.search(r'd=("[^"]*"|\'[^\']*\'|[^\s>]+)', raw)
    return (match.group(1).strip("\"'") if match else "")


def path_points(d: str) -> list[tuple[float, float]]:
    pairs = re.findall(r"M?\s*(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)", d)
    return [(round(float(x), 3), round(float(y), 3)) for x, y in pairs]


def longest_path(body: str, stroke: str) -> str:
    """The longest path drawn in `stroke` — the series, not its legend swatch."""
    candidates = [path_d(raw) for raw in re.findall(r"<path([^>]*)>", body)
                  if f"stroke={stroke}" in raw]
    return max(candidates, key=len, default="")


def html_rows(html: str) -> list[list[str]]:
    rows = []
    for block in re.findall(r'<div class="row block-\d+ index-\d+"[^>]*>([\s\S]*?)</div></div>', html):
        cells = re.findall(r"<span class=cell-value[^>]*>(.*?)</span>", block, re.S)
        cells = [re.sub(r"<[^>]+>", "", cell).strip() for cell in cells]
        if cells:
            rows.append(cells)
    return rows


# --- Retail Sentiment ---------------------------------------------------------

def retail_sentiment() -> dict:
    html = page("Retail Sentiment")
    found = charts(html)
    stripe, main = found[0], found[1]
    # The stripe's blocks are 36 px apart, one per row, in row order.
    blocks = [rect for rect in rects(stripe["body"])
              if rect["w"] == 180 and rect["fill"] in ("#e63607", "#767676", "#3f48cc")]
    # Names (font 18) and labels (font 16) come from the main chart.
    texts = text_items(main["body"])
    names = [item for item in texts if abs(item["size"] - 18) < 0.1 and item["x"] < 130]
    labels = [item for item in texts if abs(item["size"] - 16) < 0.1 and "%" in item["text"]]
    if len(names) * 2 != len(labels):
        raise SystemExit(f"retail sentiment: {len(names)} names vs {len(labels)} labels")
    half = len(names)
    rows = []
    for index, name in enumerate(names):
        long_text = labels[index]["text"]
        short_text = labels[index + half]["text"]
        rows.append({
            "symbol": name["text"],
            "long_pct": float(long_text.rstrip("%")),
            "short_pct": float(short_text.rstrip("%")),
            "label_y": name["y"],
        })
    if len(blocks) != len(rows):
        raise SystemExit(f"retail sentiment: {len(blocks)} stripes vs {len(rows)} rows")
    for row, block in zip(rows, blocks):
        row["signal"] = {"#e63607": "red", "#767676": "grey", "#3f48cc": "blue"}.get(block["fill"], "?")
        row["stripe_y"] = block["y"]
    return {
        "source_page": "Retail Sentiment",
        "snapshot": "2026-10-21T16:03:08",
        "filter": "Category : Major Currency Pairs, Metals, Indices, Commodities",
        "note": "This script is interrupted every morning, returning at 10:00h",
        "note_stamp": "Oct 21, 2026, 9:31:47 AM",
        "rows": rows,
        "geometry": {
            "chart": "1437x763",
            "plot_left": 132,
            "plot_right": 1331,
            "plot_width": 1199,
            "row_pitch": 36.26,
            "first_row_y": 24,
            "bar_height": 29,
            "label_x_long": None,
            "label_x_short": 1375,
            "name_x": 113,
            "stripe": {"width": 222, "height": 782, "block_x": 21, "block_w": 180},
        },
        "signal_rule": {"red": "long_pct >= 60", "blue": "long_pct <= 40", "grey": "otherwise"},
    }


# --- Retail Sent. History -----------------------------------------------------

def retail_history() -> dict:
    html = page("Retail Sent. History (21_10_2026 16：04")
    found = charts(html)
    stacked, combo = found[1], found[3]
    long_bars = [r for r in rects(stacked["body"]) if r["fill"] == "#0088ff"][1:]
    short_bars = [r for r in rects(stacked["body"]) if r["fill"] == "#ee6262"][1:]
    if len(long_bars) != len(short_bars):
        raise SystemExit("retail history: long/short bar count diverged")
    # The combo chart repeats the same net book as bars (its own scale) with the
    # price line on the right axis. Bars are aligned to the stacked chart by x
    # centre, so the price can be read per session.
    net_bars = [r for r in rects(combo["body"]) if r["fill"] == "#1976d2" and r["y"] > 40]
    price = path_points(longest_path(combo["body"], "#ffffff"))
    points = []
    for index, (long_bar, short_bar) in enumerate(zip(long_bars, short_bars)):
        total = long_bar["h"] + short_bar["h"]
        centre = long_bar["x"] + long_bar["w"] / 2 + 12.4  # combo plot starts 13 px later
        point = {
            "session": index,
            "long_pct": round(long_bar["h"] / total * 100, 1),
            "short_pct": round(short_bar["h"] / total * 100, 1),
            "net_pct": round((long_bar["h"] - short_bar["h"]) / total * 100, 1),
        }
        match = min(price, key=lambda item: abs(item[0] - centre), default=None)
        if match is not None:  # nearest session slot; the pitch is 30.4 px
            point["price"] = round(1.17 - (match[1] - 49.8) / 61.6667 * 0.01, 4)
        points.append(point)
    # Sessions are weekdays: 2026-08-24 (Mon) through 2026-10-21 (Wed) = 43.
    sessions, day = [], date(2026, 8, 24)
    while len(sessions) < len(points):
        if day.weekday() < 5:
            sessions.append(day.isoformat())
        day += timedelta(days=1)
    if len(sessions) > len(points):
        raise SystemExit(f"retail history: {len(points)} bars but {len(sessions)} weekdays")
    for point, session in zip(points, sessions):
        point["date"] = session
    # The bars' own scale, recovered from the net values they plot.
    scales = [bar["h"] / abs(point["net_pct"])
              for bar, point in zip(net_bars, points) if point["net_pct"]]
    return {
        "source_page": "Retail Sent. History",
        "snapshot": "2026-10-21T16:04:20",
        "symbol": "EURUSD",
        "points": points,
        "geometry": {
            "stacked": {"chart": "1452x311", "plot_top": 40, "plot_bottom": 223,
                        "baseline_y": 222, "first_bar_x": 74, "bar_width": 24.5,
                        "pitch": 30.4, "y_axis": [0, 100, 20]},
            "combo": {"chart": "1457x435", "plot": [68, 43, 1323, 371],
                      "zero_y": 234.8, "price_axis": [1.11, 1.17, 0.01],
                      "net_px_per_pct": round(sum(scales) / len(scales), 2) if scales else 2.99},
        },
        "legend": ["Price", "Net Retail Positioning(Long%-Short%)"],
        "lower_legend": ["RetailSentiment Long", "RetailSentiment Short"],
    }


# --- AAII Sentiment -----------------------------------------------------------

def aaii() -> dict:
    html = page("AAII")
    found = charts(html)
    stacked, bullish, bearish = found[10], found[11], found[12]

    def printed(chart: dict, colour: str) -> list[float]:
        """The values printed next to each point (Looker labels every point)."""
        return [float(item["text"].rstrip("%")) for item in text_items(chart["body"])
                if item["text"].endswith("%") and item["fill"] == colour]

    bull = printed(bullish, "#1976d2")
    bear = printed(bearish, "#ee6262")
    # The wide chart prints the week range on its date axis; the range is
    # truncated in the narrow charts, so the wide one is authoritative.
    ranges = [item["text"] for item in text_items(stacked["body"])
              if item["text"][:3] in ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul",
                                      "Aug", "Sep", "Oct", "Nov", "Dec")]
    ranges = [text for text in ranges if "2026" in text]
    # The wide chart truncates to "Jun 29, 2026…"; the narrow axis keeps more.
    long_ranges = [item["text"] for item in text_items(bullish["body"])
                   if "2026 to" in item["text"]]
    rows = []
    for index, text in enumerate(long_ranges):
        start = text.split(" to ")[0]
        month, day = start.split()[0], start.split()[1].rstrip(",")
        rows.append({
            "week": text,
            "week_start": _month_day(month, day),
            "bullish": bull[index] if index < len(bull) else None,
            "bearish": bear[index] if index < len(bear) else None,
            "neutral": (round(100 - bull[index] - bear[index], 1)
                        if index < len(bull) and index < len(bear) else None),
        })
    return {
        "source_page": "AAII Sentiment",
        "snapshot": "2026-10-21T16:10:12",
        "title": "AAII Investor Sentiment Survey",
        "description": (
            "The American Association of Individual Investors (AAII) surveys a number of "
            "individual investors and asks where they think the market will go in the next "
            "6 months. This survey is taken every 7 days to accumulate weekly data and history "
            "of the overall individual bias in the market. The survey ends and is updated by "
            "Wednesday at 11:59 p.m. EST"
        ),
        "averages": {"bullish": 37.5, "neutral": 31.0, "bearish": 31.5},
        "weeks": rows,
        "week_labels_printed": len(ranges),
        "geometry": {
            "stacked": {"chart": "1376x725", "plot": [56, 62, 1320, 582],
                        "y_axis": [0, 100, 10], "label_x": 141, "pitch": 78.2},
            "bullish": {"chart": "1376x390", "y_axis": [20, 60, 10], "pitch": 80.625},
            "bearish": {"chart": "1376x426", "y_axis": [20, 70, 10], "pitch": 80.625},
        },
    }


def _month_day(name: str, day: str) -> str:
    months = {m: i for i, m in enumerate(
        ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}
    return f"2026-{months[name[:3]]:02d}-{int(day):02d}"


# --- Options pages ------------------------------------------------------------

def put_call_ratio() -> dict:
    html = page("Put-Call Ratio")
    chart = charts(html)[2]
    body = chart["body"]
    points = path_points(longest_path(body, "#ffffff"))
    texts = text_items(body)
    axis = {item["text"]: item["y"] for item in texts if item["text"] in ("0.8", "1.5")}
    def horizontal_y(stroke: str) -> float:
        points = path_points(longest_path(body, stroke))
        return points[0][1] if points else 0.0

    high_put = horizontal_y("#ef6261")
    high_call = horizontal_y("#669df6")
    x_labels = [item for item in texts if item["text"][:3] in ("Sep", "Oct")]
    y0 = axis.get("0.8", 744.5)
    y1 = axis.get("1.5", 44.5)
    per_unit = (y0 - y1) / 0.7

    def value(y: float) -> float:
        return round(0.8 + (y0 - y) / per_unit, 4)

    start = date(2026, 9, 6)
    series = []
    for x, y in points:
        offset = round((x - 89.0) / 29.644)
        series.append({"date": (start + timedelta(days=offset)).isoformat(), "pcr_5d_ma": value(y)})
    return {
        "source_page": "Put-Call Ratio (5 day MA)",
        "snapshot": "2026-10-21T16:08:23",
        "symbol": "SPX500",
        "y_axis": {"min": 0.8, "max": 1.5, "step": 0.1, "px_per_unit": round(per_unit, 2)},
        "thresholds": {"high_put_volume": value(high_put), "high_call_volume": value(high_call)},
        "series": series,
        "x_labels": [item["text"] for item in x_labels],
    }


def net_options_volume() -> dict:
    html = page("Net Options Volume")
    rows = html_rows(html)
    chart = charts(html)[2]
    texts = text_items(chart["body"])
    axis = {item["text"]: item["y"] for item in texts if item["text"] in ("0", "300K")}
    bars = [r for r in rects(chart["body"]) if r["fill"] and r["h"] > 5 and r["w"] > 400]
    zero = axis.get("0", 351.5)
    top = axis.get("300K", 57.5)
    per_unit = (zero - top) / 300_000
    names = [item["text"] for item in texts if item["fill"] == "#bdbdbd" and item["x"] < 300
             and item["text"] not in ("close",)]
    values = []
    for bar in bars:
        signed = (bar["w"] if bar["x"] <= 100 else -bar["w"])
        values.append(round(signed / per_unit))
    return {
        "source_page": "Net Options Volume",
        "snapshot": "2026-10-21T16:09:06",
        "symbol": "SPX500",
        "title": "Net Options Volume (Call-Put Volume Spread)",
        "note": "Note: Put-Call volume updates around 4-5 AM EST daily",
        "cross_section": [{"symbol": row[1], "date": row[0]} for row in rows if len(row) == 2],
        "axis": {"min": 0, "max": 300_000, "label": "300K"},
        "bars": values[: len(names)] if names else values,
    }


def walls_curve(html: str, call: list[dict], put: list[dict]) -> tuple[list[dict], dict]:
    """The open-interest curve the export prints behind the wall chart.

    The chart carries a "tabular representation of the data in the chart" (its
    accessibility table): 131 rows of calls / puts open interest in strike
    order but *no strike column* — the strikes are the chart's category axis,
    whose labels are thinned to one row in seven (845, 822, 815, ..., 703).
    The row -> strike mapping is re-derived here from two printed witnesses and
    checked against all of them:

    * the 24 walls of the page's own table, each located in the curve by its
      open interest (the value pins the row, the row inherits the strike);
    * the 19 axis ticks, which must land on every seventh row.

    Both agree the chain is the union of two grids — every 5th strike from 695
    to 845 and every strike from 700 to 824 — exactly 131 strikes: rows 0..4
    are 845..825 (the 5-point grid above the dense band), rows 5..129 are
    824..700 (the 1-point band), row 130 is 695 (the 5-point grid below it).
    The open interest itself corroborates the grid: the 5-point strikes carry
    the book (845..825 hold 25k..65k call contracts where their 1-point
    neighbours hold 1k..3k, and the last row holds 52,922 puts against 2,149
    at 701), so a non-grid last row does not fit either.

    The capture draws puts as negative bars; they are stored as positive open
    interest, like the wall tables. Its two "Current Price" columns are the
    drawn price line's values: 0 across the curve except at rows 59-60 (the
    770/769 strikes), where the line jumps (−137,021/+137,021 and
    −84,065/+84,065). They are stored verbatim; the "Set Spot Price Line" flag
    reads 0 in every row (no spot line was set).
    """
    tables = []
    for match in re.finditer(
        r'<div aria-label="A tabular representation of the data in the chart\."[^>]*><table>(.*?)</table>',
        html,
        re.S,
    ):
        rows = []
        for row in re.findall(r"<tr>(.*?)(?=<tr>|\Z)", match.group(1), re.S):
            cells = re.findall(r"<td>([^<]*)", row)
            if cells:
                rows.append(cells)
        tables.append(rows)
    if not tables or any(table != tables[0] for table in tables[1:]):
        raise SystemExit("walls: the accessibility tables are missing or disagree")
    rows = tables[0]
    if len(rows) != 131 or any(len(row) != 5 for row in rows):
        raise SystemExit(f"walls: expected 131 five-cell curve rows, got {len(rows)}")

    def cell(value: str) -> int:
        value = value.replace(",", "").strip()
        return int(value) if value else 0

    if any(cell(row[4]) for row in rows):
        raise SystemExit("walls: the capture's Set Spot Price Line column is not empty")
    if any(cell(row[1]) > 0 or cell(row[0]) < 0 for row in rows):
        raise SystemExit("walls: the capture must draw puts as negative bars")
    curve = [
        {"call_oi": cell(row[0]), "put_oi": -cell(row[1]), "current_price": [cell(row[2]), cell(row[3])]}
        for row in rows
    ]

    # The page's own wall table is the printed witness: a wall's open interest
    # pins its row in the curve, and that row inherits the wall's strike.
    anchors: dict[int, int] = {}
    for walls, side in ((call, "call_oi"), (put, "put_oi")):
        for wall in walls:
            hits = [index for index, row in enumerate(curve) if row[side] == wall["open_interest"]]
            if len(hits) != 1 or hits[0] in anchors:
                raise SystemExit(f"walls: {side} {wall['open_interest']} pins {hits} of the curve rows")
            anchors[hits[0]] = int(wall["strike"])

    # Row -> strike for the anchored rows: piecewise-linear between the wall
    # anchors (5 strikes per row across rows 2..4, 1 per row below).
    strikes: dict[int, int] = {}
    ordered_anchors = sorted(anchors.items())
    for (row_a, strike_a), (row_b, strike_b) in zip(ordered_anchors, ordered_anchors[1:]):
        step, rest = divmod(strike_a - strike_b, row_b - row_a)
        if rest or step not in (1, 5):
            raise SystemExit(f"walls: anchors {strike_a}@{row_a} -> {strike_b}@{row_b} are off-grid")
        for row in range(row_a, row_b + 1):
            value = strike_a - step * (row - row_a)
            if strikes.setdefault(row, value) != value:
                raise SystemExit(f"walls: row {row} is claimed by two anchors")
    # Rows 0..1 continue the top segment's 5-strike grid (row 0 is the first
    # axis tick, 845).
    for row in (0, 1):
        strikes[row] = strikes[2] + 5 * (2 - row)

    # The axis ticks: one label per seventh row, derived by matching every
    # printed tick against the rows above and checked as an even spacing.
    chart = charts(html)[0]
    ticks = sorted(
        (item for item in text_items(chart["body"])
         if re.fullmatch(r"\d{3}", item["text"]) and item["x"] < 100),
        key=lambda item: item["y"],
    )
    tick_values = [int(item["text"]) for item in ticks]
    tick_rows = {k: row for k, value in enumerate(tick_values)
                 for row, strike in strikes.items() if strike == value}
    spacings = {row // k for k, row in tick_rows.items() if k}
    if len(tick_rows) != len(tick_values) or len(spacings) != 1:
        raise SystemExit("walls: the axis ticks do not line up with the curve rows")
    spacing = spacings.pop()
    if any(tick_rows.get(k) != k * spacing for k in range(len(tick_values))):
        raise SystemExit("walls: the axis ticks are not evenly spaced across the rows")

    # The chain grid the rows fit: every 5th strike from 695 to 845 plus every
    # strike from 700 to 824 — 131 strikes exactly. Rows 0..129 are its first
    # 130, so the last row is the one grid strike left (695); the row count
    # pins it (a 699 would need a 132-row every-5 grid unrepresented below the
    # band).
    grid = sorted(set(range(695, 846, 5)) | set(range(700, 825)), reverse=True)
    built = [strikes[row] for row in sorted(strikes)]
    if len(grid) != 131 or built != grid[:130]:
        raise SystemExit("walls: the curve rows do not fit the chain strike grid")
    built.append(grid[130])

    out_rows = [
        {"strike": strike, "call_oi": row["call_oi"], "put_oi": row["put_oi"],
         "current_price": row["current_price"]}
        for strike, row in zip(built, curve)
    ]
    evidence = {
        "rows": len(out_rows),
        "strike_grid": "every 5th strike from 695 to 845 plus every strike from 700 to 824 (union, descending)",
        "axis_ticks": {str(k * spacing): value for k, value in enumerate(tick_values)},
        "price_columns": "the two Current Price columns are the drawn price line's values (0 except rows 59-60); the Set Spot Price Line flag reads 0 everywhere",
        "put_sign": "the chart draws puts as negative bars; stored as positive open interest",
    }
    return out_rows, evidence


def walls() -> dict:
    html = page("Put & Call Walls")
    rows = html_rows(html)
    call = []
    put = []
    for side, strike, oi in (row[:3] for row in rows if len(row) == 3):
        item = {"strike": float(strike.replace(",", "")), "open_interest": int(oi.replace(",", ""))}
        (call if "Call" in side else put).append(item)
    curve, evidence = walls_curve(html, call, put)
    return {
        "source_page": "Put & Call Walls (Open interest - options)",
        "snapshot": "2026-10-21T16:09:55",
        "symbol": "SPY",
        "call_wall": call,
        "put_wall": put,
        "curve": curve,
        "curve_evidence": evidence,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--print", dest="show", action="store_true")
    args = parser.parse_args()
    payload = {
        "retail_sentiment": retail_sentiment(),
        "retail_history": retail_history(),
        "aaii": aaii(),
        "put_call_ratio": put_call_ratio(),
        "net_options_volume": net_options_volume(),
        "walls": walls(),
    }
    if args.show:
        print(json.dumps(payload, ensure_ascii=False, indent=1))
        return 0
    OUT.mkdir(parents=True, exist_ok=True)
    for name, value in payload.items():
        (OUT / f"{name}.json").write_text(
            json.dumps(value, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )
        print(f"wrote fixtures/crowd_reference/{name}.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
