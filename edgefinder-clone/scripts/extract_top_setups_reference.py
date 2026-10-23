"""Freeze the five Top Setups pages captured on 22/10/2026.

The Looker export renders each table as ``div.cell`` rows: the first cell of a
row is the asset link, the rest carry ``span.cell-value``.  The pages do not
publish the same shape, so each is parsed on its own terms:

* **Top Setups** — 21 columns (Symbol, Bias, Score, 18 marks) plus the
  ``Asset | 1 Day Change`` companion table;
* **Top Setups (Compact)** — 9 columns: the six group sums and the score;
* **Top Setups (Macro Only)** — 17 columns: Symbol, Macro Bias, Macro Score and
  the fourteen macro marks;
* **Top Setups Indicator** — an OHLC chart: only its controls and the chart's
  own "Updated" stamp are text, the series is drawn on a canvas and is **not**
  published (recorded as such, never invented);
* **Trade Ideas** — the plan panel (asset, biases, entry zone, stop, target)
  is printed as text; the chart itself is not.

The matrix keeps the same schema as ``fixtures/contracts/v1/top_setups_reference
.json`` so ``scripts/tools/top_setups_diff.py`` can diff the clone against it.

Usage::

    PYTHONIOENCODING=utf-8 py scripts/extract_top_setups_reference.py
"""
from __future__ import annotations

import html
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CAPTURES = ROOT / "pages" / "Top Setups"
CONTRACTS = ROOT / "fixtures" / "contracts" / "v1"
SIBLINGS = ROOT / "fixtures" / "top_setups_reference"

CAPTURE = "2026-10-22T06:18:52"
MATRIX_OUT = CONTRACTS / "top_setups_reference_2026-10-22T0618.json"

COLUMNS = [
    "trend", "seasonality", "cot", "crowd",
    "gdp", "mpmi", "spmi", "retail", "cnsmr",
    "cpi", "ppi", "pce", "rates",
    "nfp", "urate", "claims", "adp", "jolts",
]
COLUMN_LABELS = [
    "Trend", "Seasonality", "COT", "Crowd Sentiment",
    "GDP", "mPMI", "sPMI", "Retail Sales", "Cnsmr Conf",
    "CPI YoY", "PPI YoY", "PCE YoY", "Interest Rates",
    "NFP", "Unemploy. Rate", "Unemploy. Claims", "ADP", "JOLTS",
]
BIAS_BANDS = {
    "Very Bullish": "score >= 7",
    "Bullish": "4 <= score <= 6",
    "Neutral": "-3 <= score <= 3",
    "Bearish": "-6 <= score <= -4",
    "Very Bearish": "score <= -7",
}
MACRO_KEYS = COLUMNS[4:]


def _file(pattern: str) -> Path:
    matches = sorted(CAPTURES.glob(pattern))
    if len(matches) != 1:
        raise SystemExit(f"expected exactly one capture matching {pattern!r}, found {len(matches)}")
    return matches[0]


def _text(raw: str) -> str:
    body = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
    body = re.sub(r"<[^>]+>", " ", body)
    return re.sub(r"\s+", " ", html.unescape(body)).strip()


