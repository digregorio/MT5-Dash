"""Extract the five pages under ``pages/others`` (captured 22/10/2026).

The five exports share the same Looker chrome but publish their content in three
different ways, and each is extracted by the representation it actually uses:

* **AI News Feed** — two Looker tables: 54 asset headlines (rank, asset,
  headline, update date, test score) and six news items (rank, date-time,
  headline, body).  Every cell is text in the DOM.
* **Economic Calendar** — 38 day cards, each with a day header, the export's
  alternating fill and a solid yellow border on the current day, plus 44 events
  (time, currency, indicator, actual/expected/previous; the actual carries a
  green/red tone).
* **Data Updates Log** — two Looker tables: 18 metric rows (last update,
  frequency, time since, time until — one row's "until" is the provider's own
  error sentence) and the 12 visible price quotes out of 54.
* **Geopolitical Risk Tracker** — a line chart whose values are **not** in the
  accessibility table (it only lists the 70/30 thresholds).  The series is
  decoded from the 28 data circles against the plotted 0–100 axis, and the
  export's own axis labels are kept verbatim.
* **Market Heatmap** — 54 cards (asset, market price, absolute change, daily
  change %) with the viewer's conditional fill, plus the chart's -1.5 %…2.5 %
  axis.  The fill is captured per card: it is not a monotone function of the
  printed percentage (see ``fill_note``).

Usage:
    py scripts/extract_others_reference.py            # write fixtures
    py scripts/extract_others_reference.py --print    # no write
"""
from __future__ import annotations

import argparse
import html as html_lib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGES = ROOT / "pages" / "others"
OUT = ROOT / "fixtures" / "others_reference"

STAMP = re.compile(r"\(\d{2}_\d{2}_\d{4} (\d{2})[：:](\d{2})[：:](\d{2})\)")
ZERO_WIDTH = "\u200b\u200c\u200d\u2060\ufeff"
FILL = re.compile(r"background-color:\s*([^;\"']+)", re.I)


def _text(fragment: str) -> str:
    text = html_lib.unescape(re.sub(r"<[^>]+>", " ", fragment))
    return re.sub(r"\s+", " ", text.translate({ord(ch): None for ch in ZERO_WIDTH})).strip()


def _number(printed: str | None) -> float | None:
    if printed in (None, "", "-"):
        return None
    cleaned = printed.replace(",", "").replace("%", "").replace("$", "").strip()
    try:
        return float(cleaned)
    except ValueError:
        return None


def _captured_at(path: Path) -> str:
    match = STAMP.search(path.name)
    if not match:
        raise ValueError(f"no capture stamp in {path.name!r}")
    hour, minute, second = match.groups()
    day = re.search(r"(\d{2})_(\d{2})_(\d{4})", path.name)
    assert day is not None
    return f"{day.group(3)}-{day.group(2)}-{day.group(1)}T{hour}:{minute}:{second}"


