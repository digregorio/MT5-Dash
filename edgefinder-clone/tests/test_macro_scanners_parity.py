"""Parity with the original Macro Scanners pages, without the network.

The fixtures in ``fixtures/macro_scanner_reference`` are decoded from the five
snapshots in ``pages/Macro Scanners`` by
``scripts/extract_macro_scanner_reference.py``:

* ``eco_strength.json`` — the eight-currency levels, the 0-25 component scores,
  the long-term table (8 currencies, CHF on top at 139), the fundamental ranking and the 317-point
  score history.
* ``eco_surprise.json`` — the eleven gauges, the exact ranking percentages and
  the 28-day history.
* ``stock_surprise.json`` — the eight market gauges and the average.
* ``real_yield.json`` — the 49 monthly rows printed by the chart's accessible
  table.
* ``carry_trade.json`` — the twenty pair rows.

These tests re-derive the pages from those numbers and assert cell by cell, so a
failure means a *derivation* bug rather than "the source moved".  The known
source divergences (a release that is one revision behind, the reference's
duplicated Dec-2022 CPI) are asserted as such instead of being smoothed away.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from api import macro_scanners_service as service

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "macro_scanner_reference"


def _fixture(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


REFERENCE_STRENGTH = _fixture("eco_strength")
REFERENCE_SURPRISE = _fixture("eco_surprise")
REFERENCE_STOCK = _fixture("stock_surprise")
REFERENCE_REAL_YIELD = _fixture("real_yield")
REFERENCE_CARRY = _fixture("carry_trade")

AS_OF = "2026-10-21"


def _number(text: str) -> float:
    return float(str(text).replace("%", "").replace("+", ""))


def _reference_levels() -> dict[str, dict[str, dict]]:
    levels = {}
    for row in REFERENCE_STRENGTH["levels"]:
        levels[row["currency"]] = {
            "gdp": {"value": _number(row["gdp"]), "date": None, "key": "gdp"},
            "unemployment": {"value": _number(row["unemployment"]), "date": None, "key": "unemployment"},
            "interest_rate": {"value": _number(row["interest_rate"]), "date": None, "key": "interest_rate"},
            "cpi": {"value": _number(row["cpi"]), "date": None, "key": "cpi"},
        }
    return levels


# --- Eco Strength: the score formula -----------------------------------------

def test_the_reference_levels_reproduce_the_relative_strength_table():
    """0-25 min-max components: the 8×4 table is exact, not approximate."""
    rows = {row["currency"]: row for row in service._scored_rows(_reference_levels())}
    for reference in REFERENCE_STRENGTH["relative"]:
        row = rows[reference["currency"]]
        assert row["scores"] == {
            "gdp": reference["gdp_score"],
            "unemployment": reference["unemployment_score"],
            "interest_rate": reference["interest_rate_score"],
            "cpi": reference["cpi_score"],
        }, reference["currency"]
        assert row["total"] == reference["total"]
        assert row["bias"] == reference["bias"]


def test_the_bias_bands_are_the_reference_bands():
    assert service._bias(60) == "Bullish"
    assert service._bias(59) == "Neutral"
    assert service._bias(31) == "Neutral"
    assert service._bias(30) == "Bearish"


def test_the_fundamental_ranking_is_the_same_32_pair_set():
    rows = {row["currency"]: row for row in service._scored_rows(_reference_levels())}
    assert len(REFERENCE_STRENGTH["fundamental"]) == 20
    for reference in REFERENCE_STRENGTH["fundamental"]:
        key = {
            "GDP Growth QoQ": "gdp",
            "Unemployment Rate": "unemployment",
            "InterestRate": "interest_rate",
            "CPI YoY": "cpi",
        }[reference["indicator"]]
        assert rows[reference["currency"]]["scores"][key] == reference["score"], reference


def test_the_real_yield_of_the_table_is_rate_minus_cpi():
    for reference in REFERENCE_STRENGTH["levels"]:
        expected = round(_number(reference["interest_rate"]) - _number(reference["cpi"]), 2)
        assert _number(reference["real_yield"]) == pytest.approx(expected, abs=0.01)


def test_the_long_term_table_is_kept_as_a_labelled_capture():
    """It is not a monotonic function of the levels; the page must say so."""
    long_term = {row["currency"]: row for row in REFERENCE_STRENGTH["long_term"]}
    assert long_term["CHF"]["gdp"] > long_term["USD"]["gdp"]
    assert _number(next(row for row in REFERENCE_STRENGTH["levels"]
                        if row["currency"] == "CHF")["gdp"]) < _number(
        next(row for row in REFERENCE_STRENGTH["levels"]
             if row["currency"] == "USD")["gdp"])
    payload = service.eco_strength(as_of=AS_OF)
    assert payload["long_term_reference"]
    assert "capture" in payload["long_term_note"]


def test_each_row_carries_the_captured_counterpart_and_its_differences():
    """A revision is shown next to the live number, never silently overwritten."""
    payload = service.eco_strength(as_of=AS_OF)
    rows = {row["currency"]: row for row in payload["rows"]}
    reference = {row["currency"]: row for row in REFERENCE_STRENGTH["relative"]}
    for currency, row in rows.items():
        assert row["reference_total"] == reference[currency]["total"]
        assert row["reference_bias"] == reference[currency]["bias"]
        for indicator in ("gdp", "unemployment", "interest_rate", "cpi"):
            assert row["reference_levels"][indicator] == _number(reference[currency][indicator])
        assert row["reference_delta"] == row["total"] - reference[currency]["total"]

    # The 21/10 release refresh closed three of the six level divergences
    # D-17 measured (GBP unemployment and CPI, CAD CPI) and gave NZD its
    # first store reading, so these deltas are the post-refresh ones.
    assert payload["reconciliation"]["currencies_with_differences"] == ["CHF", "AUD", "NZD", "CAD"]
    assert rows["USD"]["level_divergences"] == [] and rows["USD"]["reference_delta"] == -1
    assert rows["CHF"]["reference_delta"] == -1
    assert rows["GBP"]["reference_delta"] == -2
    assert rows["AUD"]["reference_delta"] == -1
    assert rows["CAD"]["reference_delta"] == -9
    assert rows["NZD"]["reference_delta"] == 2
    assert {item["indicator"] for item in rows["CAD"]["level_divergences"]} == {"gdp"}
    assert {item["indicator"] for item in rows["NZD"]["level_divergences"]} == {"cpi"}
    assert "MoM" in payload["reconciliation"]["basis"]["CAD"]


def test_the_history_keeps_the_reference_points_and_appends_one_live_point():
    payload = service.eco_strength(as_of=AS_OF)
    dates = payload["history"]["dates"]
    assert dates == sorted(dates)
    assert dates[0] == "2025-11-27"
    assert dates[-1] == AS_OF
    assert len(payload["history"]["series"]) == 8
    assert all(len(values) == len(dates) for values in payload["history"]["series"].values())
    captured = {point["date"]: point["score"]
                for point in REFERENCE_STRENGTH["history"]["USD"]}
    assert payload["history"]["series"]["USD"][dates.index("2026-10-20")] == captured["2026-10-20"]
    live_total = next(row["total"] for row in payload["rows"] if row["currency"] == "USD")
    assert payload["history"]["series"]["USD"][-1] == live_total
    assert payload["coverage"]["live_points"] == 8


# --- Eco Surprise -------------------------------------------------------------

def test_the_reference_gauges_are_integer_fractions():
    """46.15 % is 6/13, 85.71 % is 6/7 … — that is how the gauge is computed."""
    for row in REFERENCE_SURPRISE["ranking"]:
        for denominator in range(1, 61):
            numerator = row["score"] * denominator / 100
            if abs(numerator - round(numerator)) < 0.005:
                break
        else:  # pragma: no cover - a percentage without a small fraction is a bug
            raise AssertionError(f"{row} is not a count share")
        assert abs(numerator - round(numerator)) < 0.005


def test_the_surprise_counts_exclude_only_the_weekly_claims():
    """The store sees 6 of 12 USD prints; the reference printed 6 of 13."""
    beats, total = service._surprise_counts("USD", date(2026, 10, 21), 30)
    assert (beats, total) == (6, 12)
    reference = next(row for row in REFERENCE_SURPRISE["ranking"] if row["currency"] == "USD")
    assert reference["score"] == pytest.approx(6 / 13 * 100, abs=0.005)


def test_a_currency_with_no_store_releases_falls_back_to_the_capture(monkeypatch):
    # The 21/10 regional sweep gave NZD its own store rows, so force the empty
    # window this test is about: a gauge whose store window holds nothing must
    # print the captured value, never a zero.
    original = service._surprise_counts

    def with_an_empty_window_for_nzd(currency, as_of, window_days):
        if currency == "NZD":
            return 0, 0
        return original(currency, as_of, window_days)

    monkeypatch.setattr(service, "_surprise_counts", with_an_empty_window_for_nzd)
    payload = service.eco_surprise(as_of=AS_OF)
    gauges = {gauge["label"]: gauge for gauge in payload["gauges"]}
    assert gauges["NZD"]["source"] == "reference"
    assert gauges["NZD"]["value"] == pytest.approx(57.14, abs=0.01)
    assert gauges["USD"]["source"] == "release store"
    assert gauges["USD"]["beats"] == 6
    assert gauges["USD"]["releases"] == 12


def test_the_average_is_the_mean_of_the_eight_majors():
    payload = service.eco_surprise(as_of=AS_OF)
    majors = [gauge for gauge in payload["gauges"] if gauge["label"] in
              ("USD", "GBP", "EUR", "AUD", "NZD", "CAD", "JPY", "CHF")]
    assert payload["average"]["value"] == round(sum(item["value"] for item in majors) / 8)


def test_the_ranking_has_the_reference_eleven_rows():
    """The reference ranks eleven rows: GER's gauge is not ranked, TRY is."""
    payload = service.eco_surprise(as_of=AS_OF)
    assert {row["label"] for row in payload["ranking"]} == {
        "GBP", "CHY", "EUR", "CHF", "CAD", "AUD", "NZD", "USD", "ZAR", "JPY", "TRY",
    }
    assert "GER" not in {row["label"] for row in payload["ranking"]}


