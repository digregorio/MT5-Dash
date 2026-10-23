"""Freeze the Asset Scorecard pages captured on 22/10/2026.

``pages/Asset Scorecard`` holds 25 Looker exports taken between 20:19:37 and
20:28:49, one per selected asset. Every export paints the same report for a
different ``Symbol`` selection.

Why the page is read by geometry
--------------------------------
Looker writes its widgets in z-order, not in reading order. Each macro label is
a ``simple-description`` and its values are a separate ``simple-table`` a few
pixels below; the section chips are one-cell tables, while the growth/inflation
chips are multi-row tables. This extractor locates every widget by its
``top/left`` box and pairs each macro label with the value table that sits in
its row, so a label can never take the next row's numbers.

What one export publishes
-------------------------
* the ``Symbol`` selector (the asset's reference display name);
* the score panel (Total / Technical / Sentiment / ECO);
* the fixed section chips: Technical Signal, Trend reading, Seasonality,
  Sentiment Bias, COT Data, COT Net Positioning, COT Weekly Change, Eco Growth
  Signal, Inflation, Jobs Market;
* the two chip tables of the macro block: five growth rows and four inflation
  rows (CPI, PPI, PCE, Interest Rates);
* the fourteen macro rows (GDP … JOLTS) with their currency prefix, optional
  verdict chip, actual / forecast / third column / date / date colour;
* the COT card (Long %, Short %, Change %, report date + colour);
* the crowd bar (Long % / Short %);
* "EdgeFinder score over time": 60 daily bars, Aug 23 → Oct 21, read from the
  chart's accessibility table.

Identities are measured, never repaired: an export whose numbers disagree with
itself is recorded under ``anomalies`` with its values.

Usage::

    py scripts/extract_asset_scorecard_reference.py            # write fixture
    py scripts/extract_asset_scorecard_reference.py --print    # stdout only
"""
from __future__ import annotations

import argparse
import html as html_lib
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PAGES = ROOT / "pages" / "Asset Scorecard"
OUT = ROOT / "fixtures" / "asset_scorecard_reference"

ZERO_WIDTH = {ord(ch): None for ch in "\u200b\u200c\u200d\u2060\ufeff"}
STAMP = re.compile(r"\((\d{2})_(\d{2})_(\d{4})[ _](\d{2})[：:](\d{2})[：:](\d{2})\)")
COMPONENT = re.compile(r"<div _ngcontent-[\w-]+ cdkdrag class=\"cdk-drag lego-component-repeat")
BOX = re.compile(r"top:([\d.]+)px;left:([\d.]+)px;width:([\d.]+)px;height:([\d.]+)px")
KIND = re.compile(r"<ng2-canvas-component [^>]*class=\"?([^\">]+)")
HEADER = re.compile(r"class=\"?colName[^\" >]*(?: word-wrap)?\"? title=(\"[^\"]*\"|[^ >]+)")
CHART_TITLE = re.compile(r"<chart-title[^>]*>.*?class=\"mat-mdc-tooltip-trigger chart-title\"[^>]*>(.*?)</div>", re.S)
ROW = re.compile(r"<div class=\"row block-\d+ index-\d+\"[^>]*>(.*?)(?=<div class=\"row block-|<div class=bottom-dummy)", re.S)
CELL = re.compile(r"<div class=\"?cell(?: word-wrap)?\"?(?: title=(?:\"[^\"]*\"|[^ >]+))? style=([^>]*)><span class=cell-value[^>]*>(.*?)</span>", re.S)

# Reference display name -> canonical catalog / Top Setups symbol. The seven
# currency indexes are Top-Setups-only rows whose canonical key is the currency
# (AUD …); the rest are the catalog symbols behind the reference's labels.
CANONICAL: dict[str, str] = {
    "AU-DOLLAR": "AUD",
    "CA-DOLLAR": "CAD",
    "CH-FRANC": "CHF",
    "EURO": "EUR",
    "GB-POUND": "GBP",
    "JP-YEN": "JPY",
    "NZ-DOLLAR": "NZD",
    "US-DOLLAR": "DXY",
    "BITCOIN": "BTCUSD",
    "ETHEREUM": "ETHUSD",
    "GOLD": "XAUUSD",
    "SILVER": "XAGUSD",
    "COPPER": "COPPER",
    "NATGAS": "NATGAS",
    "USOIL": "USOIL",
    "DAX": "GER40",
    "DOW": "US30",
    "NASDAQ": "NAS100",
    "SPX500": "US500",
    "RUSSELL": "RUSSELL",
    "UK100": "UK100",
    "CHINA50": "CHINA50",
    "NIKKEI": "JPN225",
    "US10T": "US10Y",
    "PLATINUM": "PLATINUM",
}

