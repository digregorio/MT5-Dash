"""Technical Scanners — the two captured cross-sectional pages.

The reference group has two pages:

* **Momentum Heatmap** — a 24×7 matrix of instruments against the recent
  volatility bucket, the average 1-day move over seven sessions and the state of
  the 20/50/100/200-day SMAs.  The export publishes every cell, including the
  conditional fill of the state columns.
* **Volatility Heatmap** — a bar chart of ``7 day avg volatility / 90 day avg
  volatility`` over 50 instruments, sorted ascending on a 0–160% axis, with a
  75–125% "normal" band.  The bars carry no text: the values live in the chart's
  accessibility table and only 25 bars keep a visible label.

``scripts/extract_technical_scanners_reference.py`` freezes both captures.  This
module serves the printed page unchanged and adds a live overlay computed from
the stored daily bars:

* momentum — the average absolute close-to-close move over the last seven
  sessions and the four SMA states (close above/below the mean).  The reference's
  own average-move measure is not published, so the overlay is labeled and the
  comparison is reported cell by cell; its SMA rule does reproduce (18–20 of 23
  states on the stored sample);
* volatility — the same ratio computed from mean absolute close-to-close
  returns.  The reference's exact volatility measure is not published either, so
  the live ratios are shown beside the printed ones with the rank correlation
  measured, never tuned.

The reference also prints its row-label header as "Recent volatility" (the asset
column) — kept verbatim and explained, not silently renamed in the capture.
"""
from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from statistics import correlation, fmean
from typing import Any

from data import history as history_store

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "technical_scanners_reference"

SMA_WINDOWS = (20, 50, 100, 200)
AVG_MOVE_SESSIONS = 7
VOL_SHORT = 7
VOL_LONG = 90
MIN_ROWS = 220

# The chart labels are display names from the reference.  Currency indices are
# the same series as their pair on this feed (the exported rows are identical),
# so both display names resolve to the stored pair.
DISPLAY_SYMBOLS = {
    "NZ-DOLLAR": "NZDUSD",
    "AU-DOLLAR": "AUDUSD",
    "EURO": "EURUSD",
    "GB-POUND": "GBPUSD",
    "CA-DOLLAR": "USDCAD",
    "CH-FRANC": "USDCHF",
    "DAX": "GER40",
    "DOW": "US30",
    "SPX500": "US500",
    "BITCOIN": "BTCUSD",
    "SILVER": "XAGUSD",
    "NIKKEI": "JPN225",
    "NASDAQ": "NAS100",
    "US10T": None,  # a FRED yield series, not an instrument in the daily store
}

MAX_AVG_MOVE_DELTA = 0.005  # the export prints two decimals; half a unit is a match
MAX_RATIO_DELTA = 0.5  # percentage points on the printed 0–160 scale


def _load(slug: str) -> dict[str, Any]:
    path = FIXTURES / f"{slug}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _resolve(asset: str) -> str | None:
    """Stored series for a printed display name (identity when it is a symbol)."""
    if asset in DISPLAY_SYMBOLS:
        return DISPLAY_SYMBOLS[asset]
    return asset if asset.isupper() and len(asset) <= 8 else asset


def _sample(symbol: str | None, before: date | None = None) -> dict[str, Any] | None:
    if not symbol:
        return None
    sample = history_store.daily_sample(symbol, min_rows=MIN_ROWS, before=before)
    if sample is None or len(sample["rows"]) < MIN_ROWS:
        return None
    return sample


def _capture_date(captured_at: str) -> date:
    """The session the capture describes: the last one closed before its date."""
    return datetime.fromisoformat(captured_at).date()


def _closes(sample: dict[str, Any]) -> tuple[list[str], list[float]]:
    dates = [row[0].date().isoformat() for row in sample["rows"]]
    closes = [float(row[1]) for row in sample["rows"]]
    return dates, closes


def _sma_state(closes: list[float], window: int) -> str | None:
    if len(closes) < window:
        return None
    average = fmean(closes[-window:])
    if closes[-1] > average:
        return "Bullish"
    if closes[-1] < average:
        return "Bearish"
    return "Neutral"