def test_the_surprise_history_is_daily_and_scoped_to_the_eight_majors():
    payload = service.eco_surprise(as_of=AS_OF)
    dates = payload["history"]["dates"]
    assert len(dates) == 28
    assert dates[0] == "2026-09-24"
    assert dates[-1] == "2026-10-21"
    assert set(payload["history"]["series"]) == {"CHF", "GBP", "CAD", "EUR", "AUD", "USD", "NZD", "JPY"}
    assert all(len(values) == 28 for values in payload["history"]["series"].values())


# --- Stock Surprise -----------------------------------------------------------

def test_the_stock_meter_serves_the_eight_reference_gauges():
    payload = service.stock_surprise()
    assert [gauge["symbol"] for gauge in payload["gauges"]] == [
        "SPX500", "UK100", "DAX", "AU200", "NZX50", "TSX", "NIKKEI", "CH20",
    ]
    captured = {gauge["label"]: gauge["value"] for gauge in REFERENCE_STOCK["gauges"]}
    for gauge in payload["gauges"]:
        assert gauge["value"] == captured[gauge["symbol"]]
        assert gauge["source"] == "reference"
    assert payload["average"]["value"] == REFERENCE_STOCK["average"]["value"] == 49


# --- Real Yield History -------------------------------------------------------

