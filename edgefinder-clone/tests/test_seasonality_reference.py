"""Audit of the two Seasonality Scanners snapshots (captured 21/10/2026).

Both pages publish their numbers: the monthly table is DOM text and every chart
carries an accessibility ``<table>``.  These tests lock the decoded fixtures —
row counts, printed labels and the values printed for the first, last and
not-yet-happened months — so a re-extraction that drops a row, shifts the weekly
pairing or "cleans up" a printed ``null`` fails here instead of on screen.

The monthly export has two quirks this file exists for: its weekly series is
labelled "Weekly Performance" but carries the cumulative curve, and its table
headers do not describe the values they hold (both recorded as D-30).
"""
from __future__ import annotations

import json
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "seasonality_reference"
PAGES = Path(__file__).resolve().parents[1] / "pages" / "Seasonility Scanners"


def _fixture(slug: str) -> dict:
    return json.loads((FIXTURES / f"{slug}.json").read_text(encoding="utf-8"))


def test_both_reference_pages_have_one_fixture_and_a_live_snapshot():
    slugs = {path.stem for path in FIXTURES.glob("*.json")}
    assert slugs == {"monthly-seasonality", "annual-seasonality"}
    for slug in slugs:
        payload = _fixture(slug)
        assert payload["section"] == "Seasonality Scanners"
        assert payload["title"], slug
        assert (Path(__file__).resolve().parents[1] / payload["source"]).exists(), slug
        assert payload["captured_at"].startswith("2026-10-21T23:0"), slug
        assert payload["asset"] == {"label": payload["asset"]["label"], "value": "SPX500", "count": 1}


def test_the_monthly_table_is_the_twelve_printed_rows():
    monthly = _fixture("monthly-seasonality")["monthly"]
    assert monthly["pagination"] == "1 - 12 / 12"
    assert len(monthly["rows"]) == 12
    assert [row["month"] for row in monthly["rows"]] == [
        "January", "February", "March", "April", "May", "June",
        "July", "August", "September", "October", "November", "December",
    ]
    assert monthly["rows"][0] == {
        "index": 1, "month": "January", "this_year": "1.37%", "this_year_pct": 1.37,
        "ten_year_avg": "1.41%", "ten_year_avg_pct": 1.41,
        "five_year_avg": "0.82%", "five_year_avg_pct": 0.82,
    }
    assert monthly["rows"][9]["this_year"] == "0.51%"
    # The current year has not reached November/December; the export prints
    # the literal word ``null`` and the fixture keeps it.
    assert monthly["rows"][10]["this_year"] == "null"
    assert monthly["rows"][10]["this_year_pct"] is None
    assert monthly["rows"][11]["ten_year_avg"] == "-0.11%"


def test_the_monthly_printed_headers_are_kept_verbatim():
    """The headers do not describe their values (D-30) — they are not renamed."""
    headers = _fixture("monthly-seasonality")["monthly"]["printed_headers"]
    assert headers == [
        "", "Month",
        "This year difference between month average",
        "difference between month averages",
        "Last five years difference between month average",
    ]


def test_the_monthly_weekly_curve_is_the_cumulative_one():
    weekly = _fixture("monthly-seasonality")["weekly"]
    assert weekly["label"] == "10 Year Avg (Weekly Performance)"
    assert len(weekly["rows"]) == 52
    assert weekly["rows"][0]["value"] == "0.16%"
    # 0.71% is the cumulative week 2; the week-over-week value is 0.55%
    # (printed on the annual page's first chart).
    assert weekly["rows"][1]["value"] == "0.71%"
    assert weekly["rows"][-1]["value"] == "12.67%"
    assert weekly["rows"][-1]["ytd_close"] is None


def test_the_annual_page_prints_two_weekly_curves_and_no_annual_aggregate():
    payload = _fixture("annual-seasonality")
    assert payload["header"] == "Full Year Seasonality"
    assert payload["asset"]["label"] == "Asset"
    change = payload["weekly_change"]
    cumulative = payload["weekly_cumulative"]
    assert (change["label"], cumulative["label"]) == (
        "10 Year Avg (Weekly Performance)", "10 Year Avg Performance")
    assert len(change["rows"]) == len(cumulative["rows"]) == 52
    assert change["rows"][0]["value"] == cumulative["rows"][0]["value"] == "0.16%"
    assert change["rows"][1]["value"] == "0.55%"
    assert cumulative["rows"][1]["value"] == "0.71%"
    assert change["rows"][-1]["value"] == "+0%"
    assert cumulative["rows"][-1]["value"] == "12.67%"
    # No monthly table and no year-over-year rows are invented for the page.
    assert "monthly" not in payload


def test_the_ytd_price_path_stops_where_the_export_stops():
    for slug, key in (("monthly-seasonality", "weekly"), ("annual-seasonality", "weekly_change")):
        rows = _fixture(slug)[key]["rows"]
        printed = [row for row in rows if row["ytd_close"]]
        assert len(printed) == 43, slug
        assert printed[0]["ytd_close"] == "6,858.47"
        assert printed[-1]["ytd_close"] == "7,723.95"
        assert rows[0]["ytd_number"] == 6858.47


def test_the_freshness_table_and_the_printed_update_stamp_are_captured():
    payload = _fixture("monthly-seasonality")
    assert payload["data_updated"] == "10/21/2026 11:01:40 PM"
    assert payload["freshness"] == {
        "columns": ["Metric", "Time since last update"],
        "rows": [["US GDP growth QoQ", "9 H, 01 min. ago"],
                 ["Seasonality scanners", "10 H, 30 min. ago"]],
    }
    assert _fixture("annual-seasonality")["data_updated"] == "10/21/2026 11:00:30 PM"
