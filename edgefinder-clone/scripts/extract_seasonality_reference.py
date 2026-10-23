"""Extract the two Seasonality Scanners pages (captured 21/10/2026).

The reference pages are Looker Studio reports.  Unlike the Economic Data
exports, these snapshots *do* publish their numbers:

* the monthly page prints a 12-row table (``# / Month / This year / 10 Year Avg /
  Last five years``) and two chart legends;
* every chart also carries an accessibility ``<table>`` with the plotted values
  (two copies — visible and screen-reader — so they are deduplicated here);
* titles, filters and the "Data Last Updated" stamp are plain DOM text.

This script decodes those pieces and writes one fixture per page.  Values stay
as printed (``1.37%``, ``null``, ``6,858.47``); conversion belongs to the service
so a page can never quietly reformat a capture.

Usage:
    py scripts/extract_seasonality_reference.py            # writes fixtures
    py scripts/extract_seasonality_reference.py --print    # no write
"""
from __future__ import annotations

import argparse
import html as html_lib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGES = ROOT / "pages" / "Seasonility Scanners"
OUT = ROOT / "fixtures" / "seasonality_reference"

PAGES_CONFIG = (
    # slug, title, filename glob, kind
    ("monthly-seasonality", "Monthly Seasonality", "*Monthly Seasonality*", "monthly"),
    ("annual-seasonality", "Annual Seasonality", "*Annual Seasonality*", "annual"),
)

STAMP = re.compile(r"\((\d{2})_(\d{2})_(\d{4}) (\d{2})[：:](\d{2})[：:](\d{2})\)")
ZERO_WIDTH = "\u200b\u200c\u200d\u2060\ufeff"


def _text(fragment: str) -> str:
    text = html_lib.unescape(re.sub(r"<[^>]+>", " ", fragment))
    return re.sub(r"\s+", " ", text.translate({ord(ch): None for ch in ZERO_WIDTH})).strip()


def _number(printed: str | None) -> float | None:
    """The printed number in its printed unit (``1.37%`` -> 1.37, ``null`` -> None)."""
    if printed is None:
        return None
    cleaned = printed.replace(",", "").replace("%", "").strip()
    if cleaned.lower() in {"", "null", "n/a", "-", "no data"}:
        return None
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


def _textbox(text: str) -> str:
    blocks = re.findall(r"<ng2-textbox-viewer[^>]*>(.*?)</ng2-textbox-viewer>", text, re.S)
    for block in blocks:
        cleaned = _text(block)
        if cleaned:
            return cleaned
    return ""


def _dimension_filter(text: str) -> dict[str, str] | None:
    """The ``Symbol : SPX500 (1)`` / ``Asset : SPX500 (1)`` chip."""
    match = re.search(
        r"<main-section[^>]*>\s*([A-Za-z ]+?)<span[^>]*class=selection-text[^>]*>\s*:\s*([^<]+)</span>",
        text,
    )
    if not match:
        return None
    count = re.search(r"<count-section>\s*\((\d+)\)\s*</count-section>", text)
    return {"label": match.group(1).strip(), "value": match.group(2).strip(),
            "count": int(count.group(1)) if count else None}


def _data_updated(text: str) -> str | None:
    match = re.search(r"Data Last Updated:\s*([^<]+)", text)
    return match.group(1).strip() if match else None


def _upgraded_tables(text: str) -> list[dict]:
    """Div-based Looker tables (``upgraded-table``): headers + cell-value rows."""
    tables = []
    for match in re.finditer(r"<upgraded-table[^>]*>(.*?)</upgraded-table>", text, re.S):
        block = match.group(1)
        headers = []
        for cell in re.split(r'<div class=["\']?headerCell\b', block)[1:]:
            name = (re.search(r'title="([^"]*)"', cell)
                    or re.search(r"title=([^\s>]+)", cell)
                    or re.search(r'class=["\']?colName["\']?[^>]*>([^<]*)<', cell))
            headers.append(_text(name.group(1)) if name else "")
        rows = []
        chunks = re.split(r'<div class="row block-0 index-(\d+)"', block)
        for offset in range(1, len(chunks), 2):
            values = [_text(value) for value in re.findall(r"<span class=cell-value[^>]*>(.*?)</span>", chunks[offset + 1], re.S)]
            if values:
                rows.append({"index": int(chunks[offset]), "values": values})
        if headers or rows:
            page = re.search(r"<div class=pageLabel[^>]*>([^<]*)</div>", block)
            tables.append({"headers": headers, "rows": rows,
                           "pagination": _text(page.group(1)) if page else None})
    return tables


