"""Extract the two Technical Scanners pages (captured 22/10/2026).

**Momentum Heatmap** publishes a 24×7 matrix: asset, recent-volatility bucket,
average 1-day move (7 days) and the state of the 20/50/100/200-day SMAs, each
state cell carrying the viewer's conditional fill.

**Volatility Heatmap** is a bar chart of ``7 day avg volatility / 90 day avg
volatility`` sorted ascending, with a 0–160% axis.  Its bars carry no text; the
values sit in the chart's accessibility table (two identical copies, deduped
here) and 25 of the 50 bars keep a visible label.  Labels are placed on every
second bar, which the extractor verifies by comparing each label's x position
with the bar centres; bars without a label keep their value and stay unlabelled.

Usage:
    py scripts/extract_technical_scanners_reference.py            # write fixtures
    py scripts/extract_technical_scanners_reference.py --print    # no write
"""
from __future__ import annotations

import argparse
import html as html_lib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGES = ROOT / "pages" / "Technical Scanners"
OUT = ROOT / "fixtures" / "technical_scanners_reference"

STAMP = re.compile(r"\((\d{2})_(\d{2})_(\d{4}) (\d{2})[：:](\d{2})[：:](\d{2})\)")
ZERO_WIDTH = "\u200b\u200c\u200d\u2060\ufeff"
FILL = re.compile(r"background-color:\s*([^;]+)", re.I)


def _text(fragment: str) -> str:
    text = html_lib.unescape(re.sub(r"<[^>]+>", " ", fragment))
    return re.sub(r"\s+", " ", text.translate({ord(ch): None for ch in ZERO_WIDTH})).strip()


def _number(printed: str | None) -> float | None:
    if printed is None:
        return None
    cleaned = printed.replace(",", "").replace("%", "").strip()
    try:
        return float(cleaned)
    except ValueError:
        return None


def _captured_at(path: Path) -> str:
    match = STAMP.search(path.name)
    if not match:
        raise ValueError(f"no capture stamp in {path.name!r}")
    day, month, year, hour, minute, second = match.groups()
    return f"{year}-{month}-{day}T{hour}:{minute}:{second}"


def _fill(style: str) -> str | None:
    match = FILL.search(style)
    return match.group(1).strip() if match else None


def _header_cells(block: str) -> list[str]:
    headers: list[str] = []
    for match in re.finditer(r"<div class=[\"']?headerCell", block):
        chunk = block[match.start():match.start() + 900]
        title = re.search(r"title=\"([^\"]*)\"", chunk)
        headers.append(_text(title.group(1)) if title else "")
    return headers


def _momentum(path: Path) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    block = re.search(r"<upgraded-table[^>]*>(.*?)</upgraded-table>", text, re.S).group(1)
    headers = _header_cells(block)
    centre = re.search(r"<div class=centerColsContainer[^>]*>(.*)$", block, re.S).group(1)
    segments = re.split(r"<div class=\"row block-0 index-(\d+)\"", centre)

    rows = []
    for offset in range(1, len(segments), 2):
        chunk = segments[offset + 1]
        cells = []
        for cell in re.finditer(r"<div class=cell[^>]*>", chunk):
            style = chunk[cell.start():cell.start() + 600]
            value = re.search(r"<span class=cell-value[^>]*>(.*?)</span>", chunk[cell.start():], re.S)
            if value is None:
                continue
            cells.append({"printed": _text(value.group(1)), "fill": _fill(style)})
        if len(cells) >= 7:
            values = [item["printed"] for item in cells[:7]]
            rows.append({
                "index": int(segments[offset]),
                "asset": values[0],
                "volatility": values[1],
                "avg_move": values[2],
                "avg_move_pct": _number(values[2]),
                "sma": {"20": values[3], "50": values[4], "100": values[5], "200": values[6]},
                "fills": {
                    "volatility": cells[1]["fill"],
                    "20": cells[3]["fill"],
                    "50": cells[4]["fill"],
                    "100": cells[5]["fill"],
                    "200": cells[6]["fill"],
                },
            })

    return {
        "slug": "momentum-heatmap",
        "title": "Momentum Heatmap",
        "section": "Technical Scanners",
        "header": "EdgeFinder Free Week (Oct. 19th-Oct 27th, 2026)",
        "source": path.relative_to(ROOT).as_posix(),
        "captured_at": _captured_at(path),
        "printed_headers": headers,
        "header_note": (
            "the first column prints the volatility header ('Recent volatility') "
            "instead of 'Asset'; the data below it is the instrument"
        ),
        "columns": ["Asset", "Recent volatility", "Avg 1d move (7 days)",
                    "20 day SMA", "50 day SMA", "100 day SMA", "200 day SMA"],
        "state_colors": {"Bullish": "rgb(63,72,204)", "Bearish": "rgb(239,98,97)",
                         "Neutral": "transparent"},
        "rows": rows,
    }


def _volatility_values(text: str) -> tuple[list[float], list[str]]:
    """The chart's accessibility table, deduplicated by its row signature."""
    tables = []
    seen: set[tuple] = set()
    for match in re.finditer(r"<table\b", text):
        end = text.find("</table>", match.start())
        block = text[match.start():end + 8]
        headers = [_text(header) for header in re.findall(r"<th>(.*?)(?=<th|</tr>|<tbody)", block, re.S)]
        rows = []
        for row in re.findall(r"<tr[^>]*>(.*?)(?=<tr|</tbody>|</table>)", block, re.S):
            cells = [_text(cell) for cell in re.findall(r"<td>(.*?)(?=<td|</tr>|$)", row, re.S)]
            if cells:
                rows.append(cells)
        signature = tuple(tuple(row) for row in rows)
        if rows and signature not in seen:
            seen.add(signature)
            tables.append({"headers": headers, "rows": rows})
    if not tables:
        raise SystemExit("no accessibility table in the volatility export")
    table = tables[0]
    values = [_number(row[0]) for row in table["rows"]]
    return [value for value in values if value is not None], table["headers"]