WORDS = ("Very Bullish", "Very Bearish", "Bullish", "Bearish", "Neutral")
MACRO_LABELS = (
    "GDP Growth QoQ",
    "Manufacturing PMIS",
    "Services PMIS",
    "Retail Sales MoM",
    "Consumer Confidence",
    "CPI YoY",
    "PPI YoY",
    "PCE YoY",
    "2 Yr Yield (21 day SMA)",
    "Non-Farm Payroll",
    "Unemployment Rate %",
    "Weekly Jobless Claims",
    "ADP Employment Change",
    "JOLTS Job Openings",
)
GROWTH_ROWS = ("GDP", "Manufacturing PMI", "Services PMI", "Retail Sales", "Consumer Confid.")
INFLATION_ROWS = ("CPI YoY", "PPI YoY", "PCE YoY", "Interest Rates")
SCORE_HEADERS = ("Total Score", "Technical Score", "Sentiment Score", "ECO Score")


def sign_word(score: int | None) -> str | None:
    if score is None:
        return None
    return "Bullish" if score > 0 else "Bearish" if score < 0 else "Neutral"


def vote(word: str | None) -> int | None:
    """One reading's vote in the score arithmetic: direction only, never ±2.

    The score panel sums *directions*: CHINA50's "Very Bearish" Technical Signal
    counts as one Bearish leg (Technical −3 = −1 −1 −1), and DOW's "Very Bullish"
    counts as one Bullish leg (Technical +3 = +1 +1 +1). The "Very" in a chip is
    strength, not an extra vote.
    """
    if word in ("Bullish", "Very Bullish"):
        return 1
    if word in ("Bearish", "Very Bearish"):
        return -1
    if word == "Neutral":
        return 0
    return None


def group_chip(score: int | None, very_at: int) -> str | None:
    """A group chip's five bands; each block has its own 'Very' threshold.

    Measured off the 25 prints: Growth turns Very at ±2 (CA +2, NIKKEI −2) while
    Inflation stays Bullish/Bearish at ±2 and turns Very at ±3 (EURO +2 Bullish,
    GB +3 Very Bullish, UK100 −3 Very Bearish). Jobs has no ±2 observation on
    this capture, so it shares Growth's ±2 threshold (symmetric with its five
    rows); COT's chip is the plain sign of its two votes.
    """
    if score is None:
        return None
    if score >= very_at:
        return "Very Bullish"
    if score >= 1:
        return "Bullish"
    if score <= -very_at:
        return "Very Bearish"
    if score <= -1:
        return "Bearish"
    return "Neutral"


def _plain(fragment: str) -> str:
    text = fragment
    for _ in range(4):
        text = re.sub(r"(?s)<[^>]+>", " ", text)
        text = html_lib.unescape(text)
    return re.sub(r"\s+", " ", text.translate(ZERO_WIDTH)).strip()


def _captured_at(path: Path) -> str:
    match = STAMP.search(path.name)
    if not match:
        raise ValueError(f"no capture stamp in {path.name!r}")
    d, mo, y, hh, mm, ss = match.groups()
    return f"{y}-{mo}-{d}T{hh}:{mm}:{ss}"


def _components(body: str) -> list[dict[str, Any]]:
    starts = [match.start() for match in COMPONENT.finditer(body)] + [len(body)]
    out = []
    for start, end in zip(starts, starts[1:]):
        chunk = body[start:end]
        box = BOX.search(chunk[:800])
        kind = KIND.search(chunk)
        if box is None:
            continue
        top, left, width, height = (float(value) for value in box.groups())
        name = (kind.group(1) if kind else "?").replace("gs://jjbuckley-datastudio/", "")
        out.append({"top": top, "left": left, "width": width, "height": height,
                    "kind": name.replace("&nbsp;", " ").split()[0], "html": chunk})
    return out


