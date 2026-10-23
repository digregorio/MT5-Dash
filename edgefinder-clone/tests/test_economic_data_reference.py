"""Audit of the 25 Economic Data snapshots (captured 21/10/2026).

Each reference page prints its headline table (columns and values) as text; the
rest is chart SVG with no readable numbers.  These tests lock the decoded
fixtures — row counts, dates, labels and the cross-section — so a re-extraction
that silently drops a row, shifts a date axis or picks the wrong table fails
here instead of on screen.

ADP is the regression this file exists for: its snapshot reuses the NFP date
axis (Jan 10 vs ADP's Jan 8 release), so it must stay ``store``/undated instead
of carrying the neighbouring chart's dates.
"""
from __future__ import annotations

import json
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "economic_data_reference"

SECTIONS = {
    "Economic Growth Data": {
        "balance-of-trade", "consumer-confidence", "gdp-growth", "gdp-growth-forecast",
        "manufacturing-pmi", "retail-sales", "services-pmi",
    },
    "Inflation Data": {"cpi", "pce", "ppi"},
    "Labor Market Data": {"adp", "job-openings", "nfp", "unemployment-claims",
                          "unemployment-rate", "wage-growth"},
    "Interest Rates Data": {"interest-rate-projections", "interest-rates", "yield-curve"},
    "US Housing Data": {"global-housing-prices", "house-price-index",
                        "housing-inventory", "mortgage-applications"},
    "Market Spreads": {"btc-gold-ratio", "credit-spreads"},
}


def _fixture(slug: str) -> dict:
    return json.loads((FIXTURES / f"{slug}.json").read_text(encoding="utf-8"))


def test_every_reference_page_has_one_fixture_in_the_right_section():
    slugs = {path.stem for path in FIXTURES.glob("*.json")}
    assert slugs == set().union(*SECTIONS.values())
    assert len(slugs) == 25
    for section, members in SECTIONS.items():
        for slug in members:
            payload = _fixture(slug)
            assert payload["section"] == section, (slug, payload["section"])
            assert payload["title"], slug
            assert payload["source_page"].endswith(".html"), slug
            assert payload["snapshot"], slug


def test_nfp_keeps_the_twenty_releases_and_its_first_and_last_print():
    table = _fixture("nfp")["table"]
    assert table["dated"] is True
    assert len(table["rows"]) == 20
    assert table["rows"][0] == {
        "date": "Jan 10, 2025", "values": ["256k", "164k", "307k"]}
    assert table["rows"][-1] == {"date": "Oct 2, 2026", "values": ["29k", "89k"]}
    assert table["columns"] == ["Actual", "Forecast", "Revisions"]


def test_cpi_prints_its_target_column_for_the_unpublished_month():
    table = _fixture("cpi")["table"]
    assert len(table["rows"]) == 23
    assert table["rows"][0]["date"] == "Jan 2025"
    assert table["rows"][0]["values"] == ["2.9%", "2.9%", "0.02"]
    # The last axis month (Nov 2026) is still unpublished: only the target
    # prints, so a naive "last row" headline would show no actual/forecast.
    assert table["rows"][-1] == {"date": "Nov 2026", "values": ["0.02"]}


def test_adp_is_store_backed_because_its_axis_belongs_to_the_nfp_chart():
    payload = _fixture("adp")
    assert payload["kind"] == "store"
    assert payload["table"]["dated"] is False
    assert all(row["date"] is None for row in payload["table"]["rows"])
    assert len(payload["table"]["rows"]) == 22
    assert payload["table"]["rows"][0]["values"] == ["122K", "139k", "176k"]
    assert payload["table"]["rows"][-1]["values"] == ["90K", "73k"]


def test_the_printing_row_counts_match_the_snapshots():
    assert {slug: len(_fixture(slug)["table"]["rows"]) for slug in (
        "retail-sales", "manufacturing-pmi", "services-pmi", "interest-rates",
        "job-openings", "unemployment-claims", "house-price-index",
        "housing-inventory", "mortgage-applications", "wage-growth",
    )} == {
        "retail-sales": 19, "manufacturing-pmi": 13, "services-pmi": 13,
        "interest-rates": 33, "job-openings": 20, "unemployment-claims": 26,
        "house-price-index": 30, "housing-inventory": 31,
        "mortgage-applications": 111, "wage-growth": 32,
    }


def test_the_two_exports_without_a_usable_axis_stay_undated():
    for slug in ("wage-growth", "mortgage-applications"):
        table = _fixture(slug)["table"]
        assert table["dated"] is False, slug
        assert all(row["date"] is None for row in table["rows"]), slug