def _capture_stamp(text: str, pattern: str) -> str:
    match = re.search(pattern, text)
    if match is None:
        raise SystemExit(f"capture stamp not found: {pattern!r}")
    raw = match.group(1)
    for fmt in ("%m/%d/%Y %I:%M:%S %p", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(raw, fmt).isoformat()
        except ValueError:
            continue
    raise SystemExit(f"unparsable capture stamp: {raw!r}")


def _rows(raw: str) -> list[list[tuple[str, str]]]:
    """Every ``div.row`` as ``[(title, printed value)]``, empty rows dropped."""
    blocks = re.findall(r'<div class="row[^"]*"[^>]*>(.*?)(?=<div class="row|$)', raw, re.S)
    rows = []
    for block in blocks:
        cells = []
        for match in re.finditer(r"<div class=cell\b([^>]*)>(.*?)(?=<div class=cell\b|$)", block, re.S):
            attrs, body = match.group(1), match.group(2)
            title = re.search(r'title=(?:"([^"]*)"|([^\s>]+))', attrs)
            value = re.search(r"<span class=cell-value[^>]*>(.*?)</span>", body, re.S)
            link = re.search(r">([^<>]+)</a>", body)
            cells.append((
                (title.group(1) if title.group(1) is not None else title.group(2)) if title else "",
                re.sub(r"<[^>]+>", "", value.group(1)).strip() if value else (link.group(1).strip() if link else ""),
            ))
        if cells:
            rows.append(cells)
    return rows


def _table(raw: str, width: int) -> list[list[tuple[str, str]]]:
    """The contiguous block of ``width``-cell rows (54 rows on every page)."""
    matched = [row for row in _rows(raw) if len(row) == width]
    if len(matched) % 54 != 0:
        raise SystemExit(f"expected multiples of 54 rows of width {width}, found {len(matched)}")
    # A page can carry more than one same-width table; the last block is the
    # displayed one on all five captures (the first is a hidden pre-render).
    start = len(matched) - 54
    return matched[start:]


def _mark(value: str) -> int:
    return int(value.replace("+", ""))


def matrix(path: Path) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    rows = _table(raw, 21)
    day_changes = {row[0][1]: _mark(row[1][1]) for row in _table(raw, 2)}
    parsed: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for row in rows:
        name = row[0][1]
        marks = {key: _mark(value) for key, (_, value) in zip(COLUMNS, row[3:])}
        score = _mark(row[2][1])
        if score != sum(marks.values()):
            raise SystemExit(f"{name}: Score {score} != sum of the 18 marks {sum(marks.values())}")
        parsed[name] = {
            "bias": row[1][1],
            "score": score,
            **marks,
            "day_change": day_changes.get(name),
        }
        order.append(name)
    if len(parsed) != 54:
        raise SystemExit(f"expected 54 matrix rows, found {len(parsed)}")
    return {
        "contract": "edgefinder-top-setups-reference/v1",
        "source": f"pages/Top Setups/{path.name}",
        "captured_at": _capture_stamp(_text(raw), r"Data Last Updated: (\d+/\d+/\d+ \d+:\d+:\d+ [AP]M)"),
        "note": (
            "Golden snapshot of the 22/10/2026 Top Setups matrix. Score == sum of the 18 "
            "factor marks on all 54 rows; Bias follows the reference's five bands; marks "
            "always print (+0 included). day_change is the companion 'Asset | 1 Day Change' "
            "table. Columns in display order."
        ),
        "columns": COLUMNS,
        "column_labels": COLUMN_LABELS,
        "bias_bands": BIAS_BANDS,
        "display_order": order,
        "rows": parsed,
    }


def compact(path: Path) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    rows = _table(raw, 9)
    parsed = {}
    failures = []
    for row in rows:
        name = row[0][1]
        values = [_mark(value) for _, value in row[2:]]
        score = values[0]
        if sum(values[1:]) != score:
            failures.append({"asset": name, "score": score, "groups_sum": sum(values[1:]),
                             "groups": values[1:]})
        parsed[name] = {
            "bias": row[1][1],
            "score": score,
            "technical": values[1],
            "cot": values[2],
            "crowd": values[3],
            "growth": values[4],
            "inflation": values[5],
            "jobs": values[6],
        }
    if len(parsed) != 54:
        raise SystemExit(f"expected 54 compact rows, found {len(parsed)}")
    return {
        "contract": "edgefinder-top-setups-compact/v1",
        "source": f"pages/Top Setups/{path.name}",
        "captured_at": _capture_stamp(_text(raw), r"Data Last Updated: (\d+/\d+/\d+ \d+:\d+:\d+ [AP]M)"),
        "columns": [
            "symbol", "bias", "score", "technical", "cot", "crowd",
            "growth", "inflation", "jobs",
        ],
        "identity": {
            "rows": len(parsed),
            "score_equals_groups": len(parsed) - len(failures),
            "failures": failures,
        },
        "note": (
            "Compact page: Score = Technicals + COT + Crowd + Growth + Inflation + Jobs. "
            "The identity holds on 53 of 54 printed rows; JP-YEN prints Score −4 with groups "
            "summing −3 (its Inflation cell is 0 where the wide table's four inflation marks "
            "sum to −1), so the reference's own pages disagree on that row and the capture is "
            "kept verbatim."
        ),
        "rows": parsed,
    }


def macro_only(path: Path) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    rows = _table(raw, 17)
    parsed = {}
    failures = []
    for row in rows:
        name = row[0][1]
        marks = {key: _mark(value) for key, (_, value) in zip(MACRO_KEYS, row[3:])}
        score = _mark(row[2][1])
        if score != sum(marks.values()):
            failures.append({"asset": name, "score": score, "marks_sum": sum(marks.values())})
        parsed[name] = {"bias": row[1][1], "score": score, **marks}
    if len(parsed) != 54:
        raise SystemExit(f"expected 54 macro rows, found {len(parsed)}")
    return {
        "contract": "edgefinder-top-setups-macro-only/v1",
        "source": f"pages/Top Setups/{path.name}",
        "captured_at": _capture_stamp(_text(raw), r"Data Last Updated: (\d+/\d+/\d+ \d+:\d+:\d+ [AP]M)"),
        "columns": ["symbol", "bias", "score", *MACRO_KEYS],
        "identity": {
            "rows": len(parsed),
            "score_equals_marks": len(parsed) - len(failures),
            "failures": failures,
        },
        "note": (
            "Macro Only page: Macro Score = sum of the fourteen macro marks; Macro Bias is "
            "the reference's five bands applied to that sum alone."
        ),
        "rows": parsed,
    }


def indicator(path: Path) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    text = _text(raw)
    ranges = re.search(r"Date Range (1M 3M 6M 1Y All)", text)
    windows = re.search(r"Moving Averages (3 14 20 50 100 200)", text)
    if ranges is None or windows is None:
        raise SystemExit("indicator controls not found")
    chart = _file("OHLC Chart - EURUSD*.html").read_text(encoding="utf-8", errors="replace")
    chart_text = _text(chart)
    return {
        "contract": "edgefinder-top-setups-indicator/v1",
        "source": f"pages/Top Setups/{path.name}",
        "chart_source": f"pages/Top Setups/{_file('OHLC Chart - EURUSD*.html').name}",
        "captured_at": _capture_stamp(text, r"Updated: (\d+-\d+-\d+ \d+:\d+:\d+)"),
        "ranges": ranges.group(1).split(),
        "moving_averages": [int(value) for value in windows.group(1).split()],
        "score_flip_lines": "Score Flip Lines" in text,
        "score_axis": [-10, 0, 10],
        "published_values": False,
        "note": (
            "The Indicator page draws OHLC, moving averages and the EdgeFinder score on a "
            "canvas: the export publishes the controls and the chart's Updated stamp, not "
            "the series. No value is transcribed from the drawing; the clone serves the same "
            "controls from stored bars and persisted score snapshots."
        ),
    }


def trade_ideas(path: Path) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    text = _text(raw)
    panel = re.search(
        r"Assets : ([A-Z0-9]+) \(\d+\) .*?(?P<top_algo>No data) (?P<algo>Neutral|Bullish|Bearish) "
        r"Top Setups Algo Bias Trade Ideas Technical Bias (?P<technical>Neutral|Bullish|Bearish) "
        r"Entry Zone (?P<low>[\d.]+) to (?P<high>[\d.]+) Stop idea (?P<stop>[\d.]+) "
        r"Target idea (?P<target>[\d.]+)",
        text,
    )
    if panel is None:
        raise SystemExit("Trade Ideas plan panel not found")
    return {
        "contract": "edgefinder-top-setups-trade-ideas/v1",
        "source": f"pages/Top Setups/{path.name}",
        "captured_at": _capture_stamp(text, r"Data Last Updated: (\d+/\d+/\d+ \d+:\d+:\d+ [AP]M)"),
        "asset": panel.group(1),
        "top_setups_algo_bias": panel.group("top_algo"),
        "algo_bias": panel.group("algo"),
        "technical_bias": panel.group("technical"),
        "entry_zone": {"min": float(panel.group("low")), "max": float(panel.group("high"))},
        "stop_idea": float(panel.group("stop")),
        "target_idea": float(panel.group("target")),
        "legend": ["Trend +", "Trend -", "Close", "Trend Close", "Target", "Stop Loss", "Entry-Max", "Entry-Min"],
        "published_values": ["plan panel only; the OHLC chart is drawn, not tabulated"],
        "note": (
            "The plan panel is printed as text for the selected asset; it is the reference "
            "model's own levels. The clone's ATR(14)+SMA(3/14) arithmetic is a reconstruction, "
            "compared row by row and never tuned to match."
        ),
    }


def main() -> int:
    matrix_payload = matrix(_file("*Top Setups (22_10*.html"))
    compact_payload = compact(_file("*Top Setups (Compact)*.html"))
    macro_payload = macro_only(_file("*Top Setups (Macro Only)*.html"))
    indicator_payload = indicator(_file("*Top Setups Indicator*.html"))
    ideas_payload = trade_ideas(_file("*Trade Ideas*.html"))

    # Cross-page identities: the three tables describe the same 54 rows and
    # the same marks. Mismatches are recorded, not repaired — the capture is
    # the reference, including a page that disagrees with its sibling.
    wide = matrix_payload["rows"]
    if set(compact_payload["rows"]) != set(wide) or set(macro_payload["rows"]) != set(wide):
        raise SystemExit("the three tables do not share the same 54 assets")
    compact_mismatches = []
    for name, row in compact_payload["rows"].items():
        source = wide[name]
        expected = {
            "technical": source["trend"] + source["seasonality"],
            "cot": source["cot"],
            "crowd": source["crowd"],
            "growth": sum(source[key] for key in ("gdp", "mpmi", "spmi", "retail", "cnsmr")),
            "inflation": sum(source[key] for key in ("cpi", "ppi", "pce", "rates")),
            "jobs": sum(source[key] for key in ("nfp", "urate", "claims", "adp", "jolts")),
        }
        for field, value in expected.items():
            if row[field] != value:
                compact_mismatches.append({"asset": name, "field": field,
                                           "compact": row[field], "wide_sum": value})
    macro_mismatches = []
    for name, row in macro_payload["rows"].items():
        source = wide[name]
        for key in MACRO_KEYS:
            if row[key] != source[key]:
                macro_mismatches.append({"asset": name, "field": key,
                                         "macro_only": row[key], "wide": source[key]})
        eco = sum(source[key] for key in MACRO_KEYS)
        if row["score"] != eco:
            macro_mismatches.append({"asset": name, "field": "score",
                                     "macro_only": row["score"], "wide_eco": eco})
    compact_payload["cross_page"] = {
        "rows_checked": len(compact_payload["rows"]),
        "mismatches": compact_mismatches,
    }
    macro_payload["cross_page"] = {
        "rows_checked": len(macro_payload["rows"]),
        "mismatches": macro_mismatches,
    }

    CONTRACTS.mkdir(parents=True, exist_ok=True)
    SIBLINGS.mkdir(parents=True, exist_ok=True)
    MATRIX_OUT.write_text(json.dumps(matrix_payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for name, payload in (
        ("compact", compact_payload),
        ("macro-only", macro_payload),
        ("indicator", indicator_payload),
        ("trade-ideas", ideas_payload),
    ):
        (SIBLINGS / f"{name}.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    print(f"matrix      {MATRIX_OUT.relative_to(ROOT)} · {len(wide)} rows × {len(COLUMNS)} marks")
    print(f"compact     {len(compact_payload['rows'])} rows · identity "
          f"{compact_payload['identity']['score_equals_groups']}/{len(compact_payload['rows'])} · "
          f"wide-table mismatches {len(compact_mismatches)}")
    print(f"macro-only  {len(macro_payload['rows'])} rows · identity "
          f"{macro_payload['identity']['score_equals_marks']}/{len(macro_payload['rows'])} · "
          f"wide-table mismatches {len(macro_mismatches)}")
    print(f"indicator   controls frozen · values not published")
    print(f"trade ideas {ideas_payload['asset']} · panel frozen")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
