"""Forex Scorecard — one pair's six comparison cards, read from its Top Setups row.

What the reference page is (``pages/Forex Scorecard``, 29 captures of 22/10/2026,
frozen by ``scripts/extract_forex_scorecard_reference.py`` and locked by
``tests/test_forex_scorecard_reference.py``):

* each card is a **group sum of the pair's Top Setups row** — Technical Signal
  = trend + seasonality, Institutional Activity = COT, Sentiment Bias = crowd,
  Eco Growth = GDP + mPMI + sPMI + retail sales + consumer confidence, Jobs =
  NFP + unemployment rate + claims + JOLTS + ADP, Inflation = CPI + PPI + PCE +
  rates. Against the 06:18 Top Setups capture the four weekly/release-driven
  groups are equal on 29/29 pairs (technical and crowd moved during the day,
  21/29 each) and 462/464 sub-row words are the sign of the matrix mark;
* the EdgeFinder Bias gauge is the six-card total (28/29 — AUDJPY prints 5 under
  cards summing to 8) and the Symbol list prints the same total per pair;
* a card word is the sign of its gauge (174/174); the bias word is the
  five-band verdict of the gauge (29/29);
* COT Net Positioning / Weekly Change are the base currency's own Latest COT
  Report row; "Retail sentiment" is the contrarian crowd word and "Crowd Bias"
  names the crowd's own side;
* "Recent realized volatility" is the 7-day ÷ 90-day average daily move;
* Target 1/2/3 print ``N/A`` while the bias is Neutral; the method behind the
  levels is not published, and the table sits at y 1078 of the 1600×900 page,
  which the report area clips (``.reportArea{overflow:hidden}``) — viewers of
  the reference never see it.

The clone composes the canvas from **one record**: the pair's row in the shared
Top Setups table (``scorecard_service.edgefinder_table``). The cards, the gauge,
the list, the score history and the Top Setups / Compact / Macro Only pages are
therefore the same numbers by construction; nothing here recomputes a mark.
"""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

from data import history as history_store
from providers.sentiment import crowd_wording

CARD_GROUPS: dict[str, tuple[str, ...]] = {
    "technical": ("trend", "seasonality"),
    "cot": ("cot",),
    "sentiment": ("crowd",),
    "eco": ("gdp", "mpmi", "spmi", "retail", "cnsmr"),
    "jobs": ("nfp", "urate", "claims", "jolts", "adp"),
    "inflation": ("cpi", "ppi", "pce", "rates"),
}
CARD_TITLES = {
    "technical": "Technical Signal",
    "cot": "Institutional Activity (COT)",
    "sentiment": "Sentiment Bias",
    "eco": "Eco Growth Comparison",
    "jobs": "Jobs Market Comparison",
    "inflation": "Inflation Data Comparison",
}
# The lighthouse gauges' decoded half-ranges (min = −range, max = +range).
GAUGE_RANGES = {"technical": 4.1, "cot": 3.1, "sentiment": 2.1, "eco": 5.1,
                "jobs": 3.1, "inflation": 4.1, "bias": 18.1}
# Printed row label and the caption the reference stacks over it, per card.
SUBROW_LABELS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "technical": (("seasonality", "Seasonality", "Current month's 10yr seasonality"),
                  ("trend", "Trend reading", "4H/Daily Chart Trend")),
    "eco": (("gdp", "GDP", "GDP vs. forecast"), ("mpmi", "Manufacturing PMI", "ISM mPMI vs. forecast"),
            ("spmi", "Services PMI", "ISM sPMI vs. forecast"), ("retail", "Retail Sales", "Retail sales vs. forecast"),
            ("cnsmr", "Consumer Confid.", "Consumer Conf. vs forec.")),
    "jobs": (("nfp", "Employment change vs. forecast", "Employment change vs. forecast"),
             ("urate", "Unemployment rate vs. forecast", "Unemployment rate vs. forecast"),
             ("claims", "Weekly unemp. claims vs. forec.", "Weekly unemp. claims vs. forec."),
             ("jolts", "JOLTS vs. forecast", "JOLTS vs. forecast"),
             ("adp", "ADP vs. forecast", "ADP vs. forecast")),
    "inflation": (("cpi", "CPI YoY", "CPI YoY vs. forecast"), ("ppi", "PPI YoY", "PPI YoY vs. forecast"),
                  ("pce", "PCE YoY", "PCE YoY vs. forecast"), ("rates", "Interest Rates", "Interest rates")),
}
HISTORY_DAYS = 30
BANDS = {"reference_line": 0, "bearish": [-12, -5], "bullish": [5, 12]}

TARGETS_NOTE = (
    "The reference's Target 1/2/3 table sits at y 1078 of its 1600×900 page, which the report area "
    "clips, so its viewers never see it; its markup carries levels while the EdgeFinder Bias is "
    "directional (15/15 such pairs on 22/10) and N/A while it is Neutral (14/14). The method behind "
    "the levels is not published and is not a multiple of the pair's average daily move, so the "
    "clone does not draw the table and serves N/A on a Neutral bias and no level on a directional "
    "one — it never fills the slot with the Trade Ideas target, which is a different reading on the "
    "reference too."
)


