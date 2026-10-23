"""Freeze the Forex Scorecard pages captured on 22/10/2026 (contract v2).

``pages/Forex Scorecard`` holds 29 Looker exports taken between 13:45 and 13:54,
one per selected currency pair. Every export paints the **same** report for a
different ``Symbol`` selection.

Why the page is read by geometry
--------------------------------
Looker writes its widgets in z-order, not in reading order: the Technical
Signal gauge is serialised *before* the EdgeFinder Bias gauge, and each of the
COT/Sentiment gauges right after the *previous* card's title. Reading "title →
next number" (what contract v1 did) therefore shifted three of the six marks
by one card. This extractor locates every widget by its ``top/left`` box and
assigns a gauge or a sub-row table to the card frame that contains its centre.

What one export publishes
-------------------------
* the six comparison cards (word + lighthouse gauge value) and their sub-rows;
* the EdgeFinder Bias gauge (the six-card total) and its five-band word;
* "Recent realized volatility" (band word, 7-day and 90-day average move);
* Target 1/2/3 (``N/A`` when the bias is Neutral);
* "EdgeFinder score over time": 30 daily bars, Sep 22 → Oct 21, read from the
  chart's accessibility table, with the 0 reference line and the ±5…±12 bands;
* the ``Symbol`` drop-down, whose list prints every pair with its
  ``EdgeFinder Score`` (the leaderboard); 25 of the 29 exports were taken with
  the list open, each showing a virtualised window of it.

Identities are measured, never repaired: an export that disagrees with itself
(AUDJPY's gauge 5 under six cards summing to 8; AUDCHF's list entry 0 beside a
page total of −1) is recorded under ``anomalies`` with its numbers.

Usage::

    py scripts/extract_forex_scorecard_reference.py            # write fixture
    py scripts/extract_forex_scorecard_reference.py --print    # stdout only
"""
from __future__ import annotations

import argparse
import html as html_lib
import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PAGES = ROOT / "pages" / "Forex Scorecard"
OUT = ROOT / "fixtures" / "forex_scorecard_reference"

ZERO_WIDTH = {ord(ch): None for ch in "\u200b\u200c\u200d\u2060\ufeff"}
STAMP = re.compile(r"\((\d{2})_(\d{2})_(\d{4})[ _](\d{2})[：:](\d{2})[：:](\d{2})\)")
COMPONENT = re.compile(r"<div _ngcontent-[\w-]+ cdkdrag class=\"cdk-drag lego-component-repeat")
BOX = re.compile(r"top:([\d.]+)px;left:([\d.]+)px;width:([\d.]+)px;height:([\d.]+)px")
KIND = re.compile(r"<ng2-canvas-component [^>]*class=\"?([^\">]+)")
HEADER = re.compile(r"class=\"?colName[^\" >]*(?: word-wrap)?\"? title=(\"[^\"]*\"|[^ >]+)")
CHART_TITLE = re.compile(r"<chart-title[^>]*>.*?class=\"mat-mdc-tooltip-trigger chart-title\"[^>]*>(.*?)</div>", re.S)
ROW = re.compile(r"<div class=\"row block-\d+ index-\d+\"[^>]*>(.*?)(?=<div class=\"row block-|<div class=bottom-dummy)", re.S)
CELL = re.compile(r"<div class=\"?cell(?: word-wrap)?\"?(?: title=(?:\"[^\"]*\"|[^ >]+))? style=([^>]*)><span class=cell-value[^>]*>(.*?)</span>", re.S)

# Card title (as printed) -> key, in the order the page reads left to right.
CARDS: dict[str, str] = {
    "Technical Signal": "technical",
    "Institutional Activity (COT)": "cot",
    "Sentiment Bias": "sentiment",
    "Eco Growth Comparison": "eco",
    "Jobs Market Comparison": "jobs",
    "Inflation Data Comparison": "inflation",
}
CARD_KEYS = tuple(CARDS.values())
CARD_FRAME = (341.0, 383.0)  # the six outlined card panels are 341 × 383

# The lighthouse gauge is a 280° arc whose fill is (v − min)/(max − min); the
# decoded half-range of each gauge (min = −range, max = +range).
GAUGE_RANGES = {"technical": 4.1, "cot": 3.1, "sentiment": 2.1, "eco": 5.1,
                "jobs": 3.1, "inflation": 4.1, "bias": 18.1}

WORDS = ("Very Bullish", "Very Bearish", "Bullish", "Bearish", "Neutral")