def _table(chunk: str) -> tuple[list[str], list[list[dict[str, Any]]]]:
    headers = [html_lib.unescape(value.strip('"')) for value in HEADER.findall(chunk)]
    title = CHART_TITLE.search(chunk)
    if title and not headers:
        headers = [_plain(title.group(1))]
    rows = []
    for row in ROW.findall(chunk):
        cells = []
        for style, text in CELL.findall(row):
            background = re.search(r"background-color:([^;]+)", style)
            cells.append({"text": _plain(text), "bg": background.group(1) if background else None})
        if cells:
            rows.append(cells)
    return headers, rows


def _chart_table(chunk: str) -> tuple[list[str], list[list[str]]] | None:
    table = re.search(
        r"A tabular representation of the data in the chart\.\"[^>]*><table><thead><tr>(.*?)<tbody>(.*?)</table>",
        chunk, re.S)
    if not table:
        return None
    headers = re.findall(r"<th>([^<]*)", table.group(1))
    rows = [[cell.strip() for cell in re.findall(r"<td>([^<]*)", row)]
            for row in re.findall(r"<tr>(.*?)(?=<tr>|$)", table.group(2), re.S)]
    return headers, [row for row in rows if any(row)]


def _chart_dates(labels: list[str], count: int, year: int, step: int) -> list[str]:
    """Daily bars: the first x-label is bar 0 and labels step ``step`` bars apart."""
    first = datetime.strptime(f"{labels[0]} {year}", "%b %d %Y").date()
    for index, label in enumerate(labels):
        expected = first + timedelta(days=step * index)
        printed = datetime.strptime(f"{label} {year}", "%b %d %Y").date()
        if printed != expected:
            raise ValueError(f"chart label {label!r} is not {step} days after the previous one")
    return [(first + timedelta(days=offset)).isoformat() for offset in range(count)]


def _float(text: str | None) -> float | None:
    if text is None:
        return None
    cleaned = str(text).replace(",", "").replace("%", "").strip()
    if cleaned in {"", "-", "0"}:
        return 0.0 if cleaned == "0" else None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _score_history(chunk: str, captured_at: str) -> dict[str, Any] | None:
    parsed = _chart_table(chunk)
    if parsed is None:
        return None
    headers, rows = parsed
    if headers[:3] != ["Neutral Score", "Bullish Score", "Bearish Score"]:
        raise ValueError(f"unexpected score-history headers {headers[:3]!r}")
    values: list[int | None] = []
    reference_lines: set[tuple[int, ...]] = set()
    for row in rows:
        filled = [value for value in row[:3] if value]
        if len(filled) > 1:
            raise ValueError(f"score-history row has {len(filled)} values: {row!r}")
        values.append(int(filled[0]) if filled else None)
        if len(row) > 3:
            reference_lines.add(tuple(int(value) for value in row[3:] if value))
    labels = re.findall(
        r"<text text-anchor=end x=([\d.]+) y=[\d.]+ font-family=Roboto font-size=16 "
        r"transform=\"rotate\(-30[^\"]*\"[^>]*>([^<]+)</text>", chunk)
    names = [label for _, label in labels]
    if len(names) < 2:
        raise ValueError("score-history chart has fewer than two x labels")
    # The ten printed labels sit six bars apart (Aug 23 → Oct 16); the series is
    # daily and ends the day before the capture.
    step = 6
    dates = _chart_dates(names, len(values), int(captured_at[:4]), step)
    return {
        "headers": headers[:3],
        "bands": [list(line) for line in sorted(reference_lines)],
        "labels": names,
        "dates": dates,
        "values": values,
        "missing_values": [index for index, value in enumerate(values) if value is None],
    }