def test_the_monthly_rates_match_the_reference_where_it_has_a_rate():
    payload = service.real_yield_history(as_of=AS_OF)
    got = {point["period"]: point for point in payload["points"]}
    for reference in REFERENCE_REAL_YIELD["points"]:
        if reference["interest_rate"] is None:
            continue
        assert got[reference["period"]]["interest_rate"] == reference["interest_rate"]


def test_the_cpi_is_keyed_by_release_month_and_matches_47_of_49_points():
    """The reference plots each print in the month it was published.

    Keying by its reference period (the old behaviour) shifts every month one
    later and drops the print after the Oct-2025 shutdown; that is asserted
    against the fixture here so it cannot regress.
    """
    reference = {point["period"]: point for point in REFERENCE_REAL_YIELD["points"]}
    got = {point["period"]: point for point in service.real_yield_history(as_of=AS_OF)["points"]}
    mismatched = [period for period in reference if reference[period]["cpi_yoy"] is not None
                  and got[period]["cpi_yoy"] != reference[period]["cpi_yoy"]]
    assert mismatched == ["2022-10", "2022-11"]
    assert got["2022-10"]["cpi_yoy"] == 8.2  # Sep print, released 13/10/2022
    assert got["2022-11"]["cpi_yoy"] == 7.7  # Oct print, released 10/11/2022
    assert got["2022-12"]["cpi_yoy"] == reference["2022-12"]["cpi_yoy"] == 7.1