def _chart_tables(text: str) -> list[dict]:
    """Accessibility tables behind each chart, deduplicated by their rows."""
    charts = []
    seen: set[tuple] = set()
    for match in re.finditer(r"<table\b", text):
        end = text.find("</table>", match.start())
        block = text[match.start():end + 8]
        headers = [_text(header) for header in re.findall(
            r"<th[^>]*>(.*?)(?=<th|<thead|<tbody|</tr>|</thead>)", block, re.S)]
        headers = [header for header in headers if header]
        if len(headers) < 2:
            continue
        rows = []
        for row in re.findall(r"<tr[^>]*>(.*?)(?=<tr|</tbody>|</table>)", block, re.S):
            cells = [_text(cell) for cell in re.findall(r"<td[^>]*>(.*?)(?=<td|</tr>|$)", row, re.S)]
            if any(cells):
                rows.append(cells)
        signature = tuple(tuple(row) for row in rows)
        if len(rows) < 2 or signature in seen:
            continue
        seen.add(signature)
        charts.append({"headers": headers, "rows": rows})
    return charts


def _weekly(rows: list[list[str]]) -> list[dict]:
    weeks = []
    for index, cells in enumerate(rows, start=1):
        value = cells[0] if cells else ""
        ytd = cells[1] if len(cells) > 1 else ""
        weeks.append({
            "week": index,
            "value": value,
            "value_pct": _number(value),
            "ytd_close": ytd or None,
            "ytd_number": _number(ytd),
        })
    return weeks


def _monthly_table(table: dict) -> dict:
    """The 12-row monthly table, keyed by the printed column order."""
    rows = []
    for row in table["rows"]:
        values = row["values"]
        if len(values) < 5:
            continue
        rows.append({
            "index": int(_number(values[0]) or 0),
            "month": values[1],
            "this_year": values[2],
            "this_year_pct": _number(values[2]),
            "ten_year_avg": values[3],
            "ten_year_avg_pct": _number(values[3]),
            "five_year_avg": values[4],
            "five_year_avg_pct": _number(values[4]),
        })
    return {
        "printed_headers": table["headers"],
        "columns": ["#", "Month", "This year", "10 Year Avg", "Last five years"],
        "rows": rows,
        "pagination": table["pagination"],
    }


def _freshness(tables: list[dict]) -> dict | None:
    for table in tables:
        if table["headers"] and table["headers"][0] == "Metric":
            return {
                "columns": table["headers"],
                "rows": [row["values"] for row in table["rows"]],
            }
    return None


def parse(path: Path, slug: str, title: str, kind: str) -> dict:
    text = path.read_text(encoding="utf-8")
    upgraded = _upgraded_tables(text)
    charts = _chart_tables(text)

    fixture: dict = {
        "slug": slug,
        "title": title,
        "section": "Seasonality Scanners",
        "kind": kind,
        "header": _textbox(text),
        "captured_at": _captured_at(path),
        "source": path.relative_to(ROOT).as_posix(),
        "asset": _dimension_filter(text),
        "data_updated": _data_updated(text),
    }

    if kind == "monthly":
        monthly = next(table for table in upgraded if "Month" in table["headers"])
        fixture["monthly"] = _monthly_table(monthly)
        fixture["freshness"] = _freshness(upgraded)
        fixture["weekly"] = {
            "label": charts[0]["headers"][0],
            "ytd_label": charts[0]["headers"][1],
            "rows": _weekly(charts[0]["rows"]),
            # The monthly export labels this series "Weekly Performance" but the
            # values are the cumulative curve printed as "10 Year Avg
            # Performance" on the annual page (0.71%, 0.83%, …).
            "printed_label": charts[0]["headers"][0],
        }
    else:
        change, cumulative = charts[0], charts[1]
        fixture["weekly_change"] = {
            "label": change["headers"][0],
            "ytd_label": change["headers"][1],
            "rows": _weekly(change["rows"]),
        }
        fixture["weekly_cumulative"] = {
            "label": cumulative["headers"][0],
            "ytd_label": cumulative["headers"][1],
            "rows": _weekly(cumulative["rows"]),
        }
    return fixture


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--print", action="store_true", help="print, do not write")
    args = parser.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    for slug, title, pattern, kind in PAGES_CONFIG:
        matches = sorted(PAGES.glob(pattern))
        if len(matches) != 1:
            raise SystemExit(f"{pattern!r}: expected one snapshot, found {len(matches)}")
        fixture = parse(matches[0], slug, title, kind)
        if args.print:
            print(json.dumps(fixture, ensure_ascii=False, indent=1)[:4000])
        else:
            (OUT / f"{slug}.json").write_text(
                json.dumps(fixture, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            print(f"wrote {OUT / f'{slug}.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