def verdict(score: int) -> str:
    """Five-band verdict of the EdgeFinder Bias gauge (the clone's `_reference_verdict`)."""
    if score >= 7:
        return "Very Bullish"
    if score >= 4:
        return "Bullish"
    if score > -4:
        return "Neutral"
    if score > -7:
        return "Bearish"
    return "Very Bearish"


def sign_word(value: int) -> str:
    return "Bullish" if value > 0 else "Bearish" if value < 0 else "Neutral"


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
        box = BOX.search(chunk[:600])
        kind = KIND.search(chunk)
        if box is None:
            continue
        top, left, width, height = (float(value) for value in box.groups())
        name = (kind.group(1) if kind else "?").replace("gs://jjbuckley-datastudio/", "")
        out.append({"top": top, "left": left, "width": width, "height": height,
                    "kind": name.replace("&nbsp;", " ").split()[0], "html": chunk})
    return out


def _centre_inside(item: dict[str, Any], frame: dict[str, Any]) -> bool:
    cx = item["left"] + item["width"] / 2
    cy = item["top"] + item["height"] / 2
    return (frame["left"] <= cx <= frame["left"] + frame["width"]
            and frame["top"] <= cy <= frame["top"] + frame["height"])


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


def _gauge(chunk: str) -> dict[str, Any]:
    inner = chunk
    for _ in range(3):
        inner = html_lib.unescape(inner)
    value = re.search(r"id=progress__value[^>]*>([^<]*)<", inner)
    arcs: dict[str, dict[str, Any]] = {}
    for name, style in re.findall(r"<circle id=(progress__\w+)[^>]*?style=\"?([^\">]*)", inner):
        dash = float(re.search(r"stroke-dasharray:([\d.]+)", style).group(1))
        offset = float(re.search(r"stroke-dashoffset:([\d.\-]+)", style).group(1))
        stroke = re.search(r"stroke:([^;\"]+)", style).group(1)
        arcs[name] = {"length": dash - offset, "stroke": stroke}
    background = arcs.get("progress__background")
    arc = arcs.get("progress__arc")
    fraction = round(arc["length"] / background["length"], 4) if background and arc else None
    return {
        "value": int(value.group(1).strip()) if value else None,
        "fraction": fraction,
        "background": background["stroke"] if background else None,
        "arc": arc["stroke"] if arc else None,
    }


def _dropdown(body: str) -> dict[str, Any] | None:
    match = re.search(
        r"md-virtual-repeat-sizer role=presentation style=height:(\d+)px></div>"
        r"<div class=md-virtual-repeat-offsetter role=presentation(?: style=transform:translateY\((\d+)px\))?>"
        r"(.*?)</md-virtual-repeat-container>", body, re.S)
    if not match:
        return None
    items = []
    for classes, symbol, score in re.findall(
            r"<div md-virtual-repeat=\"item in \$ctrl.displayedItems\" class=\"([^\"]+)\".*?"
            r"<span title=([^ >]+) class=dimension-value>.*?"
            r"<span ng-if=\$ctrl.settings.showMetricValue title=([^ >]+) class=metric-value>", match.group(3), re.S):
        items.append({"symbol": symbol, "score": int(score), "selected": "selected" in classes.split()})
    if not items:
        return None
    return {"sizer_px": int(match.group(1)), "offset_px": int(match.group(2) or 0), "items": items}


def _score_chart(chunk: str) -> dict[str, Any] | None:
    table = re.search(r"A tabular representation of the data in the chart\.\"[^>]*><table><thead><tr>(.*?)<tbody>(.*?)</table>", chunk, re.S)
    if not table:
        return None
    headers = re.findall(r"<th>([^<]*)", table.group(1))
    rows = [[cell.strip() for cell in re.findall(r"<td>([^<]*)", row)]
            for row in re.findall(r"<tr>(.*?)(?=<tr>|$)", table.group(2), re.S)]
    labels = re.findall(r"<text text-anchor=end x=([\d.]+) y=[\d.]+ font-family=Roboto font-size=16 "
                        r"transform=\"rotate\(-30[^\"]*\"[^>]*>([^<]+)</text>", chunk)
    return {"headers": headers, "rows": rows, "labels": [label for _, label in labels]}