def _macro_row(cells: list[dict[str, Any]]) -> dict[str, Any]:
    """Split one macro value table into its optional prefix/chip and 5 columns."""
    texts = [cell["text"] for cell in cells]
    if not texts:
        # The reference leaves the whole row widget empty when the region has no
        # release for that label (CHINA50 Consumer Confidence on this capture).
        return {"display": "empty", "currency": None, "chip": None, "raw": []}
    currency = None
    chip = None
    # The reference always keeps the currency column, but an empty row prints a
    # bare "0" there (NFP/claims/ADP/JOLTS/PCE on this capture). A populated row
    # prints "AU-", "EU-", "US-", "AU-DOLLAR", "BITCOIN" …
    if len(texts) >= 6 and texts[0] not in WORDS:
        currency = texts.pop(0)
    if texts and texts[0] in WORDS:
        chip = texts.pop(0)
    if len(texts) != 5:
        # The 2yr-yield row prints one sentence instead of the five columns.
        if len(texts) == 1:
            return {"display": "statement", "statement": texts[0], "chip": chip,
                    "currency": currency, "raw": [cell["text"] for cell in cells]}
        raise ValueError(f"macro row has {len(texts)} value cells: {[cell['text'] for cell in cells]!r}")
    actual, forecast, surprise, date, colour = texts
    return {
        "display": "numbers",
        "currency": currency,
        "chip": chip,
        "actual": actual,
        "forecast": forecast,
        "surprise": surprise,
        "date": date,
        "date_color": colour,
        "actual_value": _float(actual),
        "forecast_value": _float(forecast),
        "surprise_value": _float(surprise),
        "raw": [cell["text"] for cell in cells],
    }