def test_a_month_without_a_cpi_release_carries_the_previous_print():
    """Nov '25 had no print (October report skipped) and prints Oct's 3.0."""
    payload = service.real_yield_history(as_of=AS_OF)
    got = {point["period"]: point for point in payload["points"]}
    assert got["2025-10"]["cpi_yoy"] == 3.0
    assert got["2025-11"]["cpi_yoy"] == 3.0
    assert got["2025-11"]["cpi_carried_forward"] is True
    assert got["2025-12"]["cpi_yoy"] == 2.7
    assert payload["complete_months"] == 47


def test_the_last_month_carries_the_latest_cpi_and_has_no_rate():
    payload = service.real_yield_history(as_of=AS_OF)
    last = payload["points"][-1]
    assert last["period"] == "2026-10"
    assert last["cpi_yoy"] == 3.7
    assert last["cpi_carried_forward"] is False  # the Sep print is released in October
    assert last["interest_rate"] is None
    assert last["real_yield"] is None


def test_real_yield_is_always_rate_minus_cpi():
    for point in service.real_yield_history(as_of=AS_OF)["points"]:
        if point["interest_rate"] is None or point["cpi_yoy"] is None:
            assert point["real_yield"] is None
        else:
            assert point["real_yield"] == pytest.approx(
                point["interest_rate"] - point["cpi_yoy"], abs=0.001)


# --- Carry Trade --------------------------------------------------------------

def test_the_carry_table_reproduces_the_eighteen_live_pairs():
    payload = service.carry_trade(as_of=AS_OF)
    got = {row["symbol"]: row for row in payload["rows"]}
    for reference in REFERENCE_CARRY["rows"]:
        if reference["symbol"] in {"USDTRY", "USDZAR"}:
            continue
        row = got[reference["symbol"]]
        assert row["base_rate"] == reference["base_rate"]
        assert row["quote_rate"] == reference["quote_rate"]
        assert row["divergence"] == reference["divergence"]
        assert row["direction"] == reference["direction"]
        assert row["rate_source"] == "release store"


def test_try_and_zar_rates_are_captured_and_flagged():
    payload = service.carry_trade(as_of=AS_OF)
    got = {row["symbol"]: row for row in payload["rows"]}
    assert got["USDTRY"]["base_rate"] == 4.0
    assert got["USDTRY"]["quote_rate"] == 37.0
    assert got["USDTRY"]["divergence"] == 33.0
    assert got["USDTRY"]["direction"] == "Sell"
    assert got["USDTRY"]["rate_source"] == "reference"
    assert got["USDZAR"]["quote_rate"] == 7.25
    assert got["USDZAR"]["direction"] == "Sell"
    assert payload["missing_pairs"] == []


def test_the_carry_direction_is_the_side_that_pays_more():
    for row in service.carry_trade(as_of=AS_OF)["rows"]:
        assert row["direction"] == ("Buy" if row["base_rate"] > row["quote_rate"] else "Sell")


# --- HTTP contracts -----------------------------------------------------------

def test_the_five_pages_answer_their_contracts():
    from fastapi.testclient import TestClient

    from api.main import app

    client = TestClient(app)
    strength = client.get("/api/macro-scanners/eco-strength", params={"as_of": AS_OF})
    assert strength.status_code == 200
    body = strength.json()
    assert len(body["rows"]) == 8
    assert body["rows"][0]["currency"] == "CHF"
    assert body["rows"][0]["bias"] == "Bullish"

    surprise = client.get("/api/macro-scanners/eco-surprise", params={"as_of": AS_OF})
    assert surprise.status_code == 200
    assert len(surprise.json()["gauges"]) == 11
    assert len(surprise.json()["ranking"]) == 11  # includes TRY, excludes GER

    stock = client.get("/api/macro-scanners/stock-surprise")
    assert stock.status_code == 200
    assert len(stock.json()["gauges"]) == 8

    real = client.get("/api/macro-scanners/real-yield", params={"as_of": AS_OF})
    assert real.status_code == 200
    assert len(real.json()["points"]) == 49

    carry = client.get("/api/macro-scanners/carry", params={"as_of": AS_OF})
    assert carry.status_code == 200
    assert len(carry.json()["rows"]) == 20


def test_an_invalid_as_of_is_a_client_error():
    from fastapi.testclient import TestClient

    from api.main import app

    response = TestClient(app).get("/api/macro-scanners/eco-strength",
                                   params={"as_of": "not-a-date"})
    assert response.status_code == 400
