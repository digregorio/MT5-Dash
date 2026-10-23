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


def test_the_six_chart_only_pages_carry_their_own_method_notes():
    for slug in ("balance-of-trade", "gdp-growth-forecast", "interest-rate-projections",
                 "yield-curve", "btc-gold-ratio", "credit-spreads"):
        payload = _fixture(slug)
        assert payload["kind"] == "notes", slug
        assert payload["table"] is None and payload["cross_section"] is None, slug
        # BTC/GOLD prints only its chart and window, with no method text.
        assert payload["notes"] or slug == "btc-gold-ratio", slug


def test_the_five_coming_soon_pages_are_flagged_not_dropped():
    placeholders = {slug for slug in SECTIONS["Economic Growth Data"] | SECTIONS["Labor Market Data"]
                    if _fixture(slug)["placeholder"]}
    assert placeholders == {"manufacturing-pmi", "services-pmi", "adp",
                            "job-openings", "unemployment-rate"}
    # A placeholder still ships the data it does print (no page is empty).
    assert _fixture("manufacturing-pmi")["table"]["rows"]
    assert _fixture("unemployment-rate")["store_key"] == "Unemployment Rate %"