def parse(path: Path) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    body = re.sub(r"(?s)<(script|style)[^>]*>.*?</\1>", " ", raw)
    components = _components(body)

    tables: list[dict[str, Any]] = []
    descriptions: list[dict[str, Any]] = []
    symbol = country = None
    chart = None
    data_last_updated = None
    stale_items = "Some items on the page have not been updated" in _plain(body)
    for item in components:
        box = {key: item[key] for key in ("top", "left", "width", "height")}
        if item["kind"] == "simple-table":
            headers, rows = _table(item["html"])
            tables.append({**box, "headers": headers, "rows": rows})
        elif item["kind"] == "simple-description":
            descriptions.append({**box, "text": _plain(item["html"])})
        elif item["kind"] == "simple-barchart":
            parsed = _chart_table(item["html"])
            if parsed and parsed[0][:3] == ["Neutral Score", "Bullish Score", "Bearish Score"]:
                chart = _score_history(item["html"], _captured_at(path))
        elif item["kind"] == "dimension-filter":
            text = _plain(item["html"])
            if text.startswith("Symbol :"):
                symbol = re.search(r"Symbol : ([A-Z0-9-]+) \((\d+)\)", text)
                symbol = symbol.group(1) if symbol else None
            elif text.startswith("Country :"):
                country = re.search(r"Country : ([A-Z, ]+) \((\d+)\)", text)
                country = country.group(1) if country else None
        elif item["kind"] == "image-component":
            match = re.search(r"Data Last Updated: ([0-9/]+ [0-9:]+ [AP]M)", _plain(item["html"]))
            data_last_updated = match.group(1) if match else None
    if symbol is None:
        raise ValueError(f"{path.name}: Symbol selector not found")
    if chart is None:
        raise ValueError(f"{path.name}: score-history chart not found")

    def one(headers: tuple[str, ...] | str, *, left_min: float = 0, left_max: float = 10_000,
            rows: int | None = None) -> dict[str, Any]:
        wanted = (headers,) if isinstance(headers, str) else headers
        found = [table for table in tables
                 if tuple(table["headers"][:len(wanted)]) == wanted
                 and left_min <= table["left"] <= left_max
                 and (rows is None or len(table["rows"]) == rows)]
        if len(found) != 1:
            raise ValueError(f"{path.name}: expected one {wanted} table, found {len(found)}")
        return found[0]

    def word_table(headers: tuple[str, ...] | str) -> str:
        table = one(headers)
        return table["rows"][0][0]["text"] if table["rows"] and table["rows"][0] else "No data"

    score_table = one(SCORE_HEADERS)
    score_values = [cell["text"] for cell in score_table["rows"][0]]
    scores = dict(zip(SCORE_HEADERS, (int(value) for value in score_values)))

    technical_signal = word_table("Technical Signal")
    trend_table = one(tuple(), left_min=590, left_max=620, rows=2)
    trend = {row[0]["text"]: row[1]["text"] for row in trend_table["rows"]}
    sentiment_bias = word_table("Sentiment Bias")
    cot_data = word_table("COT Data")
    cot_net = word_table("COT Net Positioning")
    cot_change = word_table("COT Weekly Change")
    eco_growth = word_table("Eco Growth Signal")
    inflation_chip = word_table("Inflation")
    jobs_market = word_table("Jobs Market")

    growth_table = one(tuple(), left_min=580, left_max=610, rows=5)
    growth = {row[0]["text"]: row[1]["text"] for row in growth_table["rows"]}
    inflation_table = one(INFLATION_ROWS)
    inflation = {label: cell["text"] for label, cell in zip(inflation_table["headers"], inflation_table["rows"][0])}

    # Macro rows: pair each label with the value table in its own band. The
    # macro value tables start at left ≥ 850; the group chip tables do not.
    macro: dict[str, Any] = {}
    for label in MACRO_LABELS:
        owners = [item for item in descriptions if item["text"] == label]
        if len(owners) != 1:
            raise ValueError(f"{path.name}: expected one {label!r} description, found {len(owners)}")
        owner = owners[0]
        candidates = [
            table for table in tables
            if table["left"] >= 850 and table["headers"] == []
            and abs(table["top"] - owner["top"]) <= 20
            and table is not growth_table and table is not inflation_table
        ]
        if len(candidates) != 1:
            raise ValueError(
                f"{path.name}: {label!r} matched {len(candidates)} value tables: "
                f"{[(table['top'], table['left']) for table in candidates]}")
        macro[label] = _macro_row(candidates[0]["rows"][0] if candidates[0]["rows"] else [])

    cot_long = one(("Long %", "Short %"))
    long_raw, short_raw = (cell["text"] for cell in cot_long["rows"][0])
    cot_change_table = one(("Change %",))
    change_raw = cot_change_table["rows"][0][0]["text"]
    cot_date_table = one(("Date", "#DateColor"))
    cot_date_raw, cot_date_color = (cell["text"] for cell in cot_date_table["rows"][0])

    # The crowd bar carries its split in the chart's accessibility table.
    crowd_long = crowd_short = None
    for item in components:
        if item["kind"] != "simple-barchart":
            continue
        parsed = _chart_table(item["html"])
        if parsed and parsed[0] == ["Long", "Short"] and parsed[1] and len(parsed[1][0]) == 2:
            crowd_long, crowd_short = (cell for cell in parsed[1][0])

    quote_time = None
    for table in tables:
        if table["headers"] or not table["rows"] or len(table["rows"][0]) != 1:
            continue
        text = table["rows"][0][0]["text"]
        if re.fullmatch(r"[A-Z][a-z]{2} \d{1,2}, \d{4}, \d{1,2}:\d{2}:\d{2} [AP]M", text):
            quote_time = text

    captured_at = _captured_at(path)
    sections = {
        "technical_signal": technical_signal,
        "trend_reading": trend.get("Trend reading"),
        "seasonality": trend.get("Seasonality"),
        "sentiment_bias": sentiment_bias,
        "cot_data": cot_data,
        "cot_net": cot_net,
        "cot_change": cot_change,
        "eco_growth": eco_growth,
        "inflation": inflation_chip,
        "jobs_market": jobs_market,
    }
    return {
        "asset": symbol,
        "canonical_symbol": CANONICAL.get(symbol, symbol),
        "source": f"pages/Asset Scorecard/{path.name}",
        "captured_at": captured_at,
        "data_last_updated": data_last_updated,
        "stale_items": stale_items,
        "quote_time": quote_time,
        "country_filter": country,
        "scores": scores,
        "sections": sections,
        "growth": growth,
        "inflation": inflation,
        "macro_rows": macro,
        "cot": {
            "long": long_raw,
            "short": short_raw,
            "change": change_raw,
            "date": cot_date_raw,
            "date_color": cot_date_color,
            "long_value": _float(long_raw),
            "short_value": _float(short_raw),
            "change_value": _float(change_raw),
        },
        "crowd": {
            "long": crowd_long,
            "short": crowd_short,
            "long_value": _float(crowd_long),
            "short_value": _float(crowd_short),
        },
        "score_history": chart,
    }


