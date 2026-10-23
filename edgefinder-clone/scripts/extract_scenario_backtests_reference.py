"""Extract the Scenario Backtests page (captured 22/10/2026).

The reference page is a Looker report whose matrix *does* publish its numbers:
every visible row carries the scenario label, the number of occurrences and the
five average-forward-return cells, each with the conditional-format colour the
viewer painted.  The export only renders the rows that were on screen when the
page was saved (the table is virtualised), so this script records exactly what
was printed — ``printed_rows`` — and never rebuilds the rows below the fold.

Values stay as printed (``0%``, ``-0.04%``, ``2,450``); parsing and comparison
belong to the service so a page can never quietly reformat a capture.

Usage:
    py scripts/extract_scenario_backtests_reference.py            # write fixture
    py scripts/extract_scenario_backtests_reference.py --print    # no write
"""
from __future__ import annotations

import argparse
import html as html_lib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "pages" / "Scenario Backtests.html"
OUT = ROOT / "fixtures" / "scenario_backtests_reference" / "sp500.json"

ZERO_WIDTH = "\u200b\u200c\u200d\u2060\ufeff"
PERCENT = re.compile(r"^(-?\d+(?:\.\d+)?)%$")
COUNT = re.compile(r"^-?\d{1,3}(?:,\d{3})*$|^-?\d+$")
FILL = re.compile(r"background-color:\s*(rgba?\([^)]*\))", re.I)
TEXT = re.compile(r"(?<![-\w])color:\s*(rgb[a]?\([^)]*\)|#[0-9a-f]{3,6})", re.I)


def _text(fragment: str) -> str:
    text = html_lib.unescape(re.sub(r"<[^>]+>", " ", fragment))
    return re.sub(r"\s+", " ", text.translate({ord(ch): None for ch in ZERO_WIDTH})).strip()


def _number(printed: str | None) -> float | None:
    """The printed number in its printed unit (``1.37%`` -> 1.37, ``2,450`` -> 2450)."""
    if printed is None:
        return None
    cleaned = printed.replace(",", "").replace("%", "").strip()
    if cleaned.lower() in {"", "null", "n/a", "-", "no data"}:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _color(style: str) -> dict[str, object] | None:
    """The conditional-format fill the viewer painted on a cell, verbatim.

    Saturated cells are painted with a solid ``rgb()`` and a lighter label; the
    rest carry the alpha of the viewer's ramp, so both forms are recorded.
    """
    match = FILL.search(style)
    if not match:
        return None
    paint = match.group(1).replace(" ", "")
    inner = paint[paint.index("(") + 1:-1]
    parts = [part for part in inner.split(",") if part]
    if len(parts) not in (3, 4):
        return None
    try:
        red, green, blue = (int(part) for part in parts[:3])
        alpha = float(parts[3]) if len(parts) == 4 else 1.0
    except ValueError:
        return None
    label = TEXT.search(style)
    return {"paint": paint, "rgb": f"{red},{green},{blue}", "alpha": alpha,
            "solid": len(parts) == 3,
            "label_color": label.group(1).replace(" ", "") if label else None}


def _header_cells(block: str) -> list[str]:
    headers: list[str] = []
    for match in re.finditer(r"<div class=[\"']?headerCell", block):
        chunk = block[match.start():match.start() + 800]
        title = re.search(r"title=\"([^\"]*)\"", chunk)
        if title:
            headers.append(_text(title.group(1)))
            continue
        label = re.search(r"class=[\"']?colName[\"'][^>]*>(.*?)</div>", chunk, re.S)
        headers.append(_text(label.group(1)) if label else "")
    return headers


def _table_rows(block: str) -> list[dict[str, object]]:
    """Rows of the rendered (centre) column container, in the printed order."""
    centre = re.search(r"<div class=centerColsContainer[^>]*>(.*)$", block, re.S)
    body = centre.group(1) if centre else block
    rows: list[dict[str, object]] = []
    segments = re.split(r"<div class=\"row block-0 index-(\d+)\"", body)
    for offset in range(1, len(segments), 2):
        chunk = segments[offset + 1]
        cells = []
        for match in re.finditer(r"<div class=\"?cell[^\">]*\"?[^>]*>", chunk):
            style = chunk[match.start():match.start() + 500]
            value = re.search(r"<span class=cell-value[^>]*>(.*?)</span>", chunk[match.start():], re.S)
            if not value:
                continue
            cells.append({"printed": _text(value.group(1)), "style": style})
        if cells:
            rows.append({"index": int(segments[offset]), "cells": cells})
    return rows