def _source(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def _header(title: str, section: str = "Others") -> dict:
    return {
        "header": "EdgeFinder Free Week (Oct. 19th-Oct 27th, 2026)",
        "section": section,
        "title": title,
    }


# --- Looker table ------------------------------------------------------------


TITLE = re.compile(r'title=(?:"([^"]*)"|([^\s>]+))')


def _looker_table(block: str) -> dict:
    """Header titles + rows of the table body (the pinned column is empty)."""
    headers = []
    for match in re.finditer(r'<div class="?colName[^>]*?>', block):
        title = TITLE.search(match.group(0))
        headers.append(_text(next(group for group in title.groups() if group) if title else ""))
    body = block.split("centerColsContainer", 1)[-1]
    segments = re.split(r'<div class="row block-0 index-(\d+)"', body)
    rows = []
    for offset in range(1, len(segments), 2):
        chunk = segments[offset + 1]
        cells = [
            _text(value)
            for value in re.findall(r"<span class=cell-value[^>]*>(.*?)</span>", chunk, re.S)
        ]
        if cells:
            rows.append({"index": int(segments[offset]), "cells": cells})
    return {"headers": headers, "rows": rows}


def _tables(text: str) -> list[dict]:
    blocks = []
    for match in re.finditer(r"<upgraded-table\b", text):
        end = text.find("</upgraded-table>", match.start())
        blocks.append(_looker_table(text[match.start():end]))
    return blocks


# --- AI News Feed ------------------------------------------------------------


def _ai_news(path: Path) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    tables = _tables(text)
    asset_table, news_table = tables[0], tables[-1]

    asset_rows = []
    for row in asset_table["rows"]:
        cells = row["cells"]
        if len(cells) < 5:
            raise SystemExit(f"AI news asset row {row['index']} has {len(cells)} cells")
        asset_rows.append({
            "rank": int(re.sub(r"\D", "", cells[0]) or 0),
            "asset": cells[1],
            "headline": cells[2],
            "update_time": cells[3],
            "test_score": _number(cells[4]),
            "test_score_printed": cells[4],
        })

    news_rows = []
    for row in news_table["rows"]:
        cells = row["cells"]
        if len(cells) < 4:
            raise SystemExit(f"AI news row {row['index']} has {len(cells)} cells")
        news_rows.append({
            "rank": int(re.sub(r"\D", "", cells[0]) or 0),
            "datetime": cells[1],
            "headline": cells[2],
            "body": cells[3],
        })

    last_updated = re.search(r"Data Last Updated:\s*([^<]+)", text)
    return {
        **_header("AI News Feed"),
        "slug": "ai-news-feed",
        "source": _source(path),
        "captured_at": _captured_at(path),
        "summary_caption": "EdgeFinder AI Generated News Summary",
        "selected_asset": "GOLD",
        "selected_asset_count": 1,
        "data_last_updated": _text(last_updated.group(1)) if last_updated else None,
        "asset_columns": ["#", *[item for item in asset_table["headers"] if item]],
        "news_columns": ["#", *[item for item in news_table["headers"] if item]],
        "asset_headers_printed": asset_table["headers"],
        "news_headers_printed": news_table["headers"],
        "asset_rows": asset_rows,
        "news_rows": news_rows,
        "pagination": {"shown": len(asset_rows), "total": 54},
        "generator_note": (
            "the export is the model's own output: 54 asset headlines with a "
            "'Test Score' plus six market items; the text is generative, not a "
            "feed transcription"
        ),
    }


# --- Economic Calendar -------------------------------------------------------


def _calendar(path: Path) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    cards = []
    for match in re.finditer(r"id=card-(\d+)>(.*?)</header>", text, re.S):
        chunk = match.group(2)
        day = re.search(r"<h1 class=day>([^<]+)</h1>", chunk)
        fill = FILL.search(chunk)
        border = re.search(r"border-style:(\w+)", chunk)
        border_color = re.search(r"border-color:(\w+)", chunk)
        border_width = re.search(r"border-width:(\d+)px", chunk)
        # The text span contains ``<span>`` colour runs of its own, so it can
        # only be closed by the div that wraps it.
        question = re.search(r'id=questionText>(.*?)</span>\s*</div>', chunk, re.S)
        events = _calendar_events(question.group(1) if question else "")
        cards.append({
            "index": int(match.group(1)),
            "day": day.group(1) if day else "",
            "fill": fill.group(1).strip() if fill else None,
            "border": {
                "style": border.group(1) if border else None,
                "color": border_color.group(1) if border_color else None,
                "width_px": int(border_width.group(1)) if border_width else 0,
            },
            "events": events,
        })

    weekday_line = re.search(r"<font style=font-size:36px>(.*?)</font>", text, re.S)
    date_range = re.search(r"calendar_today\s*</?[^>]*>?\s*([A-Z][a-z]{2} \d{1,2}, \d{4} - [A-Z][a-z]{2} \d{1,2}, \d{4})", text)
    if date_range is None:
        date_range = re.search(r"(\w{3} \d{1,2}, \d{4} - \w{3} \d{1,2}, \d{4})", text)
    return {
        **_header("Economic Calendar"),
        "slug": "economic-calendar",
        "source": _source(path),
        "captured_at": _captured_at(path),
        "weekday_headers": (
            html_lib.unescape(re.sub(r"&nbsp;", " ", weekday_line.group(1))).split()
            if weekday_line else []
        ),
        "date_range": date_range.group(1) if date_range else None,
        "days_total": len(cards),
        "events_total": sum(len(card["events"]) for card in cards),
        "today": next((card["day"] for card in cards if card["border"]["style"] == "solid"), None),
        "day_note": (
            "38 weekday cards from 10/18 to 11/30; the export fills them "
            "alternately (#878bc1/#ff8989) and marks the current day (10/22) "
            "with a solid yellow 7px border"
        ),
        "days": cards,
    }


def _calendar_events(fragment: str) -> list[dict]:
    """One event per ``<h5>``; the last ``<h4>`` is its currency and the last
    ``<h3>`` its time.  A currency/time header is printed once and then reused by
    the following events (10/27 prints AUD once for three CPI rows)."""
    tokens = list(re.finditer(r"<(h3|h4|h5|p)\b[^>]*>(.*?)</\1>", fragment, re.S))
    events: list[dict] = []
    current_time = None
    currency = None
    for position, token in enumerate(tokens):
        tag, body = token.group(1), token.group(2)
        if tag == "h3":
            current_time = _text(body)
            continue
        if tag == "h4":
            currency = _text(body)
            continue
        if tag != "h5":
            continue
        end = len(fragment)
        for later in tokens[position + 1:]:
            if later.group(1) in {"h3", "h4", "h5"}:
                end = later.start()
                break
        paragraph = re.search(r"<p\b[^>]*>(.*?)</p>", fragment[token.end():end], re.S)
        actual = expected = previous = None
        tone = None
        if paragraph:
            raw = paragraph.group(1)
            span = re.search(r"Actual:\s*<span([^>]*)>", raw, re.S)
            if span:
                style = span.group(1)
                tone = (
                    "negative" if "red" in style
                    else "positive" if "green" in style
                    else None
                )
            cleaned = html_lib.unescape(re.sub(r"<[^>]+>", "\n", raw)).replace("\xa0", " ")
            parts = {}
            for key, value in re.findall(r"(Actual|Expected|Previous):\s*([^\n]*)", cleaned):
                parts[key] = value.strip().strip('"') or "-"
            actual, expected, previous = parts.get("Actual", "-"), parts.get("Expected", "-"), parts.get("Previous", "-")
        events.append({
            "time": current_time,
            "currency": currency,
            "event": _text(body),
            "actual": actual,
            "actual_tone": tone,
            "expected": expected,
            "previous": previous,
        })
    return events


# --- Data Updates Log --------------------------------------------------------


def _updates_log(path: Path) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    log_table, quote_table = _tables(text)[0], _tables(text)[-1]

    metrics = []
    for row in log_table["rows"]:
        cells = row["cells"]
        if len(cells) < 5:
            raise SystemExit(f"updates row {row['index']} has {len(cells)} cells")
        metrics.append({
            "metric": cells[0],
            "last_update": cells[1],
            "frequency": cells[2],
            "since": cells[3],
            "until": cells[4],
        })

    quotes = []
    for row in quote_table["rows"]:
        cells = row["cells"]
        if len(cells) < 3:
            continue
        quotes.append({
            "asset": cells[0],
            "latest_quote": cells[1],
            "price": cells[2],
            "price_value": _number(cells[2]),
        })

    pagination = re.search(r"(\d+) - (\d+) / (\d+)", text)
    error_row = next((row for row in metrics if "please contact our staff" in row["until"]), None)
    return {
        **_header("Data Updates Log"),
        "slug": "data-updates-log",
        "source": _source(path),
        "captured_at": _captured_at(path),
        "log_columns": log_table["headers"],
        "quote_columns": quote_table["headers"],
        "metrics": metrics,
        "quotes": quotes,
        "quotes_total": int(pagination.group(3)) if pagination else len(quotes),
        "quotes_shown": len(quotes),
        "provider_error_row": error_row["metric"] if error_row else None,
        "provider_error_text": error_row["until"] if error_row else None,
        "note": (
            "the AAII row's 'time until next update' is the provider's own "
            "sentence, not a duration; it is kept verbatim"
        ),
    }


# --- Geopolitical Risk Tracker ----------------------------------------------


def _geo_points(path: Path) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    circles = [
        (float(x), float(y))
        for x, y in re.findall(r"<circle cx=([\d.]+) cy=([-\d.]+) r=4\.5", text)
    ]
    # The series sits inside the plot; the legend marker is above it (y≈29).
    series = [(x, y) for x, y in circles if 50 <= y <= 336]
    if len(series) < 2:
        raise SystemExit("no series circles in the geopolitical export")

    axis = {}
    for value, x, y in _text_nodes(text):
        if value.isdigit() and x <= 60:
            axis[int(value)] = y
    low, high = axis[min(axis)], axis[100]
    bottom, top = 336.0, 51.0  # the plotted rectangle (y=50, height=286)
    span = bottom - top
    if abs((low - high) - span) > 2:
        raise SystemExit(f"axis labels do not span the plot: {low} - {high}")

    points = []
    for index, (x, y) in enumerate(series):
        points.append({
            "index": index,
            "x": round(x, 3),
            "y": round(y, 2),
            "value": round((bottom - y) / span * 100, 2),
        })

    labels = [
        {"date": value, "x": round(x, 3), "y": round(y, 2)}
        for value, x, y in _text_nodes(text)
        if re.match(r"^[A-Z][a-z]{2} \d{1,2}, \d{4}$", value)
    ]
    range_label = re.search(r"(\w{3} \d{1,2}, \d{4} - \w{3} \d{1,2}, \d{4})", text)
    return {
        **_header("Geopolitical Risk Tracker"),
        "slug": "geopolitical-risk",
        "source": _source(path),
        "captured_at": _captured_at(path),
        "series_label": "Geo Risk Score",
        "axis": {"min": 0, "max": 100, "ticks": sorted(axis), "bottom_px": bottom, "top_px": top},
        "thresholds": {"high": 70, "low": 30},
        "date_range": range_label.group(1) if range_label else None,
        "points_total": len(points),
        "points": points,
        "axis_labels": labels,
        "label_note": (
            "the chart thins its date labels (every second day); the 28 plotted "
            "points have no printed date, so only the axis labels are named"
        ),
    }


def _text_nodes(text: str) -> list[tuple[str, float, float]]:
    nodes = []
    for attrs, body in re.findall(r"<text([^>]*)>(.*?)</text>", text, re.S):
        mx = re.search(r"x=([-\d.]+)", attrs)
        my = re.search(r"y=([-\d.]+)", attrs)
        if not (mx and my):
            continue
        value = _text(body)
        if value:
            nodes.append((value, float(mx.group(1)), float(my.group(1))))
    return nodes


# --- Market Heatmap ----------------------------------------------------------


# The export renders two card components: a 52-card grid sorted by the daily
# change and a second two-card grid (SPX500, UK100) that is not part of it.
MAIN_GRID_CARDS = 52


def _market_heatmap(path: Path) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    cards = []
    for cell, chunk in re.findall(r'id=card-(\d+)>(.*?)</header>', text, re.S):
        asset = re.search(r"<h4 class=asset><b>(.*?)</b></h4>", chunk)
        price = re.search(r"<h2 class=marketPrice>(.*?)</h2>", chunk)
        change = re.search(r"<h5 class=mChange>(.*?)</h5>", chunk)
        percent = re.search(r"<h5 class=mChangeP>(.*?)</h5>", chunk)
        fill = re.search(r"background-color:(#[0-9a-fA-F]{3,8})", chunk)
        if not (asset and price and change and percent):
            continue
        cards.append({
            "cell": int(cell),
            "grid": 0 if len(cards) < MAIN_GRID_CARDS else 1,
            "asset": _text(asset.group(1)),
            "price": _text(price.group(1)),
            "price_value": _number(_text(price.group(1))),
            "change": _text(change.group(1)),
            "change_value": _number(_text(change.group(1))),
            "change_pct": _text(percent.group(1)),
            "change_pct_value": _number(_text(percent.group(1))),
            "fill": fill.group(1) if fill else None,
        })

    # The axis ticks are SVG text nodes; the card percentages are divs and the
    # accessibility table is <td>, so neither leaks into the axis.
    printed_axis = {
        float(value.rstrip("%"))
        for value, _, _ in _text_nodes(text)
        if re.fullmatch(r"-?\d+(?:\.\d+)?%", value)
    }
    ticks = sorted(tick for tick in printed_axis if -1.5 <= tick <= 2.5)
    if ticks != [-1.5, -1.0, -0.5, 0.0, 0.5, 1.0, 1.5, 2.0, 2.5]:
        raise SystemExit(f"unexpected market-heatmap axis: {ticks}")
    return {
        **_header("Market Heatmap"),
        "slug": "market-heatmap",
        "source": _source(path),
        "captured_at": _captured_at(path),
        "cards_total": len(cards),
        "grids": {
            "main": {"cards": MAIN_GRID_CARDS, "sorted": "Daily Change % descending"},
            "secondary": {"cards": len(cards) - MAIN_GRID_CARDS,
                          "note": "SPX500 and UK100 come from a second card component"},
        },
        "cards": cards,
        "axis": {"min": -1.5, "max": 2.5, "ticks": ticks},
        "sort": {"column": "Daily Change %", "direction": "desc"},
        "filters": ["Asset", "Contains", "Category"],
        "fills": sorted({card["fill"] for card in cards if card["fill"]}),
        "alias_pairs": [
            ["EURO", "EURUSD"], ["JP-YEN", "USDJPY"], ["GB-POUND", "GBPUSD"],
            ["AU-DOLLAR", "AUDUSD"], ["CA-DOLLAR", "USDCAD"],
            ["NZ-DOLLAR", "NZDUSD"], ["CH-FRANC", "USDCHF"], ["US-DOLLAR", "DXY"],
        ],
        "fill_note": (
            "each card carries the viewer's captured fill; the fill is not a "
            "monotone function of the printed daily change (DAX +1.35% is "
            "#4682b4, USOIL +1.26% is #3f48cc, GOLD +0.34% is #AED6F1), so the "
            "printed colour is reproduced per card and the live tint is the "
            "clone's own magnitude ramp"
        ),
        "alias_note": (
            "the export lists a composite and its pair side by side with the same "
            "price (EURO/EURUSD, JP-YEN/USDJPY, GB-POUND/GBPUSD, AU-DOLLAR/AUDUSD, "
            "CA-DOLLAR/USDCAD, NZ-DOLLAR/NZDUSD, CH-FRANC/USDCHF); they are kept as "
            "printed, not deduplicated"
        ),
    }


# --- main --------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--print", action="store_true", help="print, do not write")
    args = parser.parse_args()

    fixtures = [
        _ai_news(next(PAGES.glob("*AI News Feed*.html"))),
        _calendar(next(PAGES.glob("*Economic Calendar*.html"))),
        _updates_log(next(PAGES.glob("*Data Updates Log*.html"))),
        _geo_points(next(PAGES.glob("*Geopolitical Risk*.html"))),
        _market_heatmap(next(PAGES.glob("*Market Heatmap*.html"))),
    ]
    if args.print:
        for fixture in fixtures:
            preview = {key: value for key, value in fixture.items() if key not in {"cards", "days", "asset_rows", "news_rows", "metrics", "quotes", "points"}}
            print(json.dumps(preview, ensure_ascii=False, indent=1))
            for key in ("cards", "days", "asset_rows", "news_rows", "metrics", "quotes", "points"):
                if key in fixture:
                    print(f"  {key}: {len(fixture[key])}")
            print()
        return 0

    OUT.mkdir(parents=True, exist_ok=True)
    for fixture in fixtures:
        target = OUT / f"{fixture['slug']}.json"
        target.write_text(json.dumps(fixture, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"wrote {target.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