def sign_word(mark: int | None) -> str | None:
    if mark is None:
        return None
    return "Bullish" if mark > 0 else "Bearish" if mark < 0 else "Neutral"


def card_tone(mark: int | None, span: float) -> str:
    """Gauge colour class of a card: the sign, or ``over`` past the gauge's maximum."""
    if mark is None:
        return "missing"
    if abs(mark) > span:
        return "over"
    return "bull" if mark > 0 else "bear" if mark < 0 else "neutral"


def bias_tone(verdict: str | None) -> str:
    if not verdict:
        return "missing"
    return "bull" if "Bullish" in verdict else "bear" if "Bearish" in verdict else "neutral"


def gauge_fraction(mark: int | None, span: float) -> float | None:
    """Fill of the 280° lighthouse arc: (v + span) / 2·span, clipped to [0, 1]."""
    if mark is None:
        return None
    return round(min(1.0, max(0.0, (mark + span) / (2 * span))), 4)


def _mark(row: dict[str, Any], key: str) -> int | None:
    value = ((row.get("cells") or {}).get(key) or {}).get("value")
    return value if isinstance(value, int) else None


def _group(row: dict[str, Any], columns: tuple[str, ...]) -> int | None:
    marks = [_mark(row, column) for column in columns]
    return sum(marks) if all(mark is not None for mark in marks) else None


def _cot_book(row: dict[str, Any], leg: str) -> dict[str, Any] | None:
    """The leg's own COT board row: the one stored on the row, else the live board."""
    stored = (((row.get("inputs") or {}).get("cot")) or {}).get(leg)
    if stored:
        return stored
    from api import scorecard_service

    currency = (((row.get("inputs") or {}).get("legs")) or {}).get(leg) or (
        row["symbol"][:3] if leg == "base" else row["symbol"][3:])
    return scorecard_service._cot_book_summary(scorecard_service._cot_board_map().get(currency))


def _book_words(book: dict[str, Any] | None) -> tuple[str | None, str | None]:
    if not book or book.get("long_pct") is None or book.get("short_pct") is None:
        return None, None
    net = float(book["long_pct"]) - float(book["short_pct"])
    change = book.get("net_pct_change")
    return (sign_word((net > 0) - (net < 0)),
            None if change is None else sign_word((float(change) > 0) - (float(change) < 0)))