def _volatility_bars(text: str) -> list[dict]:
    """The chart rectangles, in x order: the bars are the 22/23px-wide rects."""
    bars = []
    for match in re.finditer(r"<rect([^>]*)>", text):
        attrs = match.group(1)
        width = re.search(r"width=([\d.]+)", attrs)
        x = re.search(r"x=([\d.]+)", attrs)
        y = re.search(r"y=([\d.]+)", attrs)
        height = re.search(r"height=([\d.]+)", attrs)
        fill = re.search(r"fill=(#[0-9a-fA-F]{6})", attrs)
        if not (width and x and y and height and fill):
            continue
        if not (21.5 <= float(width.group(1)) <= 23.5):
            continue
        if float(height.group(1)) <= 1:
            continue
        bars.append({
            "x": float(x.group(1)),
            "y": float(y.group(1)),
            "width": float(width.group(1)),
            "height": float(height.group(1)),
            "fill": fill.group(1),
        })
    return sorted(bars, key=lambda bar: bar["x"])


def _volatility_labels(text: str) -> list[dict]:
    """Visible symbol labels at the bottom of the plot, with their x anchors."""
    labels = []
    for match in re.finditer(r"<text([^>]*)>(.*?)</text>", text, re.S):
        attrs = match.group(1)
        x = re.search(r"x=([-\d.]+)", attrs)
        y = re.search(r"y=([-\d.]+)", attrs)
        if not (x and y):
            continue
        body = _text(match.group(2))
        if not body or body.endswith("%") or body in {
            "Normal volatility", "Higher than usual volatility",
            "7 day avg volatility / 90 day avg volatility",
        }:
            continue
        if float(y.group(1)) < 600:
            continue
        labels.append({"label": body, "x": float(x.group(1)), "y": float(y.group(1))})
    return sorted(labels, key=lambda label: label["x"])


def _volatility(path: Path) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    values, headers = _volatility_values(text)
    bars = _volatility_bars(text)
    labels = _volatility_labels(text)

    if len(bars) != len(values):
        raise SystemExit(f"{path.name}: {len(bars)} bars against {len(values)} printed values")

    # Labels sit on every second bar, right-aligned a constant 3.5px past its
    # centre.  Map them by proximity and fail loudly if the chart changes.
    for bar in bars:
        bar["center"] = bar["x"] + bar["width"] / 2
    mapped = []
    for label in labels:
        nearest = min(bars, key=lambda bar: abs(bar["center"] - (label["x"] - 3.5)))
        offset = abs(nearest["center"] - (label["x"] - 3.5))
        if offset > 5:
            raise SystemExit(f"{path.name}: label {label['label']!r} is {offset:.1f}px from any bar")
        mapped.append({**label, "bar_index": bars.index(nearest), "offset_px": round(offset, 2)})

    ticks = [int(re.sub(r"\D", "", item)) for item in re.findall(r">(\d+%)<", text)]
    axis_ticks = sorted({tick for tick in ticks if tick <= 200})
    if not axis_ticks:
        axis_ticks = list(range(0, 161, 20))

    bar_rows = []
    labelled = {item["bar_index"]: item["label"] for item in mapped}
    for index, (bar, value) in enumerate(zip(bars, values)):
        bar_rows.append({
            "index": index,
            "value": value,
            "label": labelled.get(index),
            "fill": bar["fill"],
        })

    return {
        "slug": "volatility-heatmap",
        "title": "Volatility Heatmap",
        "section": "Technical Scanners",
        "header": "EdgeFinder Free Week (Oct. 19th-Oct 27th, 2026)",
        "source": path.relative_to(ROOT).as_posix(),
        "captured_at": _captured_at(path),
        "series_label": "7 day avg volatility / 90 day avg volatility",
        "axis": {"min": 0, "max": max(axis_ticks), "ticks": axis_ticks},
        "thresholds": {"low": 75, "normal": 100, "high": 125, "normal_band": [75, 125]},
        "printed_table_headers": headers,
        "bars_total": len(bar_rows),
        "labelled": len(mapped),
        "unlabelled": len(bar_rows) - len(mapped),
        "label_note": (
            "the chart thins its labels: 25 of 50 bars keep a visible symbol; the "
            "labels were mapped to bars by their x position (every second bar)"
        ),
        "bars": bar_rows,
        "label_mapping": mapped,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--print", action="store_true", help="print, do not write")
    args = parser.parse_args()

    momentum = _momentum(next(PAGES.glob("*Momentum Heatmap*.html")))
    volatility = _volatility(next(PAGES.glob("*Volatility Heatmap*.html")))
    for fixture in (momentum, volatility):
        if args.print:
            print(json.dumps(fixture, ensure_ascii=False, indent=1)[:5000])
            print()
            continue
        OUT.mkdir(parents=True, exist_ok=True)
        path = OUT / f"{fixture['slug']}.json"
        path.write_text(json.dumps(fixture, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"wrote {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