def _avg_move(closes: list[float]) -> float | None:
    if len(closes) < AVG_MOVE_SESSIONS + 1:
        return None
    window = closes[-(AVG_MOVE_SESSIONS + 1):]
    return round(fmean(abs(window[index] / window[index - 1] - 1)
                       for index in range(1, len(window))) * 100, 3)


def _live_momentum(asset: str, before: date | None = None) -> dict[str, Any] | None:
    symbol = _resolve(asset)
    sample = _sample(symbol, before)
    if sample is None:
        return None
    dates, closes = _closes(sample)
    return {
        "symbol": symbol,
        "sample_end": dates[-1],
        "avg_move_pct": _avg_move(closes),
        "sma": {str(window): _sma_state(closes, window) for window in SMA_WINDOWS},
    }


def _momentum_row(row: dict[str, Any], before: date | None = None) -> dict[str, Any]:
    live = _live_momentum(row["asset"], before)
    cells: dict[str, str] = {}
    if live is None:
        for key in ("avg_move", "20", "50", "100", "200"):
            cells[key] = "missing"
    else:
        printed_move = row.get("avg_move_pct")
        live_move = live.get("avg_move_pct")
        cells["avg_move"] = (
            "match" if printed_move is not None and live_move is not None
            and abs(live_move - printed_move) <= MAX_AVG_MOVE_DELTA else "differs")
        for window in SMA_WINDOWS:
            key = str(window)
            cells[key] = "match" if live["sma"].get(key) == row["sma"].get(key) else "differs"

    compared = [status for status in cells.values() if status != "missing"]
    status = "missing" if live is None else ("match" if all(s == "match" for s in compared) else "differs")
    return {
        "asset": row["asset"],
        "symbol": _resolve(row["asset"]),
        "volatility": row["volatility"],
        "avg_move": row["avg_move"],
        "avg_move_pct": row.get("avg_move_pct"),
        "sma": row["sma"],
        "fills": row.get("fills", {}),
        "live": live,
        "cells": cells,
        "reference_status": status,
    }


def momentum_heatmap() -> dict[str, Any]:
    """The printed momentum matrix plus its live, cell-by-cell overlay."""
    capture = _load("momentum-heatmap")
    # Pin the overlay to the session the print describes. When the worker
    # appends a later bar, the comparison must not move on its own.
    before = _capture_date(capture["captured_at"])
    rows = [_momentum_row(row, before) for row in capture["rows"]]

    sma_parity = {}
    for window in SMA_WINDOWS:
        key = str(window)
        compared = [row for row in rows if row["cells"][key] != "missing"]
        sma_parity[key] = {
            "compared": len(compared),
            "matched": sum(1 for row in compared if row["cells"][key] == "match"),
        }
    move_compared = [row for row in rows if row["cells"]["avg_move"] != "missing"]
    cells_compared = sum(1 for row in rows for status in row["cells"].values() if status != "missing")
    cells_matched = sum(1 for row in rows for status in row["cells"].values() if status == "match")

    return {
        "title": capture["title"],
        "header": capture.get("header", ""),
        "source": capture["source"],
        "captured_at": capture["captured_at"],
        "printed_headers": capture["printed_headers"],
        "header_note": capture.get("header_note", ""),
        "columns": capture["columns"],
        "state_colors": capture.get("state_colors", {}),
        "rows": rows,
        "parity": {
            "rows": len(rows),
            "compared": sum(1 for row in rows if row["live"] is not None),
            "missing": sum(1 for row in rows if row["live"] is None),
            "avg_move": {
                "compared": len(move_compared),
                "matched": sum(1 for row in move_compared if row["cells"]["avg_move"] == "match"),
            },
            "sma": sma_parity,
            "cells_compared": cells_compared,
            "cells_matched": cells_matched,
        },
        "methodology_note": (
            "The printed matrix is the capture, unchanged. The live overlay reads the stored daily closes: "
            "the average 1-day move is the mean absolute close-to-close change over the last seven sessions, "
            "and each SMA state is Bullish when the close is above the mean, Bearish when below and Neutral "
            "when equal. The reference's own average-move measure is not published, so those cells are labeled "
            "and compared — never tuned to agree."
        ),
        "limitations": [
            "The reference does not publish its 'Recent volatility' bucket rule; the printed Low/Normal/High is shown and not recomputed.",
            "The reference's 'Avg 1d move (7 days)' is not a plain close-to-close mean on the same feed (0 of 23 cells agree); the live number is shown beside it.",
            "The overlay is pinned to the last session closed before the 22/10 03:18 capture; an SMA state can flip on one session, so a row with a single disagreeing window is still labeled differs.",
            "US10T is the 10-year yield (a FRED series), not an instrument in the daily store, so its row is live-missing.",
        ],
    }