def _identity(item: dict[str, Any]) -> dict[str, Any]:
    scores = item["scores"]
    sections = item["sections"]
    growth_marks = [vote(word) for word in item["growth"].values()]
    inflation_marks = [vote(word) for word in item["inflation"].values()]
    jobs_labels = ("Non-Farm Payroll", "Unemployment Rate %", "Weekly Jobless Claims",
                   "ADP Employment Change", "JOLTS Job Openings")
    jobs_marks = [vote(item["macro_rows"][label].get("chip")) for label in jobs_labels]
    technical = _sum([vote(sections["technical_signal"]), vote(sections["trend_reading"]),
                      vote(sections["seasonality"])])
    sentiment = _sum([vote(sections["cot_net"]), vote(sections["cot_change"]),
                      vote(sections["sentiment_bias"])])
    growth_sum = _sum(growth_marks)
    inflation_sum = _sum(inflation_marks)
    jobs_sum = _sum(jobs_marks)
    eco = _sum([growth_sum, inflation_sum, jobs_sum])
    total = _sum([technical, sentiment, eco])
    cot_sum = _sum([vote(sections["cot_net"]), vote(sections["cot_change"])])
    cot_expected = (
        "Neutral" if cot_sum is None else
        "Bullish" if cot_sum > 0 else "Bearish" if cot_sum < 0 else "Neutral")
    return {
        "technical_marks": {
            "Technical Signal": vote(sections["technical_signal"]),
            "Trend reading": vote(sections["trend_reading"]),
            "Seasonality": vote(sections["seasonality"]),
        },
        "sentiment_marks": {
            "COT Net Positioning": vote(sections["cot_net"]),
            "COT Weekly Change": vote(sections["cot_change"]),
            "Sentiment Bias": vote(sections["sentiment_bias"]),
        },
        "growth_marks": dict(zip(item["growth"], growth_marks)),
        "inflation_marks": dict(zip(item["inflation"], inflation_marks)),
        "jobs_marks": dict(zip(jobs_labels, jobs_marks)),
        "technical": technical,
        "sentiment": sentiment,
        "growth": growth_sum,
        "inflation": inflation_sum,
        "jobs": jobs_sum,
        "eco": eco,
        "total": total,
        "matches": {
            "total_is_section_sum": total == scores["Total Score"],
            "technical_matches": technical == scores["Technical Score"],
            "sentiment_matches": sentiment == scores["Sentiment Score"],
            "eco_matches": eco == scores["ECO Score"],
            "growth_chip_matches": group_chip(growth_sum, 2) == sections["eco_growth"],
            "inflation_chip_matches": group_chip(inflation_sum, 3) == sections["inflation"],
            "jobs_chip_matches": group_chip(jobs_sum, 2) == sections["jobs_market"],
            "cot_chip_matches": cot_expected == sections["cot_data"],
        },
    }


def _sum(values: list[int | None]) -> int | None:
    present = [value for value in values if value is not None]
    return sum(present) if present else None