def test_the_housing_cross_section_is_the_ten_currency_table():
    cross = _fixture("global-housing-prices")["cross_section"]
    assert cross["columns"] == ["Currency", "Q-O-Q", "1 Year", "5 Years", "10 Years", "15 Years"]
    assert len(cross["rows"]) == 10
    # The snapshot prints its own codes (CHY, GER), not ISO currency codes.
    assert [row["label"] for row in cross["rows"]] == [
        "AUD", "CAD", "CHF", "CHY", "GBP", "GER", "JPY", "NZD", "USD", "ZAR"]
    assert cross["rows"][-1]["values"] == ["1.2%", "1.16%", "-7.47%", "-11.18%", "-9.98%"]


def test_the_three_drawing_only_pages_carry_their_decoded_svg_values():
    """REF-30/33/47 (D-26): the drawing is data once decoded.

    These pages print no values as text and their accessibility tables are
    empty skeletons.  The bars and lines are decoded from the chart SVG and
    locked below; the method notes and the gap declaration stay on the page.
    """
    for slug in ("balance-of-trade", "gdp-growth-forecast", "interest-rate-projections"):
        payload = _fixture(slug)
        assert payload["kind"] == "svg", slug
        assert payload["table"] is None and payload["cross_section"] is None, slug
        assert payload["svg_charts"], slug
        assert payload["notes"], slug


def test_the_gdp_growth_forecast_bars_are_the_five_printed_quarters():
    bars = _fixture("gdp-growth-forecast")["svg_charts"][0]
    assert bars["kind"] == "bar" and bars["unit"] == "%"
    assert bars["y_ticks"][0] == "2.8%" and bars["y_ticks"][-1] == "1.8%"
    assert bars["categories"] == ["Q3, 2026", "Q4, 2026", "Q1, 2027", "Q2, 2027", "Q3, 2027"]
    assert [(series["name"], series["values"]) for series in bars["series"]] == [
        ("USD", [2.2, 2.0, 2.2, 2.4, 2.8])]


def test_the_balance_of_trade_bars_decode_below_zero():
    bars = _fixture("balance-of-trade")["svg_charts"][0]
    assert bars["kind"] == "bar" and bars["unit"] == ""
    assert bars["categories"] == ["Q3, 2026", "Q4, 2026", "Q1, 2027", "Q2, 2027", "Q3, 2027"]
    values = bars["series"][0]["values"]
    # The plan's ≈ −104 a −115 anchored zero at the tick label's baseline; the
    # bars' own tops sit on the label *centre* (y=46 vs 45.5 — the REF-09/D-52
    # anchor), which reads the series about 1.4 units lower.  The anchor is
    # settled by the Interest Rate Projections lines below, which only land on
    # exact cents from the label centre, never from the baseline.
    assert values == [-105.38, -108.84, -108.84, -115.99, -114.91]
    assert all(value < -100 for value in values)


def test_the_interest_rate_projections_agree_across_the_three_charts():
    """20 bars + 8 lines (the plan's count): four currencies over five quarters,
    drawn as bars and twice as lines — all three views must agree."""
    charts = _fixture("interest-rate-projections")["svg_charts"]
    assert [chart["kind"] for chart in charts] == ["bar", "line", "line"]
    quarters = ["Q3, 2026", "Q4, 2026", "Q1, 2027", "Q2, 2027", "Q3, 2027"]
    assert charts[0]["categories"] == charts[1]["categories"] == quarters
    # The wide line chart clips its last x label in the export ("Q3,…").
    assert charts[2]["categories"] == [*quarters[:-1], "Q3,…"]
    exact = {
        "USD": [4.0, 4.25, 4.25, 4.25, 4.25],
        "GBP": [3.75, 4.0, 4.25, 4.25, 4.25],
        "EUR": [2.65, 2.9, 3.15, 3.15, 3.15],
        "JPY": [1.25, 1.25, 1.5, 1.5, 1.75],
    }
    # Each chart maps its own palette (the legends print in different orders),
    # so the colour↔name pairing is locked per chart, not per page.
    assert [(series["name"], series["color"]) for series in charts[2]["series"]] == [
        ("USD", "#1976d2"), ("GBP", "#b71c1c"), ("EUR", "#ffb300"), ("JPY", "#388e3c")]
    assert [(series["name"], series["color"]) for series in charts[1]["series"]] == [
        ("EUR", "#1976d2"), ("GBP", "#b71c1c"), ("JPY", "#ffb300"), ("USD", "#388e3c")]
    for chart in charts[1:]:
        assert {series["name"]: series["values"] for series in chart["series"]} == exact, chart["chart"]
    # The bars are the same series drawn on whole pixels (one pixel is 0.0081 %
    # in the 0.0–4.5 % scale), so they trail the exact line values by ≤ 1 px.
    drawn = {series["name"]: series["values"] for series in charts[0]["series"]}
    assert set(drawn) == set(exact)
    for name, values in exact.items():
        for bar, line in zip(drawn[name], values):
            assert abs(bar - line) <= 0.011, (name, bar, line)