def parse(path: Path) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    title = _text(re.search(r"<title>(.*?)</title>", text, re.S).group(1)) if "<title>" in text else ""
    breadcrumb, _, page_title = title.partition("›")
    page_title = page_title.strip() or "Scenario Backtests"

    symbol = re.search(r"Symbol[^<]*<span[^>]*selection-text[^>]*>\s*:?\s*([^<]+)</span>", text)
    count = re.search(r"Symbol.{0,600}?<count-section>\s*\((\d+)\)", text, re.S)
    chips = {
        "label": "Symbol",
        "value": _text(symbol.group(1)) if symbol else "",
        "count": int(count.group(1)) if count else None,
    }

    tables = list(re.finditer(r"<upgraded-table[^>]*>(.*?)</upgraded-table>", text, re.S))
    matrix = None
    for match in tables:
        block = match.group(1)
        headers = _header_cells(block)
        if any("Occurrences" in header for header in headers):
            matrix = (_table_rows(block), headers, block)
            break
    if matrix is None:
        raise SystemExit(f"{path}: no matrix with an occurrences column")
    rows, headers, _block = matrix
    headers = [header for header in headers if header]
    if not headers:
        headers = ["# Occurrences studied", "1 Day Avg Return", "1 Week Avg Return",
                   "1 Month Avg Return", "6 Month Avg Return", "12 Month Avg Return"]
    # The row-label column prints no header of its own; name it for the payload.
    headers = ["Scenario", *headers]

    parsed_rows = []
    for row in rows:
        cells = row["cells"]
        label = _text(str(cells[0]["printed"]))
        occurrences_printed = _text(str(cells[1]["printed"])) if len(cells) > 1 else ""
        horizon_cells = cells[2:7]
        parsed_rows.append({
            "index": row["index"],
            "scenario": label,
            "occurrences": int(_number(occurrences_printed)) if _number(occurrences_printed) is not None else None,
            "occurrences_printed": occurrences_printed,
            "horizons": {
                key: (_number(_text(str(cell["printed"]))) if index < len(horizon_cells) else None)
                for index, (key, cell) in enumerate(zip(("1d", "1w", "1m", "6m", "12m"), horizon_cells))
            },
            "horizons_printed": {
                key: (_text(str(cell["printed"])) if index < len(horizon_cells) else None)
                for index, (key, cell) in enumerate(zip(("1d", "1w", "1m", "6m", "12m"), horizon_cells))
            },
            "fills": {
                key: (_color(str(cell["style"])) if index < len(horizon_cells) else None)
                for index, (key, cell) in enumerate(zip(("1d", "1w", "1m", "6m", "12m"), horizon_cells))
            },
            "occurrences_fill": _color(str(cells[1]["style"])) if len(cells) > 1 else None,
        })

    return {
        "slug": "sp500",
        "title": page_title,
        "section": "Scenario Backtests",
        "header": breadcrumb.strip(),
        "source": path.relative_to(ROOT).as_posix(),
        "captured_at": None,
        "captured_at_note": "the export carries no capture stamp in its filename or DOM",
        # The matrix is measured on the deep store's last session at extraction;
        # without a printed stamp this is the only window on which the printed
        # occurrence counts reproduce. Stored so the page does not drift.
        "as_of": "2026-10-19",
        "as_of_note": (
            "inferred: the last deep-store session at extraction, the window on which the "
            "printed occurrence counts reproduce. The export carries no stamp, so waiting "
            "for a later session would move the matrix instead of measuring it."
        ),
        "symbol": chips,
        "printed_headers": headers,
        "printed_rows": len(parsed_rows),
        "virtualised_note": (
            "Looker renders only the rows that fit the saved viewport, so the export "
            "prints the top of the matrix and not the rows below the fold"
        ),
        "rows": parsed_rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--print", action="store_true", help="print, do not write")
    args = parser.parse_args()

    fixture = parse(SNAPSHOT)
    if args.print:
        print(json.dumps(fixture, ensure_ascii=False, indent=1)[:6000])
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(fixture, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)} ({fixture['printed_rows']} printed rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