def build() -> dict[str, Any]:
    files = sorted(PAGES.glob("*Asset Scorecard*.html"))
    if not files:
        raise SystemExit(f"no Asset Scorecard captures under {PAGES}")
    parsed = [parse(path) for path in files]

    assets: dict[str, dict[str, Any]] = {}
    duplicates, anomalies = [], {}
    for item in parsed:
        name = item["asset"]
        if name in assets:
            duplicates.append({"asset": name, "source": item["source"]})
            continue
        identity = _identity(item)
        failed = sorted(check for check, passed in identity["matches"].items() if not passed)
        if failed:
            anomalies[name] = {"failed": failed, "identity": identity, "scores": item["scores"]}
        assets[name] = {
            **{key: item[key] for key in (
                "canonical_symbol", "source", "captured_at", "data_last_updated", "stale_items",
                "quote_time", "country_filter", "scores", "sections", "growth", "inflation",
                "macro_rows", "cot", "crowd", "score_history")},
            "identity": identity,
        }

    def count(check: str) -> int:
        return sum(1 for item in assets.values() if item["identity"]["matches"][check])

    labels_seen = {
        label: sum(1 for item in assets.values() if label in item["macro_rows"])
        for label in MACRO_LABELS
    }
    return {
        "contract": "edgefinder-asset-scorecard-reference/v1",
        "captured_window": f"{parsed[0]['captured_at']}..{parsed[-1]['captured_at'][11:]}",
        "capture_count": len(files),
        "unique_assets": len(assets),
        "duplicates": duplicates,
        "canonical_symbols": {name: item["canonical_symbol"] for name, item in assets.items()},
        "macro_labels": list(MACRO_LABELS),
        "growth_rows": list(GROWTH_ROWS),
        "inflation_rows": list(INFLATION_ROWS),
        "score_headers": list(SCORE_HEADERS),
        "score_history_bars": next(iter(assets.values()))["score_history"] and
                              len(next(iter(assets.values()))["score_history"]["values"]),
        "chip_rules": {
            "growth": "sum of the five row votes; +2 or more Very Bullish, +1 Bullish, 0 Neutral, -1 Bearish, -2 or less Very Bearish",
            "inflation": "sum of the four row votes; +3 or more Very Bullish, +1..+2 Bullish, 0 Neutral, -2..-1 Bearish, -3 or less Very Bearish",
            "jobs": "sum of the five row votes; +2 or more Very Bullish, +1 Bullish, 0 Neutral, -1 Bearish, -2 or less Very Bearish (no -2 observation on this capture)",
            "cot_data": "sign of COT Net Positioning + COT Weekly Change (both No data reads Neutral); no Very band observed",
            "score_arithmetic": "each row's chip is one directional vote (+1/-1/0); a 'Very' word is strength, not a second vote",
        },
        "note": (
            "Golden snapshot of the 22/10/2026 Asset Scorecard, read by widget geometry. Values are "
            "the reference's own prints (the vendor's model), not the clone's. Score panel: Total = "
            "Technical + Sentiment + ECO; Technical = Technical Signal + Trend reading + Seasonality; "
            "Sentiment = COT Net Positioning + COT Weekly Change + Sentiment Bias; ECO = five growth "
            "chips + four inflation chips + five jobs rows. Each chip counts one directional vote, so "
            "'Very' is strength, not magnitude. The macro rows print the selected asset's regional "
            "releases, with the currency prefix the reference uses (AU-, EU-, US- …)."
        ),
        "identities": {
            "assets": len(assets),
            "total_is_section_sum": count("total_is_section_sum"),
            "technical_matches": count("technical_matches"),
            "sentiment_matches": count("sentiment_matches"),
            "eco_matches": count("eco_matches"),
            "growth_chip_matches": count("growth_chip_matches"),
            "inflation_chip_matches": count("inflation_chip_matches"),
            "jobs_chip_matches": count("jobs_chip_matches"),
            "cot_chip_matches": count("cot_chip_matches"),
        },
        "macro_label_counts": labels_seen,
        "assets": assets,
        "anomalies": anomalies,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--print", dest="print_only", action="store_true", help="print, do not write")
    args = parser.parse_args()
    payload = build()
    if args.print_only:
        print(json.dumps(payload, ensure_ascii=False, indent=1))
    else:
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "asset_scorecard.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"asset scorecard  {OUT.relative_to(ROOT)}/asset_scorecard.json")
    identities = payload["identities"]
    print(f"captures         {payload['capture_count']} · unique assets {payload['unique_assets']}"
          f" · duplicates {len(payload['duplicates'])}")
    print(f"identities       total = sections {identities['total_is_section_sum']}/{identities['assets']}"
          f" · technical {identities['technical_matches']}/{identities['assets']}"
          f" · sentiment {identities['sentiment_matches']}/{identities['assets']}"
          f" · eco {identities['eco_matches']}/{identities['assets']}")
    print(f"chips            growth {identities['growth_chip_matches']}/{identities['assets']}"
          f" · inflation {identities['inflation_chip_matches']}/{identities['assets']}"
          f" · jobs {identities['jobs_chip_matches']}/{identities['assets']}"
          f" · cot {identities['cot_chip_matches']}/{identities['assets']}")
    print(f"anomalies        {', '.join(payload['anomalies']) or 'none'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