def _subrows(row: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    cells = row.get("cells") or {}
    out: dict[str, list[dict[str, Any]]] = {}
    for card, labels in SUBROW_LABELS.items():
        out[card] = [{
            "key": key, "label": label, "caption": caption, "mark": _mark(row, key),
            "word": sign_word(_mark(row, key)) or "Neutral",
            "note": (cells.get(key) or {}).get("note"),
        } for key, label, caption in labels]

    base = _cot_book(row, "base")
    net_word, change_word = _book_words(base)
    base_name = (base or {}).get("symbol") or row["symbol"][:3]
    report = (base or {}).get("published_date") or (base or {}).get("report_date") or "—"
    out["cot"] = [
        {"key": "cot_net", "label": "COT Net Positioning", "word": net_word or "Neutral",
         "note": (f"{base_name} book on the {report} report: {base.get('long_pct')}% long / "
                  f"{base.get('short_pct')}% short — the Latest COT Report row of the base currency."
                  if base else "No CFTC book for the base currency.")},
        {"key": "cot_change", "label": "COT Weekly Change", "word": change_word or "Neutral",
         "note": (f"{base_name} long share moved {base.get('net_pct_change')} p.p. week over week "
                  f"(Latest COT Report, Net % Change)." if base else "No CFTC book for the base currency.")},
    ]

    crowd_mark = _mark(row, "crowd")
    crowd = (row.get("inputs") or {}).get("crowd") or {}
    if crowd.get("long_pct") is not None:
        book = f"{crowd.get('long_pct')}% long / {crowd.get('short_pct')}% short ({crowd.get('source')})"
    elif row.get("inputs") is None:
        book = "the book is not recorded on this table (persisted by an older worker)"
    else:
        book = "no retail book for this pair"
    out["sentiment"] = [
        {"key": "crowd", "label": "Retail sentiment", "word": sign_word(crowd_mark) or "Neutral",
         "mark": crowd_mark, "note": f"Contrarian signal of the retail book: {book}."},
        {"key": "crowd_bias", "label": "Crowd Bias",
         "text": crowd_wording(sign_word(crowd_mark)) if crowd_mark is not None else None,
         "note": f"The crowd's own side: {book}."},
    ]
    return out


def leaderboard(table: dict[str, Any]) -> list[dict[str, Any]]:
    """The Symbol list: every FX row of the same table, in the table's own order."""
    return [{"symbol": row["symbol"], "score": row.get("score"), "bias": row.get("bias")}
            for row in table["rows"] if row.get("asset_class") == "forex"]


def _day_of(stamp: Any) -> date:
    if isinstance(stamp, datetime):
        return stamp.astimezone(UTC).date() if stamp.tzinfo else stamp.date()
    if isinstance(stamp, str) and stamp:
        try:
            return _day_of(datetime.fromisoformat(stamp.replace("Z", "+00:00")))
        except ValueError:
            pass
    return datetime.now(UTC).date()


def score_history(symbol: str, today: date | None = None, days: int = HISTORY_DAYS) -> list[dict[str, Any]]:
    """The 30 sessions before ``today``: one slot per UTC day, the stored score or None.

    The reference plots the 30 days before its capture day (22/09…21/10 on the
    22/10 page) while the gauge carries the current score, so the current day
    is not a bar. Each slot is the last snapshot the worker stored that day (the
    Top Setups score of the moment); a day without one stays empty — never
    interpolated, carried forward or backfilled.
    """
    from api.enrichment_service import daily_reference_scores

    today = today or datetime.now(UTC).date()
    stored = {point["date"]: point for point in daily_reference_scores(
        history_store.read_score_history(symbol, limit=days * 8))}
    slots = []
    for offset in range(days, 0, -1):
        day = (today - timedelta(days=offset)).isoformat()
        point = stored.get(day)
        slots.append({"date": day, "score": point["score"] if point else None,
                      "calculated_at": point["calculated_at"] if point else None})
    return slots


def fx_scorecard(symbol: str, table: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """The whole Forex Scorecard canvas of one pair (None outside the FX rows)."""
    from api import scorecard_service, technical_scanners_service

    table = table if table is not None else scorecard_service.edgefinder_table()
    row = scorecard_service.edgefinder_row(symbol, table)
    if row is None or row.get("asset_class") != "forex":
        return None
    cards = {}
    for key, columns in CARD_GROUPS.items():
        mark = _group(row, columns)
        span = GAUGE_RANGES[key]
        cards[key] = {
            "title": CARD_TITLES[key], "mark": mark, "word": sign_word(mark) or "No data",
            "columns": list(columns), "gauge_range": span, "gauge_fraction": gauge_fraction(mark, span),
            "tone": card_tone(mark, span),
        }
    total = row.get("score")
    verdict = row.get("bias")
    six = [card["mark"] for card in cards.values()]
    computed_at = table.get("computed_at")
    stamp = computed_at.isoformat() if isinstance(computed_at, datetime) else computed_at
    history = score_history(row["symbol"], _day_of(computed_at))
    return {
        "symbol": row["symbol"],
        "source": "Top Setups table (/api/top-setups) — the same row the Top Setups, Compact and Macro Only pages print",
        "computed_at": stamp,
        "stale": bool(table.get("stale")),
        "status": row.get("status"),
        "bias": {"total": total, "word": verdict, "gauge_range": GAUGE_RANGES["bias"],
                 "gauge_fraction": gauge_fraction(total, GAUGE_RANGES["bias"]), "tone": bias_tone(verdict)},
        "cards": cards,
        "subrows": _subrows(row),
        "identity": {
            "six_card_sum": sum(six) if all(mark is not None for mark in six) else None,
            "total": total,
            "holds": all(mark is not None for mark in six) and sum(six) == total,
        },
        "leaderboard": leaderboard(table),
        "history": {"points": history, "days": HISTORY_DAYS, "bands": BANDS,
                    "stored": sum(1 for point in history if point["score"] is not None),
                    "basis": ("EdgeFinder score stored by the worker from this table (score_history "
                              "reference_score), the last snapshot of each of the 30 UTC days before "
                              "the table's day; days without a snapshot stay empty")},
        "volatility": technical_scanners_service.realized_volatility(row["symbol"]),
        "targets": ({"status": "neutral", "levels": ["N/A", "N/A", "N/A"], "note": TARGETS_NOTE}
                    if verdict == "Neutral" else
                    {"status": "not_reproduced", "levels": None, "note": TARGETS_NOTE}),
        "inputs": row.get("inputs"),
        "method_note": (
            "Every card is a group sum of the pair's Top Setups row; the EdgeFinder Bias is that row's "
            "score and its five-band verdict; the Symbol list is the same table's FX rows. Sub-rows are "
            "the sign of each mark, the base currency's Latest COT Report row and the contrarian crowd. "
            "Volatility is the Volatility Heatmap's 7-day/90-day average move for this symbol."
        ),
    }


def edgefinder_summary(row: dict[str, Any] | None) -> dict[str, Any] | None:
    """The row as the Asset Scorecard prints it (Total = Technical + Sentiment + ECO)."""
    if row is None:
        return None
    return {
        "symbol": row["symbol"],
        "display_name": row.get("display_name"),
        "score": row.get("score"),
        "bias": row.get("bias"),
        "technical_score": row.get("technical_score"),
        "sentiment_score": row.get("sentiment_score"),
        "eco_score": row.get("eco_score"),
        "growth_score": row.get("growth_score"),
        "inflation_score": row.get("inflation_score"),
        "jobs_score": row.get("jobs_score"),
        "cells": row.get("cells"),
        "inputs": row.get("inputs"),
        "status": row.get("status"),
    }