def _chart_dates(labels: list[str], count: int, year: int) -> list[str]:
    """Daily bars: the first x-label is bar 0 and labels step four bars apart."""
    from datetime import datetime, timedelta

    first = datetime.strptime(f"{labels[0]} {year}", "%b %d %Y").date()
    for index, label in enumerate(labels):
        expected = first + timedelta(days=4 * index)
        printed = datetime.strptime(f"{label} {year}", "%b %d %Y").date()
        if printed != expected:
            raise ValueError(f"chart label {label!r} is not four days after the previous one")
    return [(first + timedelta(days=offset)).isoformat() for offset in range(count)]


def parse(path: Path) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    body = re.sub(r"(?s)<(script|style)[^>]*>.*?</\1>", " ", raw)
    components = _components(body)
    frames = [item for item in components if item["kind"] == "generic-shape"
              and abs(item["width"] - CARD_FRAME[0]) < 2 and abs(item["height"] - CARD_FRAME[1]) < 2]
    if len(frames) != 6:
        raise ValueError(f"{path.name}: expected 6 card frames, found {len(frames)}")

    tables, gauges = [], []
    symbol = chart = None
    for item in components:
        if item["kind"] == "simple-table":
            headers, rows = _table(item["html"])
            tables.append({**{key: item[key] for key in ("top", "left", "width", "height")},
                           "headers": headers, "rows": rows})
        elif item["kind"] == "lighthouse-gauge":
            gauges.append({**{key: item[key] for key in ("top", "left", "width", "height")}, **_gauge(item["html"])})
        elif item["kind"] == "dimension-filter":
            match = re.search(r"Symbol : ([A-Z0-9]+) \((\d+)\)", _plain(item["html"]))
            symbol = match.group(1) if match else None
        elif item["kind"] == "simple-barchart":
            chart = _score_chart(item["html"])
    if symbol is None:
        raise ValueError(f"{path.name}: Symbol selector not found")

    def frame_of(item: dict[str, Any]) -> dict[str, Any] | None:
        return next((frame for frame in frames if _centre_inside(item, frame)), None)

    cards: dict[str, dict[str, Any]] = {}
    subrows: dict[str, list[dict[str, Any]]] = {key: [] for key in CARD_KEYS}
    bias = None
    for table in tables:
        title = table["headers"][0] if table["headers"] else None
        if title in CARDS and len(table["rows"]) == 1 and len(table["rows"][0]) == 1:
            frame = frame_of(table)
            gauge = [item for item in gauges if frame and _centre_inside(item, frame)]
            if len(gauge) != 1:
                raise ValueError(f"{path.name}: {title} frame holds {len(gauge)} gauges")
            cell = table["rows"][0][0]
            cards[CARDS[title]] = {"word": cell["text"], "word_bg": cell["bg"], "frame": frame,
                                   "value": gauge[0]["value"], "fraction": gauge[0]["fraction"],
                                   "background": gauge[0]["background"], "arc": gauge[0]["arc"]}
        elif title == "EdgeFinder Bias":
            left_gauges = [item for item in gauges if item["left"] < frames[0]["left"] - 50]
            if len(left_gauges) != 1:
                raise ValueError(f"{path.name}: expected one EdgeFinder Bias gauge, found {len(left_gauges)}")
            cell = table["rows"][0][0]
            bias = {"word": cell["text"], "word_bg": cell["bg"], **{key: left_gauges[0][key] for key in
                                                                    ("value", "fraction", "background", "arc")}}
    if set(cards) != set(CARD_KEYS) or bias is None:
        raise ValueError(f"{path.name}: cards found {sorted(cards)}, bias {bias is not None}")

    key_of_frame = {id(card["frame"]): key for key, card in cards.items()}
    for table in tables:
        title = table["headers"][0] if table["headers"] else None
        if title in CARDS or title == "EdgeFinder Bias":
            continue
        frame = frame_of(table)
        key = key_of_frame.get(id(frame)) if frame else None
        if key is None:
            continue
        subrows[key].append(table)

    def words(key: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for table in sorted(subrows[key], key=lambda item: (item["top"], item["left"])):
            if key == "inflation":
                # One row whose four cells sit under the four printed headers.
                out.extend({"label": label, "word": cell["text"], "bg": cell["bg"]}
                           for label, cell in zip(table["headers"], table["rows"][0]))
            elif key == "cot":
                out.append({"label": table["headers"][0], "word": table["rows"][0][0]["text"],
                            "bg": table["rows"][0][0]["bg"]})
            elif key == "sentiment" and table["headers"]:
                out.append({"label": table["headers"][0], "text": table["rows"][0][0]["text"]})
            else:
                out.extend({"label": row[0]["text"], "word": row[1]["text"], "bg": row[1]["bg"]}
                           for row in table["rows"] if len(row) == 2)
        return out

    volatility = next(table for table in tables if table["headers"][:1] == ["Recent realized volatility"])
    vol_cells = volatility["rows"][0]
    targets = next(table for table in tables if table["headers"][:1] == ["Target 1"])
    utc = next((table for table in tables if table["headers"][:1] == ["UTC TIME"]), None)
    updated = re.search(r"Data Last Updated: ([0-9/]+ [0-9:]+ [AP]M)", _plain(body))

    captured_at = _captured_at(path)
    history = None
    if chart is not None:
        values = [int(row[0]) for row in chart["rows"]]
        history = {
            "dates": _chart_dates(chart["labels"], len(values), int(captured_at[:4])),
            "values": values,
            "headers": chart["headers"],
            "reference_lines": sorted({tuple(int(value) for value in row[1:]) for row in chart["rows"]}),
        }
    return {
        "symbol": symbol,
        "source": f"pages/Forex Scorecard/{path.name}",
        "captured_at": captured_at,
        "data_last_updated": updated.group(1) if updated else None,
        "utc_time": utc["rows"][0][0]["text"] if utc and utc["rows"] else None,
        "bias": bias,
        "cards": {key: {field: value for field, value in card.items() if field != "frame"}
                  for key, card in cards.items()},
        "subrows": {key: words(key) for key in CARD_KEYS},
        "volatility": {"band": vol_cells[0]["text"], "avg_move_7d": vol_cells[1]["text"],
                       "avg_move_90d": vol_cells[2]["text"], "seven_day_bg": vol_cells[1]["bg"]},
        "targets": [cell["text"] for cell in targets["rows"][0]],
        "score_history": history,
        "dropdown": _dropdown(body),
    }


def build() -> dict[str, Any]:
    files = sorted(PAGES.glob("*Forex Scorecard*.html"))
    if not files:
        raise SystemExit(f"no Forex Scorecard captures under {PAGES}")
    parsed = [parse(path) for path in files]

    # The leaderboard: every open drop-down shows a virtualised window of one
    # list. The list height divided by the number of pairs is the row height,
    # so each window's offset gives the absolute rank of its first row.
    board: dict[str, int] = {}
    rank: dict[str, int] = {}
    present, absent, divergences = [], [], []
    windows = [item for item in parsed if item["dropdown"]]
    names = {entry["symbol"] for item in windows for entry in item["dropdown"]["items"]}
    sizer = {item["dropdown"]["sizer_px"] for item in windows}
    if len(sizer) != 1 or next(iter(sizer)) % len(names):
        raise ValueError(f"inconsistent drop-down geometry: sizer {sizer}, {len(names)} pairs")
    row_px = next(iter(sizer)) // len(names)
    for item in parsed:
        dropdown = item["dropdown"]
        if not dropdown:
            absent.append(Path(item["source"]).name)
            continue
        present.append(Path(item["source"]).name)
        first = dropdown["offset_px"] // row_px
        for index, entry in enumerate(dropdown["items"]):
            symbol = entry["symbol"]
            if symbol in board and (board[symbol] != entry["score"] or rank[symbol] != first + index):
                divergences.append({"source": Path(item["source"]).name, "symbol": symbol,
                                    "score": entry["score"], "rank": first + index,
                                    "consensus_score": board[symbol], "consensus_rank": rank[symbol]})
                continue
            board.setdefault(symbol, entry["score"])
            rank.setdefault(symbol, first + index)
    order = sorted(board, key=lambda symbol: rank[symbol])
    if [rank[symbol] for symbol in order] != list(range(len(order))):
        raise ValueError("the drop-down windows do not cover a contiguous list")

    symbols: dict[str, dict[str, Any]] = {}
    duplicates, anomalies = [], {}
    for item in parsed:
        symbol = item["symbol"]
        if symbol in symbols:
            duplicates.append({"symbol": symbol, "source": item["source"]})
            continue
        six = sum(item["cards"][key]["value"] for key in CARD_KEYS)
        gauge = item["bias"]["value"]
        listed = board.get(symbol)
        window = item["dropdown"]
        listed_here = next((entry["score"] for entry in window["items"] if entry["symbol"] == symbol), None) if window else None
        checks = {
            "six_card_sum": six,
            "sum_equals_gauge": six == gauge,
            "gauge_equals_leaderboard": listed is not None and gauge == listed,
            "sum_equals_leaderboard": listed is not None and six == listed,
            "leaderboard_in_this_export": listed_here,
            "word_is_gauge_band": item["bias"]["word"] == verdict(gauge),
        }
        problems = []
        if not checks["sum_equals_gauge"]:
            problems.append({"check": "six_cards_sum_to_the_bias_gauge", "six_card_sum": six, "bias_gauge": gauge})
        if listed is not None and gauge != listed:
            problems.append({"check": "bias_gauge_equals_its_leaderboard_row", "bias_gauge": gauge,
                             "leaderboard": listed, "same_export": listed_here is not None})
        if not checks["word_is_gauge_band"]:
            problems.append({"check": "bias_word_is_the_gauge_band", "word": item["bias"]["word"],
                             "expected": verdict(gauge)})
        if problems:
            anomalies[symbol] = problems
        symbols[symbol] = {
            **{key: item[key] for key in ("source", "captured_at", "data_last_updated", "utc_time",
                                          "bias", "cards", "subrows", "volatility", "targets", "score_history")},
            "leaderboard": listed,
            "leaderboard_window": ({"first_rank": window["offset_px"] // row_px,
                                    "symbols": [entry["symbol"] for entry in window["items"]],
                                    "selected": [entry["symbol"] for entry in window["items"] if entry["selected"]]}
                                   if window else None),
            "checks": checks,
        }

    def count(name: str) -> int:
        return sum(1 for row in symbols.values() if row["checks"][name])

    return {
        "contract": "edgefinder-forex-scorecard-reference/v2",
        "captured_window": f"{parsed[0]['captured_at']}..{parsed[-1]['captured_at'][11:]}",
        "capture_count": len(files),
        "unique_symbols": len(symbols),
        "duplicates": duplicates,
        "card_keys": list(CARD_KEYS),
        "card_titles": {key: title for title, key in CARDS.items()},
        "gauge_ranges": GAUGE_RANGES,
        "verdict_bands": {
            "Very Bullish": "score >= 7", "Bullish": "4 <= score <= 6", "Neutral": "-3 <= score <= 3",
            "Bearish": "-6 <= score <= -4", "Very Bearish": "score <= -7",
        },
        "note": (
            "Golden snapshot of the 22/10/2026 Forex Scorecard, read by widget geometry. Values are "
            "the reference's own prints (the vendor's model), not the clone's. Every card prints its "
            "word and its gauge; the EdgeFinder Bias gauge is the six-card total; the Symbol list "
            "prints each pair's EdgeFinder Score. The six cards are the six group sums of the Top "
            "Setups row of the same pair (Technical = trend + seasonality, COT, Crowd, Growth, Jobs, "
            "Inflation)."
        ),
        "leaderboard": {"order": order, "scores": board, "row_px": row_px},
        "leaderboard_captures_present": len(present),
        "leaderboard_captures_absent": absent,
        "leaderboard_divergences": divergences,
        "identities": {
            "pairs": len(symbols),
            "six_cards_sum_to_gauge": count("sum_equals_gauge"),
            "gauge_equals_leaderboard": count("gauge_equals_leaderboard"),
            "six_cards_equal_leaderboard": count("sum_equals_leaderboard"),
            "bias_word_is_gauge_band": count("word_is_gauge_band"),
        },
        "symbols": symbols,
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
        (OUT / "forex_scorecard.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"forex scorecard  {OUT.relative_to(ROOT)}/forex_scorecard.json")
    identities = payload["identities"]
    print(f"captures         {payload['capture_count']} · unique pairs {payload['unique_symbols']}"
          f" · duplicates {len(payload['duplicates'])}")
    print(f"leaderboard      {len(payload['leaderboard']['order'])} pairs"
          f" · open in {payload['leaderboard_captures_present']}/{payload['capture_count']} exports"
          f" · divergences {len(payload['leaderboard_divergences'])}")
    print(f"identities       six cards = gauge {identities['six_cards_sum_to_gauge']}/{identities['pairs']}"
          f" · gauge = list {identities['gauge_equals_leaderboard']}/{identities['pairs']}"
          f" · six cards = list {identities['six_cards_equal_leaderboard']}/{identities['pairs']}"
          f" · word = band {identities['bias_word_is_gauge_band']}/{identities['pairs']}")
    print(f"anomalies        {', '.join(f'{k}: {[p['check'] for p in v]}' for k, v in payload['anomalies'].items()) or 'none'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
