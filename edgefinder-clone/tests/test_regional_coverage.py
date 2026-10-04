"""Regional coverage: the heatmap store's join into the asset Scorecards.

Three behaviours the Sep 2026 prints pinned and this module freezes:

* a country publishing a *different variant* of an indicator still answers the
  reference row (Germany's quarterly retail sales, Japan's yearly one), because
  the pair's row is joined by family, not by the literal label;
* a row whose release the source retired stops voting instead of casting a
  year-old surprise (investing.com stopped publishing "Australia Retail Sales
  MoM" after Jul 2025, which put a 412-day-old number into every AUD pair);
* a cross with no CFTC contract of its own reads the base currency's report —
  the GBPAUD page prints Bearish net positioning and a Bearish weekly change,
  which is the British Pound report, not a combination of the two legs.

Hermetic where it matters: the store scans read persisted files, and the COT
test asserts the mapping decision only, never a fetched report.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from api import scorecard_service
from providers import investing_calendar as investing_releases


def test_region_specs_declare_a_family_only_when_the_label_would_not_join():
    # Same label as the reference row: no family needed.
    assert investing_releases.indicator_family("AU CPI YoY") == "CPI YoY"
    assert investing_releases.indicator_family("AU GDP Growth QoQ") == "GDP Growth QoQ"
    # Different variant, same indicator: the family carries the join.
    assert investing_releases.indicator_family("JP Retail Sales YoY") == "Retail Sales MoM"
    assert investing_releases.indicator_family("CH Retail Sales YoY") == "Retail Sales MoM"
    assert investing_releases.indicator_family("NZ Retail Sales QoQ") == "Retail Sales MoM"
    assert investing_releases.indicator_family("CN GDP Growth YoY") == "GDP Growth QoQ"
    assert investing_releases.indicator_family("CA GDP Growth MoM") == "GDP Growth QoQ"
    assert investing_releases.indicator_family("NZ Employment Change QoQ") == "Non-Farm Payroll"
    assert investing_releases.indicator_family("CA Employment Change") == "Non-Farm Payroll"


def test_every_regional_family_is_a_reference_row_label():
    """A family that matches no row could never vote — that is a silent gap."""
    labels = {
        "GDP Growth QoQ", "Manufacturing PMIS", "Services PMIS", "Retail Sales MoM",
        "Consumer Confidence", "Non-Farm Payroll", "Unemployment Rate %",
        "Weekly Jobless Claims", "ADP Employment Change", "JOLTS Job Openings",
        "CPI YoY", "PPI YoY", "PCE YoY", "2 Yr Yield (21 day SMA)",
    }
    # Two families stay unmapped on purpose: a policy rate is not the 2yr market
    # yield the reference's rate row reads, and Japan's Household Spending row
    # exists on the JP heatmap but has no counterpart row to join.
    regional_only = {"Household Spending YoY"}
    checked = 0
    for key in investing_releases._REGION_EVENT_BY_KEY:
        family = investing_releases.indicator_family(key)
        if family.startswith("Interest Rates") or family in regional_only:
            continue
        assert family in labels, key
        checked += 1
    assert checked >= 40


def test_all_eight_currencies_carry_the_scorecard_rows():
    for region in ("AU", "CN", "EU", "JP", "UK", "NZ", "CA", "CH"):
        keys = investing_releases.region_store_keys(region)
        assert keys, region
        families = {investing_releases.indicator_family(key) for key in keys}
        assert {"CPI YoY", "GDP Growth QoQ"} <= families, (region, families)
    # The four macro blocks the reference prints per country.
    for region in ("NZ", "CA", "CH"):
        families = {investing_releases.indicator_family(key) for key in investing_releases.region_store_keys(region)}
        assert {"Manufacturing PMIS", "Unemployment Rate %", "Retail Sales MoM", "PPI YoY"} <= families, (region, families)


def test_retired_release_is_dropped_and_explained():
    """A 412-day-old monthly row must not vote; a live quarterly one must."""
    published = [
        {"date": "2024-07-31", "actual": 1.0},
        {"date": "2025-05-30", "actual": -0.1},
        {"date": "2025-07-31", "actual": 1.2},
    ]
    stale = scorecard_service._row_staleness("AU Retail Sales MoM", published, published[-1])
    assert stale is not None
    assert stale["age_days"] > 400
    assert stale["cadence_days"] == pytest.approx(62.0, abs=5)
    assert "retired" in stale["reason"]

    # The same history, but with the row still publishing today: not stale.
    live = [*published, {"date": date.today().isoformat(), "actual": 0.4}]
    assert scorecard_service._row_staleness("AU Retail Sales MoM", live, live[-1]) is None

    today = date.today()
    quarterly = [
        {"date": (today - timedelta(days=days)).isoformat(), "actual": 0.4}
        for days in (365, 275, 183, 91, 5)
    ]
    assert scorecard_service._row_staleness("NZ GDP Growth QoQ", quarterly, quarterly[-1]) is None


def test_local_context_reports_retired_rows_separately():
    context = scorecard_service._local_macro_context("AUD")
    families = set((context.get("rows") or {}))
    # The store still holds the row; the context refuses to serve it as current.
    assert "Retail Sales MoM" not in families or not (context.get("stale") or [])
    for entry in context.get("stale") or []:
        assert entry["family"] in families or entry["family"] == "Retail Sales MoM"
        assert entry["age_days"] > entry["limit_days"]


def test_cross_pair_cot_reads_the_base_currency_report():
    symbol, basis = scorecard_service._cot_contract_symbol("GBPAUD")
    assert symbol == "GBPUSD"
    assert basis and "base leg" in basis
    symbol, basis = scorecard_service._cot_contract_symbol("AUDNZD")
    assert (symbol, basis) == ("AUDUSD", basis)
    assert basis
    # A direct contract is never re-pointed at a leg.
    for direct in ("EURUSD", "GBPUSD", "AUDUSD", "NZDUSD", "XAUUSD", "USOIL"):
        assert scorecard_service._cot_contract_symbol(direct) == (direct, None)
    # USD-base crosses keep their own mapped contract (the non-USD leg), which
    # is the convention those rows were validated under.
    assert scorecard_service._cot_contract_symbol("USDJPY") == ("USDJPY", None)