def test_the_three_published_charts_carry_their_accessibility_tables():
    """REF-48/53/54 (D-26): the chart's own table is the page's data.

    These pages print no visible table; the export publishes the plotted
    points in each chart's accessibility table, extracted here in full.
    """
    for slug in ("yield-curve", "btc-gold-ratio", "credit-spreads"):
        payload = _fixture(slug)
        assert payload["kind"] == "chart", slug
        assert payload["table"] is not None and payload["chart_tables"], slug
        # BTC/GOLD prints only its chart and window, with no method text.
        assert payload["notes"] or slug == "btc-gold-ratio", slug


def test_the_yield_curve_table_is_the_published_daily_spread():
    payload = _fixture("yield-curve")
    table = payload["table"]
    assert table["columns"] == ["Not inverted", "Inversion", "Inversion"]
    assert table["dated"] is False and table["window"] is None
    assert len(table["rows"]) == 9205
    # One spread value on one side of zero plus the baseline flag per row.
    assert sum(1 for row in table["rows"] for cell in row["values"] if cell.strip()) == 18_424
    assert table["rows"][0]["values"] == ["0.11%", "", "0"]
    assert table["rows"][-1]["values"] == ["0.86%", "", "0"]
    # The export also carries a second (zoomed) view of the same series.
    views = payload["chart_tables"]
    assert [(view["columns"], len(view["rows"])) for view in views] == [
        (["Not inverted", "Inversion", "Inversion"], 9205),
        (["Not inverted", "Inversion", "Inversion"], 1921),
    ]
    # The rows carry no dates of their own; the axis prints the 53 labels that
    # date the span (from Jan 2, 1990).
    assert len(payload["axis_labels"]) == 53
    assert payload["axis_labels"][0] == "Jan 2, 1990"


def test_the_credit_spreads_tables_are_the_published_series():
    payload = _fixture("credit-spreads")
    table = payload["table"]
    assert table["columns"] == ["HYG Close", "HYG 20d MA", "TLT Close", "TLT 20d MA"]
    assert table["dated"] is False
    assert len(table["rows"]) == 252
    assert sum(1 for row in table["rows"] for cell in row["values"] if cell.strip()) == 969
    assert table["rows"][0]["values"] == ["80.76", "", "92", ""]
    assert table["rows"][-1]["values"] == ["76.83", "77.22", "80.13", "78.57"]
    # The second chart publishes its ratio average as its own table.
    ratio = payload["chart_tables"][1]
    assert ratio["columns"] == ["MovingAverage1"]
    assert len(ratio["rows"]) == 365 and ratio["filled_cells"] == 365
    assert ratio["rows"][0] == ["0.88"] and ratio["rows"][-1] == ["0.98"]


def test_the_btc_gold_ratio_rows_are_dated_by_the_printed_window():
    payload = _fixture("btc-gold-ratio")
    table = payload["table"]
    assert table["window"] == "Jul 1, 2026 - Oct 21, 2026"
    assert table["dated"] is True
    assert len(table["rows"]) == 113
    assert table["rows"][0]["date"] == "2026-07-01"
    assert table["rows"][-1]["date"] == "2026-10-21"
    values = [row["values"][0] for row in table["rows"]]
    assert values[:3] == ["162.89", "164.4", "164.73"]
    assert sum(1 for value in values if value.strip()) == 110
    assert values[-3:] == ["", "", ""]  # the window's last three days print no value


def test_the_five_coming_soon_pages_are_flagged_not_dropped():
    placeholders = {slug for slug in SECTIONS["Economic Growth Data"] | SECTIONS["Labor Market Data"]
                    if _fixture(slug)["placeholder"]}
    assert placeholders == {"manufacturing-pmi", "services-pmi", "adp",
                            "job-openings", "unemployment-rate"}
    # A placeholder still ships the data it does print (no page is empty).
    assert _fixture("manufacturing-pmi")["table"]["rows"]
    assert _fixture("unemployment-rate")["store_key"] == "Unemployment Rate %"
