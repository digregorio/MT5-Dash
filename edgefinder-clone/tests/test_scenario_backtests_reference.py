"""The Scenario Backtests matrix: captured rows frozen, live rows declared.

The captured export publishes 18 rows of the S&P 500 matrix; the service must
reproduce those printed values byte for byte beside the computed row, must never
invent a printed value for a row the export does not render, and must classify
each row.  Tests never depend on the checked-out store: a deterministic series
is installed, and the store-backed measurement is asserted only when the deep
store exists.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from api import scenario_backtests_service as service

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_PATH = ROOT / "fixtures" / "scenario_backtests_reference" / "sp500.json"
# The gate tests the versioned snapshot the suite actually reads (conftest
# freezes every store seam onto ``fixtures/``), not the live worker store.
STORE = ROOT / "fixtures" / "store_reference" / "scenario_bars" / "SPY.json"


def _fixture() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def _series(bars: int = 620) -> service.Series:
    """A deterministic provider-labelled series, long enough for every mirror."""
    start = datetime(2021, 1, 4)
    dates, closes = [], []
    value = 100.0
    for index in range(bars):
        dates.append((start + timedelta(days=index)).date().isoformat())
        value *= 0.985 if index % 11 == 0 else 1.0011
        closes.append(round(value, 2))
    return service.Series(symbol="SPY", dates=dates, closes=closes, source="Twelve Data (SPY)")


@pytest.fixture
def offline(monkeypatch: pytest.MonkeyPatch) -> service.Series:
    series = _series()
    monkeypatch.setattr(service, "deep_series", lambda symbol, before=None: series)
    monkeypatch.setattr(service, "vix_series", lambda before=None: None)
    monkeypatch.setattr(service, "release_events", lambda feed, before=None: None)
    return series


def _by_label(payload: dict) -> dict[str, dict]:
    return {row["scenario"]: row for row in payload["rows"]}


def test_the_fixture_freezes_the_printed_matrix() -> None:
    fixture = _fixture()
    assert fixture["source"] == "pages/Scenario Backtests.html"
    assert fixture["symbol"]["value"] == "S&P500"
    assert fixture["printed_headers"] == [
        "Scenario", "# Occurrences studied", "1 Day Avg Return", "1 Week Avg Return",
        "1 Month Avg Return", "6 Month Avg Return", "12 Month Avg Return",
    ]
    # The Looker export is virtualised: 18 visible rows, not the whole catalog.
    assert fixture["printed_rows"] == 18 == len(fixture["rows"])
    assert fixture["captured_at"] is None and "no capture stamp" in fixture["captured_at_note"]
    for row in fixture["rows"]:
        assert row["scenario"]
        assert isinstance(row["occurrences"], int) and row["occurrences"] > 0
        assert set(row["horizons"]) == {"1d", "1w", "1m", "6m", "12m"}
        assert all(isinstance(value, (int, float)) for value in row["horizons"].values())
        assert set(row["fills"]) == {"1d", "1w", "1m", "6m", "12m"}
        for key, fill in row["fills"].items():
            if fill is None:  # a transparent zero cell can omit the attribute
                continue
            assert fill["rgb"] in {"63,72,204", "239,98,97"}
            assert 0 <= fill["alpha"] <= 1
        assert row["horizons_printed"]["1d"].endswith("%")


def test_every_captured_row_is_served_verbatim(offline) -> None:
    fixture = _fixture()
    payload = service.get_scenario_backtests("US500")
    rows = _by_label(payload)

    capture = payload["capture"]
    assert capture is not None
    assert capture["file"] == fixture["source"]
    assert capture["symbol"] == fixture["symbol"]["value"]
    assert capture["printed_rows"] == fixture["printed_rows"]
    assert capture["printed_headers"] == fixture["printed_headers"]
    assert capture["captured_at"] is None and capture["captured_at_note"]

    for printed in fixture["rows"]:
        row = rows[printed["scenario"]]
        reference = row["reference"]
        assert reference is not None and reference["source"] == "capture"
        assert reference["occurrences"] == printed["occurrences"]
        assert reference["horizons"] == printed["horizons"]
        assert reference["printed_occurrences"] == printed["occurrences_printed"]
        assert reference["printed_horizons"] == printed["horizons_printed"]


def test_the_printed_row_order_is_the_catalog_order(offline) -> None:
    fixture = _fixture()
    payload = service.get_scenario_backtests("US500")
    served = [row["scenario"] for row in payload["rows"]
              if (row.get("reference") or {}).get("source") == "capture"]
    assert served == [row["scenario"] for row in fixture["rows"]]


def test_rows_the_export_does_not_print_are_never_invented(offline) -> None:
    payload = service.get_scenario_backtests("US500")
    not_printed = [row for row in payload["rows"] if row["reference_status"] == "not-printed"]
    # The export prints the first 18 rows; of the 16 below the fold, nine need a
    # source that fixture mode does not have (AAII, Fed, NFP, CPI and VIX +20),
    # so the remaining seven are the computable rows with no printed counterpart.
    assert len(not_printed) == 7
    for row in not_printed:
        assert row["reference"] is None
        assert "reference_delta_occurrences" not in row
        assert row["occurrences"] is not None  # computed, just not compared
    assert payload["parity"]["compared"] == 13  # five captured VIX rows have no source offline
    assert payload["parity"]["not_printed"] == 7


def test_a_missing_source_is_never_a_zero(offline) -> None:
    payload = service.get_scenario_backtests("US500")
    aaii = [row for row in payload["rows"] if row["key"].startswith("aaii_")]
    assert len(aaii) == 2
    for row in aaii:
        assert row["status"] == "missing"
        assert row["occurrences"] is None
        assert set(row["horizons"].values()) == {None}
        assert row["reference"] is None and row["reference_status"] == "unavailable"


def test_every_compared_row_states_why_it_diverges(offline) -> None:
    payload = service.get_scenario_backtests("US500")
    captured = [row for row in payload["rows"] if (row.get("reference") or {}).get("source") == "capture"]
    assert captured
    for row in captured:
        if row["reference_status"] == "differs":
            assert row["divergence_note"], row["key"]
        if row["reference_status"] == "match":
            assert row["reference_matches"] is True
            if row["reference_status"] == "unavailable":
                assert row["reference_delta_occurrences"] is None
            else:
                assert row["reference_delta_occurrences"] is not None


def test_without_the_capture_every_row_is_not_printed(offline, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service, "_load_capture", lambda: None)
    payload = service.get_scenario_backtests("US500")
    assert payload["capture"] is None
    assert payload["parity"]["compared"] == 0
    assert payload["parity"]["not_printed"] == 20  # 34 catalog rows minus offline no-source rows
    assert all(row["reference"] is None for row in payload["rows"])
    assert {row["reference_status"] for row in payload["rows"]} <= {"not-printed", "unavailable"}


@pytest.mark.skipif(not STORE.exists(), reason="the deep scenario store is not present in this checkout")
def test_the_store_measurement_against_the_capture() -> None:
    """The measurement recorded in docs/PARITY_REGISTER.md (REF-57).

    Five rows reproduce the printed occurrence count exactly — the negative
    12-month rows, the three-down-day streak and the -10% VIX drop — which is
    what pins the 252-session lookback, the forward-window rule and the SPY
    series.  No row reproduces all five averages exactly because the capture's
    last session is not the store's.
    """
    payload = service.get_scenario_backtests("US500")
    assert payload["capture"] is not None
    parity = payload["parity"]
    assert parity["compared"] == 18
    assert parity["matched"] == 0
    assert parity["occurrences_matched"] == 5
    assert parity["occurrence_matched_rows"] == [
        "VIX Drops 10% or More in 1 day",
        "3 Consecutive Down Days on the S&P 500",
        "Last 12 months return < -10%",
        "Last 12 months return < -15%",
        "Last 12 months return < -20%",
    ]
    rows = _by_label(payload)
    assert rows["Last 12 months return < -10%"]["occurrences"] == 478
    assert rows["Last 12 months return < -15%"]["occurrences"] == 341
    assert rows["Last 12 months return < -20%"]["occurrences"] == 244
    assert rows["3 Consecutive Down Days on the S&P 500"]["occurrences"] == 392
    assert rows["VIX Drops 10% or More in 1 day"]["occurrences"] == 248