def _spearman(left: list[float], right: list[float]) -> float | None:
    if len(left) < 3:
        return None

    def ranks(values: list[float]) -> list[float]:
        order = sorted(range(len(values)), key=lambda index: values[index])
        result = [0.0] * len(values)
        for position, index in enumerate(order):
            result[index] = float(position + 1)
        return result

    try:
        return round(correlation(ranks(left), ranks(right)), 3)
    except (ValueError, ZeroDivisionError):
        return None


def _live_ratio(symbol: str | None, before: date | None = None) -> dict[str, Any] | None:
    sample = _sample(symbol, before)
    if sample is None:
        return None
    dates, closes = _closes(sample)
    if len(closes) < VOL_LONG + 1:
        return None
    moves = [abs(closes[index] / closes[index - 1] - 1) for index in range(1, len(closes))]
    short = fmean(moves[-VOL_SHORT:])
    long = fmean(moves[-VOL_LONG:])
    return {
        "symbol": symbol,
        "sample_end": dates[-1],
        "ratio_pct": round(short / long * 100, 2) if long else None,
        "short_avg_pct": round(short * 100, 3),
        "long_avg_pct": round(long * 100, 3),
        "ratio": short / long if long else None,
    }


# "Recent realized volatility" band of the Forex Scorecard, decoded from its 29
# captures (22/10/2026): the band is the 7-day ÷ 90-day average daily move —
# High above 1.05, Low below 0.95, Normal between. All 29 printed words are
# consistent with those cut-offs once the two-decimal rounding of the printed
# moves is allowed for (tests/test_forex_scorecard_reference.py); the exact
# cut-offs inside (1.00, 1.09) and (0.92, 1.00) are not recoverable from the prints.
VOL_BAND_HIGH = 1.05
VOL_BAND_LOW = 0.95


def realized_volatility(symbol: str | None, before: date | None = None) -> dict[str, Any]:
    """One instrument's 7-day/90-day average daily move — the Volatility Heatmap's
    own computation, served per symbol so the Forex Scorecard prints the same
    numbers the heatmap ratio is made of (one formula, one daily store)."""
    live = _live_ratio(symbol, before)
    if live is None or live.get("ratio") is None:
        return {"symbol": symbol, "status": "missing", "band": None, "avg_move_7d_pct": None,
                "avg_move_90d_pct": None, "ratio_pct": None, "seven_day_above": None,
                "reason": f"fewer than {MIN_ROWS} stored daily closes for {symbol}"}
    ratio = live["ratio"]
    band = "High" if ratio > VOL_BAND_HIGH else "Low" if ratio < VOL_BAND_LOW else "Normal"
    return {
        "symbol": symbol,
        "status": "live",
        "sample_end": live["sample_end"],
        "avg_move_7d_pct": round(live["short_avg_pct"], 2),
        "avg_move_90d_pct": round(live["long_avg_pct"], 2),
        "ratio_pct": live["ratio_pct"],
        "band": band,
        "seven_day_above": live["short_avg_pct"] > live["long_avg_pct"],
        "method": (
            f"Mean absolute close-to-close move over the last {VOL_SHORT} and {VOL_LONG} stored daily "
            f"closes (the Volatility Heatmap's ratio); band High above {VOL_BAND_HIGH:.2f}×, Low below "
            f"{VOL_BAND_LOW:.2f}×, Normal between."
        ),
    }


