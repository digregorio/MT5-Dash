"""One datum, one record — read the same way by every page that prints it.

``tests/test_data_centrality.py`` pins the *stores* (one daily series, an
archive that never repeats a date). This module pins the **readers**: a number
the user can see on two pages must come from one implementation, so the pages
cannot drift apart without a test failing.

Covered here:

* the scorecard's monthly-seasonality card vs the Monthly Seasonality page;
* the shared month-return arithmetic and its two declared bases;
* the COT board vs the Top Setups COT column (same CFTC print);
* the Top Setups Indicator's score line vs the table's Score column;
* the Data Updates Log's last session vs the canonical daily store.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from api import enrichment_service, others_service, seasonality_scanner_service
from api import cot_service, indicator_service
from data import history as history_store

UTC = timezone.utc
ROOT = Path(__file__).resolve().parents[1]
# The gates test the versioned snapshots the suite actually reads (conftest
# freezes every store seam onto ``fixtures/``), not the live worker store.
DAILY = ROOT / "fixtures" / "store_reference" / "daily_bars"
COT = ROOT / "fixtures" / "store_reference" / "cot_history"

needs_daily = pytest.mark.skipif(not DAILY.exists(), reason="the daily store is not present in this checkout")
needs_cot = pytest.mark.skipif(not COT.exists(), reason="the COT store is not present in this checkout")


# --- seasonality: one arithmetic, two measured bases -----------------------------


def test_the_month_arithmetic_uses_the_previous_month_end() -> None:
    rows = [
        (datetime(2025, 9, 29, tzinfo=UTC), 100.0),
        (datetime(2025, 9, 30, tzinfo=UTC), 101.0),
        (datetime(2025, 10, 1, tzinfo=UTC), 90.0),   # the open is irrelevant to month-end
        (datetime(2025, 10, 31, tzinfo=UTC), 111.1),
        (datetime(2025, 12, 30, tzinfo=UTC), 220.0),
        (datetime(2025, 12, 31, tzinfo=UTC), 222.2),  # November is missing: December is dropped
    ]
    returns = history_store.monthly_returns(rows)
    assert set(returns) == {(2025, 10)}
    assert returns[(2025, 10)] == pytest.approx(10.0)

    within = history_store.monthly_returns(rows, basis="within-month")
    assert within[(2025, 10)] == pytest.approx((111.1 / 90.0 - 1) * 100)
    assert (2025, 12) in within  # its own first/last close is enough for this basis


def test_an_unknown_month_basis_is_rejected() -> None:
    with pytest.raises(ValueError):
        history_store.monthly_returns([(datetime(2025, 10, 1, tzinfo=UTC), 1.0)], basis="daily")


@needs_daily
@pytest.mark.parametrize("symbol", ["US500", "XAUUSD", "EURUSD", "AAPL"])
def test_the_seasonality_card_matches_the_monthly_seasonality_page(symbol: str) -> None:
    """Twelve months, one average each: the card and the scanner cannot differ.

    Both surfaces are computed from the same stored bars with the same
    completed-year frame; before the shared implementation the card averaged
    *daily* returns and the scanner averaged month-ends, so every month read a
    different number on the two pages.
    """
    card = enrichment_service.get_seasonality(symbol)
    page = seasonality_scanner_service.monthly_from_sample(symbol)
    assert page["status"] == "live", page.get("reason")
    # The card prints short month names and the scanner page prints the
    # reference's full names; the datum is keyed by month, not by label.
    card_months = {row["month"][:3]: row for row in card["months"]}
    page_months = {row["month"][:3]: row for row in page["rows"]}
    assert set(card_months) == set(page_months)
    for month, row in card_months.items():
        assert row["avg_return_pct"] == page_months[month]["avg_pct"], month
        assert row["sample_size"] == page_months[month]["samples"], month
    # Both average the same completed-year frame, so the strongest month is
    # the same month on both pages.
    strongest = max(card_months, key=lambda key: card_months[key]["avg_return_pct"])
    assert card["strongest_month"]["month"][:3] == strongest
    assert card["years_used"] == max(row["samples"] for row in page["rows"])


# --- COT: the board and the setups card show the same CFTC print ------------------


@needs_cot
@pytest.mark.parametrize("asset,board_name", [("XAUUSD", "Gold"), ("EURUSD", "EUR"), ("NATGAS", "NATGAS")])
def test_the_cot_pages_and_the_setups_card_read_the_same_print(asset: str, board_name: str) -> None:
    card = enrichment_service.get_cot_history(asset, report_count=8)
    board = cot_service.get_cot_history(board_name, weeks=8)
    latest_card = (card.get("reports") or [{}])[0]
    latest_board = (board.get("points") or [{}])[-1]
    assert latest_card.get("report_date") == latest_board.get("date")
    assert latest_card.get("noncommercial_long") == latest_board.get("long_contracts")
    assert latest_card.get("noncommercial_short") == latest_board.get("short_contracts")
    assert latest_card.get("net_noncommercial") == latest_board.get("net_position")
    assert latest_card.get("open_interest") == latest_board.get("open_interest")


# --- score: the indicator plots the number the table prints ----------------------


def _bars(closes: list[float], start: date = date(2025, 11, 1)) -> list[dict]:
    return [
        {
            "date": (start + timedelta(days=index)).isoformat(),
            "open": close,
            "high": close + 1.0,
            "low": close - 1.0,
            "close": close,
            "volume": 1000.0,
        }
        for index, close in enumerate(closes)
    ]


def _install(monkeypatch: pytest.MonkeyPatch, bars: list[dict], scores: list[dict]) -> None:
    monkeypatch.setattr(history_store, "load_daily_bars", lambda symbol, limit=2600: bars)
    monkeypatch.setattr(history_store, "read_score_history", lambda symbol, limit=5000: scores)
    monkeypatch.setattr(history_store, "stored_daily_bar_state", lambda symbol: {"source": "provider"})


def test_the_indicator_plots_the_reference_score_the_table_prints(monkeypatch: pytest.MonkeyPatch) -> None:
    """A snapshot carries both models; the Top Setups chart must plot the table's.

    The table's Score is the reference model (sum of the eighteen marks); the
    composite ``edgefinder-v0`` score is stored beside it. Plotting the
    composite under the candle put two different "EdgeFinder Score" numbers on
    the same asset in the same page group.
    """
    bars = _bars([100.0 + index * 0.1 for index in range(300)])
    _install(monkeypatch, bars, [
        {"calculated_at": f"{bars[260]['date']}T10:00:00+00:00", "score": 2.5, "reference_score": 6},
        {"calculated_at": f"{bars[280]['date']}T10:00:00+00:00", "score": 1.2},  # pre-reference snapshot
    ])
    payload = indicator_service.get_indicator("XAUUSD", "1Y")
    assert payload["latest_score"] == 1.2
    assert payload["latest_bias"] == "Neutral"
    assert payload["score_source"] == "composite"
    series = {point["date"]: point for point in payload["score_series"]}
    assert series[bars[260]["date"]]["score"] == 6.0
    assert series[bars[260]["date"]]["score_source"] == "reference"
    assert series[bars[280]["date"]]["score"] == 1.2
    assert series[bars[280]["date"]]["score_source"] == "composite"
    # Flip markers read the same displayed series, not the composite behind it.
    assert payload["flips"] == [{
        "date": bars[280]["date"],
        "threshold": 4.0,
        "direction": "bearish",
        "previous_score": 6.0,
        "score": 1.2,
    }]


# --- last session: the updates log reads the canonical store ---------------------


def test_the_updates_log_reads_pcr_through_the_options_store(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        history_store, "load_pcr_series",
        lambda symbol, limit=750: [
            {"date": "2026-10-14"},
            {"date": "2026-10-20"},
            {"date": "2026-10-21"},
        ] if symbol == "GLD" else [],
    )
    assert others_service._last_pcr("GLD") == datetime(2026, 10, 21, tzinfo=UTC)
    assert others_service._last_pcr("GLD", before=date(2026, 10, 21)) == datetime(2026, 10, 20, tzinfo=UTC)


def test_the_updates_log_reads_the_canonical_daily_store(monkeypatch: pytest.MonkeyPatch) -> None:
    bars = [
        {"date": "2026-10-19", "close": 1.0},
        {"date": "2026-10-20", "close": 2.0},
        {"date": "2026-10-21", "close": 3.0},
    ]
    monkeypatch.setattr(history_store, "load_daily_bars", lambda symbol, limit=2600: bars)
    assert others_service._last_bar("XAUUSD") == datetime(2026, 10, 21, tzinfo=UTC)
    assert others_service._last_bar("XAUUSD", before=date(2026, 10, 21)) == datetime(2026, 10, 20, tzinfo=UTC)
