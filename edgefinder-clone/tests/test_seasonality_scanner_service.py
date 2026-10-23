"""The Seasonality service: captured pages + a computed, labelled overlay.

The reference numbers must survive unchanged; the overlay must be honest about
what it can and cannot compute.  Tests never depend on the checked-out store:
the "no sample" path patches ``daily_sample`` away, and the live path installs a
deterministic series, so the suite passes with or without ``data/store``.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from api import main, seasonality_scanner_service as service


def _monthly_closes(start_year: int = 2022, years: int = 4, step: float = 1.01):
    rows = []
    value = 100.0
    for year in range(start_year, start_year + years):
        for month in range(1, 13):
            rows.append((datetime(year, month, 26, tzinfo=timezone.utc), value))
            value *= step
    return rows


def _daily_closes(start: datetime, days: int, step: float = 1.001):
    rows = []
    value = 100.0
    for index in range(days):
        rows.append((start + timedelta(days=index), value))
        value *= step
    return rows


@pytest.fixture
def sample(monkeypatch):
    def install(rows):
        monkeypatch.setattr(
            service.history_store, "daily_sample",
            lambda symbol, min_rows=30: {"rows": rows, "source": "test"},
        )
    return install


def test_the_index_lists_both_pages_with_their_capture():
    index = service.index()
    assert index["count"] == 2
    slugs = [page["slug"] for page in index["pages"]]
    assert slugs == ["monthly-seasonality", "annual-seasonality"]
    monthly, annual = index["pages"]
    assert monthly["title"] == "Monthly Seasonality"
    assert monthly["rows"] == 12
    assert annual["header"] == "Full Year Seasonality"
    assert annual["rows"] == 52
    assert index["captured_at"].startswith("2026-10-21T23:01:3")
    for page in index["pages"]:
        assert page["asset"]["value"] == "SPX500"


def test_the_monthly_page_keeps_the_printed_values_and_declares_the_missing_sample(monkeypatch):
    monkeypatch.setattr(service.history_store, "daily_sample", lambda symbol, min_rows=60: None)
    page = service.get_page("monthly-seasonality")
    assert page["status"] == "reference"
    assert page["live"]["monthly"]["status"] == "missing"
    assert "no stored daily sample for US500 (printed as SPX500)" in page["live"]["monthly"]["reason"]
    assert page["store_note"] == "Store: no stored daily sample for US500 (printed as SPX500)."
    assert len(page["monthly"]["rows"]) == 12
    assert page["monthly"]["rows"][0]["ten_year_avg"] == "1.41%"
    assert page["monthly"]["rows"][10]["this_year"] == "null"
    assert page["reconciliation"]["monthly"]["counts"] == {"missing": 12}
    assert page["reconciliation"]["weekly"]["counts"] == {"missing": 52}
    # Every month is present in the overlay view, with the capture intact.
    assert [row["month"] for row in page["monthly_live"]][:3] == ["January", "February", "March"]
    assert all(row["live_avg_pct"] is None for row in page["monthly_live"])


def test_the_annual_page_serves_two_fifty_two_week_curves(monkeypatch):
    monkeypatch.setattr(service.history_store, "daily_sample", lambda symbol, min_rows=60: None)
    page = service.get_page("annual-seasonality")
    assert page["status"] == "reference"
    assert len(page["weekly_change"]["rows"]) == 52
    assert len(page["weekly_cumulative"]["rows"]) == 52
    assert page["weekly_change"]["rows"][1]["value"] == "0.55%"
    assert page["weekly_cumulative"]["rows"][1]["value"] == "0.71%"
    assert page["reconciliation"]["weekly_change"]["counts"] == {"missing": 52}
    assert page["reconciliation"]["weekly_cumulative"]["counts"] == {"missing": 52}
    assert "no annual or monthly aggregate" in page["series_note"]


def test_the_printed_spx500_is_read_from_the_symbol_the_store_keeps(monkeypatch):
    resolved = service.resolve_symbol("SPX500")
    assert resolved == {
        "printed_symbol": "SPX500", "symbol": "US500", "alias_of": "SPX500",
        "provenance": "proxy SPY for S&P 500 (SPY tracks the index)", "is_proxy": True,
    }
    asked: list[str] = []

    def record(symbol, min_rows=60):
        asked.append(symbol)
        return {"rows": _monthly_closes(2022, 4), "source": "test"}

    monkeypatch.setattr(service.history_store, "daily_sample", record)
    page = service.get_page("monthly-seasonality")
    # The overlay asks the store for the resolved symbol, never the printed one.
    assert set(asked) == {"US500"}
    assert page["live"]["symbol"] == "US500"
    assert page["store_note"].startswith("Store: US500 (printed as SPX500)")
    assert page["store_note"].endswith("· window 2016–2025 (10 completed years; 4 usable).")


def test_a_monthly_sample_is_averaged_and_compared(sample):
    sample(_monthly_closes())
    over = service.monthly_from_sample("SPX500")
    assert over["status"] == "live"
    assert over["years"] == 4
    assert over["window"] == {"start": 2016, "end": 2025, "years": 10}
    assert over["store"] == {
        "symbol": "SPX500", "source": "test", "bars": 48,
        "first": "2022-01-26", "last": "2025-12-26",
    }
    assert over["rows"][0] == {"month": "January", "avg_pct": 1.0, "samples": 3}
    assert over["rows"][1]["avg_pct"] == 1.0

    page = service.get_page("monthly-seasonality")
    assert page["status"] == "partial"
    assert page["reconciliation"]["monthly"]["counts"] == {"differs": 12}
    # The capture itself is never rewritten by the overlay.
    assert page["monthly"]["rows"][0]["ten_year_avg"] == "1.41%"
    assert page["monthly_live"][0]["live_avg_pct"] == 1.0
    assert page["monthly_live"][0]["status"] == "differs"
    assert page["monthly_live"][0]["expected_years"] == 10
    # The store starts in 2022, so the months with a short window are named.
    assert "January: 3 of 10" in page["coverage_note"]
    assert "4 of 10" in page["coverage_note"]
    assert page["coverage_note"].startswith("The store begins on 2022-01-26")


def test_the_average_uses_completed_years_only(sample):
    rows = _monthly_closes(start_year=2016, years=11)  # 2016 → 2026
    rows.append((datetime(2026, 12, 31, tzinfo=timezone.utc), 10_000.0))
    sample(rows)
    # The in-progress 2026 year is the printed "This year" column, not an
    # average input: a 2026 shock must not move the ten-year mean.
    page = service.get_page("monthly-seasonality")
    assert page["live"]["monthly"]["window"] == {"start": 2016, "end": 2025, "years": 10}
    december = page["monthly_live"][11]
    assert december["live_avg_pct"] == 1.0
    assert december["live_years"] == 10
    assert service.monthly_from_sample("US500", last_year=2025)["rows"][11]["avg_pct"] == 1.0


def test_the_comparison_tolerance_is_half_a_printed_unit():
    assert service._compare(1.41, 1.406) == "match"
    assert service._compare(1.41, 1.405) == "match"
    assert service._compare(1.41, 1.40) == "differs"
    assert service._compare(None, 1.0) == "printed-null"
    assert service._compare(-0.11, None) == "missing"


def test_a_window_that_starts_mid_year_names_the_short_months(sample):
    rows = [(datetime(2016, 6, 30, tzinfo=timezone.utc), 100.0)]
    value = 100.0
    for year in range(2017, 2026):
        for month in range(1, 13):
            value *= 1.01
            rows.append((datetime(year, month, 26, tzinfo=timezone.utc), value))
    sample(rows)
    over = service.monthly_from_sample("US500")
    assert over["status"] == "live"
    # January needs a December close (none before 2016-06), June needs May 2016.
    assert over["rows"][0]["samples"] == 8
    assert over["rows"][5]["samples"] == 9
    assert over["rows"][6]["samples"] == 9  # no July 2016 bar in this series
    note = service.get_page("monthly-seasonality")["coverage_note"]
    assert "2016-06-30" in note and "January: 8 of 10" in note and "9 of 10" in note


def test_a_sample_shorter_than_three_years_is_not_compared(sample):
    sample(_monthly_closes(years=2))
    over = service.monthly_from_sample("SPX500")
    assert over["status"] == "missing"
    assert "2 year(s)" in over["reason"]
    assert "inside 2014–2023" in over["reason"]
    assert over["window"] == {"start": 2014, "end": 2023, "years": 10}
    assert service.get_page("monthly-seasonality")["status"] == "reference"


def test_the_weekly_overlay_pairs_by_iso_week(sample):
    sample(_daily_closes(datetime(2022, 1, 3, tzinfo=timezone.utc), 365 * 4))
    over = service.weekly_from_sample("SPX500")
    assert over["status"] == "live"
    assert len(over["rows"]) == 52
    assert all(row["change_pct"] is not None for row in over["rows"])
    assert over["rows"][0]["cumulative_pct"] is not None

    page = service.get_page("annual-seasonality")
    assert page["status"] == "partial"
    assert page["reconciliation"]["weekly_change"]["counts"].get("differs") == 52


def test_an_unknown_slug_is_a_key_error_not_an_empty_page():
    with pytest.raises(KeyError):
        service.get_page("nope")


def test_the_endpoints_serve_both_pages_and_404_the_unknown_one():
    client = TestClient(main.app)
    index = client.get("/api/seasonality-scanner")
    assert index.status_code == 200
    assert index.json()["count"] == 2
    monthly = client.get("/api/seasonality-scanner/monthly-seasonality")
    assert monthly.status_code == 200
    assert monthly.json()["slug"] == "monthly-seasonality"
    annual = client.get("/api/seasonality-scanner/annual-seasonality")
    assert annual.status_code == 200
    missing = client.get("/api/seasonality-scanner/nope")
    assert missing.status_code == 404
    assert "monthly-seasonality" in missing.json()["detail"]