def volatility_heatmap() -> dict[str, Any]:
    """The printed volatility chart plus the live ratio for its labelled bars."""
    capture = _load("volatility-heatmap")
    before = _capture_date(capture["captured_at"])
    bars = []
    printed_values = []
    live_values = []
    for bar in capture["bars"]:
        live = _live_ratio(_resolve(bar["label"]), before) if bar.get("label") else None
        delta = (
            round(live["ratio_pct"] - bar["value"], 2)
            if live and live.get("ratio_pct") is not None else None)
        status = "not-labelled" if not bar.get("label") else (
            "missing" if live is None or delta is None else
            ("match" if abs(delta) <= MAX_RATIO_DELTA else "differs"))
        if bar.get("label") and live and live.get("ratio_pct") is not None:
            printed_values.append(float(bar["value"]))
            live_values.append(float(live["ratio_pct"]))
        bars.append({
            "index": bar["index"],
            "value": bar["value"],
            "label": bar.get("label"),
            "symbol": _resolve(bar["label"]) if bar.get("label") else None,
            "live": live,
            "delta": delta,
            "status": status,
        })

    compared = [bar for bar in bars if bar["status"] in {"match", "differs", "missing"}]
    matched = [bar for bar in compared if bar["status"] == "match"]
    values = sorted(float(bar["value"]) for bar in bars)
    return {
        "title": capture["title"],
        "header": capture.get("header", ""),
        "source": capture["source"],
        "captured_at": capture["captured_at"],
        "series_label": capture["series_label"],
        "axis": capture["axis"],
        "thresholds": capture["thresholds"],
        "bars": bars,
        "parity": {
            "bars": len(bars),
            "labelled": capture["labelled"],
            "unlabelled": capture["unlabelled"],
            "compared": len(compared),
            "matched": len(matched),
            "missing": sum(1 for bar in compared if bar["status"] == "missing"),
            "rank_correlation": _spearman(printed_values, live_values),
        },
        "distribution": {
            "captured_min": values[0],
            "captured_median": round(values[len(values) // 2], 2),
            "captured_max": values[-1],
            "below_normal_band": sum(1 for value in values if value < capture["thresholds"]["normal_band"][0]),
            "inside_normal_band": sum(1 for value in values
                                      if capture["thresholds"]["normal_band"][0] <= value <= capture["thresholds"]["normal_band"][1]),
            "above_normal_band": sum(1 for value in values if value > capture["thresholds"]["normal_band"][1]),
        },
        "methodology_note": (
            "The bars and their labels are the capture, unchanged (the export prints 50 values and labels 25 "
            "of them). The live ratio is mean absolute close-to-close return over the last 7 sessions divided "
            "by the same mean over 90 sessions, computed on the stored daily closes. The reference's exact "
            "volatility measure and feed are not published, so the live ratio is shown beside the printed one "
            "and the rank correlation is reported instead of an invented per-bar match."
        ),
        "limitations": [
            "Only 25 of the 50 bars keep a visible label; the other 25 values are served without a symbol and never guessed.",
            "The reference's volatility measure is not a plain close-to-close mean on the same feed: only "
            f"{len(matched)} of {len(compared)} labelled bars match within {MAX_RATIO_DELTA} p.p. (rank "
            f"correlation {_spearman(printed_values, live_values)}). Its own Forex Scorecard prints a 7-day / "
            "90-day average daily move that agrees with this chart on 1 of the 12 shared pairs, so the vendor's "
            "two pages do not print one measure; the clone computes both with realized_volatility().",
            "The overlay is pinned to the last session closed before the 22/10 03:21 capture, so later bars never move the ratio.",
            "The live ratio is a reconstruction from stored closes, not the reference's proprietary calculation.",
        ],
    }
