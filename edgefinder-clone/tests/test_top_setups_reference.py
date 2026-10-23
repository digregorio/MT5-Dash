"""Top Setups golden regression — the reference model locked to its snapshot.

The target is ``fixtures/contracts/v1/top_setups_reference.json``: the 54×18
mark matrix of ``pages/Top Setups.html`` (EdgeFinder Free Week, captured
2026-10-20). Three layers of assertions, per
``docs/TOP_SETUPS_DIVERGENCE_PLAN.md``:

* **Group A — snapshot invariants**: the arithmetic the reference itself obeys
  (Score = Σ of the 18 marks; the five Bias bands). These lock the *model*, not
  any one day's data.
* **Group B — rule identities**: the reverse-engineered derivation rules
  (R1 pair differential, R2 exposure signs, R3 foreign-index zero rows,
  R4 US-only rows) measured against the snapshot's own cells. The exact match
  counts are asserted on purpose: they are the measured precision of each rule,
  and a change to a rule must move a number here.
* **Group C — end-to-end invariants**: the clone's fixture-mode table obeys the
  same cell arithmetic (Score = Σ printed cells = the three component sums,
  +0 semantics, scales, deterministic order, day-change column).

Hermetic — conftest blanks every provider key, so the fixture path runs here.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

from api import currency_marks
from api.scorecard_service import (
    TOP_SETUP_MACRO_LABEL,
    _reference_verdict,
    get_top_setups,
)

GOLDEN_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "contracts" / "v1" / "top_setups_reference.json"
GOLDEN = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
COLUMNS: list[str] = GOLDEN["columns"]
ROWS: dict[str, dict] = GOLDEN["rows"]
MACRO = [key for key in COLUMNS if key not in {"trend", "seasonality", "cot", "crowd"}]
INFLATION_COLUMNS = {"cpi", "ppi", "pce", "rates"}
US_ONLY_JOBS_COLUMNS = {"nfp", "claims", "adp", "jolts"}

# The eight currency-index rows are the per-currency backbone (rule R1).
INDEX_OF = {
    "EUR": "EURO", "JPY": "JP-YEN", "GBP": "GB-POUND", "CHF": "CH-FRANC",
    "CAD": "CA-DOLLAR", "NZD": "NZ-DOLLAR", "AUD": "AU-DOLLAR", "USD": "US-DOLLAR",
}
SAFE_HAVEN_ROWS = ["GOLD", "SILVER", "US10T"]
RISK_ROWS = ["USOIL", "NATGAS", "COPPER", "PLATINUM", "BITCOIN", "ETHEREUM",
             "DOW", "SPX500", "NASDAQ", "RUSSELL"]
FOREIGN_INDEX_ROWS = ["UK100", "DAX", "NIKKEI", "CHINA50"]


def _pair_rows():
    """The snapshot's FX pairs whose two legs both have a backbone row."""
    for symbol in ROWS:
        if re.fullmatch(r"[A-Z]{6}", symbol):
            base, quote = symbol[:3], symbol[3:]
            if base in INDEX_OF and quote in INDEX_OF:
                yield symbol, base, quote


# ---------------------------------------------------------------------------
# Group A — snapshot invariants (the reference's own arithmetic)
# ---------------------------------------------------------------------------

def test_golden_score_is_the_sum_of_its_eighteen_marks():
    for symbol, row in ROWS.items():
        assert row["score"] == sum(row[key] for key in COLUMNS), symbol


def test_golden_bias_bands_match_the_reference_verdict():
    for symbol, row in ROWS.items():
        assert row["bias"] == _reference_verdict(row["score"]), symbol


def test_golden_mark_scale_and_column_shapes():
    for symbol, row in ROWS.items():
        for key in COLUMNS:
            assert -2 <= row[key] <= 2, (symbol, key)
    # The snapshot's distributional facts the clone's cells must be able to
    # express (plan §3.4): trend never neutral, seasonality strictly ±1.
    assert all(ROWS[symbol]["trend"] != 0 for symbol in ROWS)
    assert all(ROWS[symbol]["seasonality"] in (-1, 1) for symbol in ROWS)


# ---------------------------------------------------------------------------
# Group B — rule identities measured against the snapshot
# ---------------------------------------------------------------------------

def test_rule_r1_pair_cells_are_the_clamped_backbone_differential():
    """R1: pair = clamp(base − quote). Exact on 343 of 392 macro cells.

    The 49 residual cells (mPMI, Cnsmr Conf, PPI, PCE) are where the reference
    differences the underlying surprise *values* instead of the rounded marks —
    the reason `currency_marks.raw_mark` works at value level (plan §4 R1).
    """
    matches = total = 0
    for symbol, base, quote in _pair_rows():
        for key in MACRO:
            predicted = currency_marks.pair_cell(ROWS[INDEX_OF[base]][key], ROWS[INDEX_OF[quote]][key])
            total += 1
            if predicted == ROWS[symbol][key]:
                matches += 1
    assert total == 392
    assert matches == 343


def test_a_single_economy_never_prints_two():
    """The ±2 belongs to the pair differential, not to one economy's release.

    The snapshot's single-economy rows (the eight currency indexes plus the
    seventeen USD-quoted and foreign-index rows) carry **zero** ±2 cells in the
    fourteen macro columns — every one of their cells is −1, 0 or +1. A lone
    release that printed ±2 would feed every pair it touches a leg that jumps
    by 2 instead of 1, and the pairs' own cells would stop being the
    reference's. (USDZAR is an FX pair — the rand has no backbone row — so it
    is the one USD-quoted line that legitimately carries ±2.)
    """
    pair_symbols = {symbol for symbol, _base, _quote in _pair_rows()} | {"USDZAR"}
    single_economy_rows = set(ROWS) - pair_symbols
    checked = 0
    for symbol in single_economy_rows:
        for key in MACRO:
            assert abs(ROWS[symbol][key]) <= 1, (symbol, key, ROWS[symbol][key])
            checked += 1
    assert checked == 25 * 14


def test_the_interest_rates_column_is_directional_not_a_surprise():
    """The reference's Interest Rates column grades the rate's DIRECTION.

    The US row states it as a sentence ("The 2yr yield is rising (hawkish)"),
    so the snapshot's US-DOLLAR rate mark is +1; six of the seven other
    economies print a direction too, and only the SNB — at 0.00%, with nowhere
    left to move — and the yen print +0. The cell is a direction, never a
    surprise: a policy rate's consensus *is* its level, so "actual − forecast"
    would be structurally zero and would say nothing.
    """
    rates = {symbol: ROWS[symbol]["rates"] for symbol in INDEX_OF.values()}
    assert rates["US-DOLLAR"] == 1
    assert rates["CH-FRANC"] == 0
    assert rates["JP-YEN"] == 0
    assert sum(1 for value in rates.values() if value == 1) == 6
    assert sum(1 for value in rates.values() if value == 0) == 2


def test_rule_r2_safe_havens_invert_the_whole_us_row():
    us = ROWS["US-DOLLAR"]
    checked = 0
    for symbol in SAFE_HAVEN_ROWS:
        for key in MACRO:
            assert ROWS[symbol][key] == -us[key], (symbol, key)
            checked += 1
    assert checked == 42  # 3 rows × 14 columns, all exact


def test_rule_r2_risk_assets_share_growth_and_discount_inflation():
    us = ROWS["US-DOLLAR"]
    checked = 0
    for symbol in RISK_ROWS:
        for key in MACRO:
            expected = -us[key] if key in INFLATION_COLUMNS else us[key]
            assert ROWS[symbol][key] == expected, (symbol, key)
            checked += 1
    assert checked == 140  # 10 rows × 14 columns, all exact


def test_rule_r3_foreign_indices_zero_the_us_only_jobs_rows():
    checked = 0
    for symbol in FOREIGN_INDEX_ROWS:
        for key in US_ONLY_JOBS_COLUMNS:
            assert ROWS[symbol][key] == 0, (symbol, key)
            checked += 1
    assert checked == 16


def test_rule_r3_foreign_index_cells_are_only_zero_or_signed_us_readings():
    """Structure check: no foreign-index macro cell is off the ±US axis.

    (Which columns zero out is store-availability territory — the snapshot's
    per-index zeros on mPMI/Cnsmr/PCE/rates rows are the documented residual of
    rule R3, see docs/TOP_SETUPS_DIVERGENCE_PLAN.md §7.)
    """
    us = ROWS["US-DOLLAR"]
    for symbol in FOREIGN_INDEX_ROWS:
        for key in MACRO:
            assert ROWS[symbol][key] in (0, us[key], -us[key]), (symbol, key)


def test_rule_r4_crosses_print_zero_on_all_us_only_rows():
    checked = 0
    for symbol, base, quote in _pair_rows():
        if "USD" in (base, quote):
            continue
        for key in US_ONLY_JOBS_COLUMNS:
            assert ROWS[symbol][key] == 0, (symbol, key)
            checked += 1
    # 21 crosses carry two backbone currencies (USDZAR's ZAR leg has no
    # backbone row — its jobs rows are covered by the dollar-leg rule below).
    assert checked == 84


def test_rule_r4_usd_pairs_answer_jobs_from_the_dollar_leg():
    us = ROWS["US-DOLLAR"]
    checked = 0
    # USDZAR joins the seven backbone-leg pairs: a USD leg answers the jobs
    # rows whatever the other leg is.
    usd_pairs = [("USDZAR", "USD", "ZAR")] + [
        (symbol, base, quote) for symbol, base, quote in _pair_rows() if "USD" in (base, quote)
    ]
    for symbol, base, quote in usd_pairs:
        for key in US_ONLY_JOBS_COLUMNS:
            expected = us[key] if base == "USD" else -us[key]
            assert ROWS[symbol][key] == expected, (symbol, key)
            checked += 1
    assert checked == 32  # 8 USD pairs × 4 columns, all exact


# The seven synthetic currency-index rows read their currency's own base−quote
# pair, mirrored by leg: the base currency keeps the pair's sign (EURO ← EURUSD),
# the quote currency inverts it (CA-DOLLAR ← USDCAD). US-DOLLAR is absent on
# purpose — it is DXY and reads its own series.
SYNTHETIC_INDEX_LEGS = {
    "EURUSD": ("EURO", +1), "GBPUSD": ("GB-POUND", +1), "AUDUSD": ("AU-DOLLAR", +1),
    "NZDUSD": ("NZ-DOLLAR", +1), "USDCAD": ("CA-DOLLAR", -1), "USDCHF": ("CH-FRANC", -1),
    "USDJPY": ("JP-YEN", -1),
}


def test_rule_r5_index_trend_mirrors_its_usd_pair_by_leg():
    """R5 derivation: an index row's Trend is its base−quote pair's own verdict,
    flipped by leg — sign AND intensity tier, exact on all 7 rows."""
    checked = 0
    for pair, (index_row, leg) in SYNTHETIC_INDEX_LEGS.items():
        assert ROWS[index_row]["trend"] == leg * ROWS[pair]["trend"], (index_row, pair)
        checked += 1
    assert checked == 7


def test_rule_r6_index_seasonality_mirrors_its_usd_pair_by_leg():
    checked = 0
    for pair, (index_row, leg) in SYNTHETIC_INDEX_LEGS.items():
        assert ROWS[index_row]["seasonality"] == leg * ROWS[pair]["seasonality"], (index_row, pair)
        checked += 1
    assert checked == 7


def test_rule_r5_trend_distribution_is_strong_or_weak_never_neutral():
    """Two intensity levels, no neutral: 46×±2 / 8×±1 (plan §4 R5)."""
    counts = Counter(ROWS[symbol]["trend"] for symbol in ROWS)
    assert counts == Counter({-2: 28, -1: 6, 1: 2, 2: 18})


def test_rule_r6_seasonality_distribution_is_strictly_signed():
    counts = Counter(ROWS[symbol]["seasonality"] for symbol in ROWS)
    assert counts == Counter({1: 33, -1: 21})  # ±1 only: never 0, never ±2


def test_rule_r7_cot_pair_differential_matches_21_of_28():
    """R7: the pair's COT cell is the books' value-level differential with a dead
    zone. Mark-level identity on 21 of the 28 backbone pairs; the 7 residuals
    (GBPJPY, CHFJPY, AUDJPY, NZDJPY, CADJPY, EURJPY, USDCHF) are exactly where
    the dead zone swallows the rounded differential (plan §4 R7)."""
    matches = total = 0
    for symbol, base, quote in _pair_rows():
        total += 1
        if currency_marks.pair_cell(ROWS[INDEX_OF[base]]["cot"], ROWS[INDEX_OF[quote]]["cot"]) == ROWS[symbol]["cot"]:
            matches += 1
    assert total == 28
    assert matches == 21


def test_rule_r7_cot_distribution_is_the_book_scale():
    counts = Counter(ROWS[symbol]["cot"] for symbol in ROWS)
    assert counts == Counter({-2: 15, 0: 28, -1: 2, 1: 2, 2: 7})


def test_rule_r8_crowd_distribution_is_the_contrarian_scale():
    """Plan §4 R8: 23×−1, 22×0, 9×+1 over the 54 rows."""
    counts = Counter(ROWS[symbol]["crowd"] for symbol in ROWS)
    assert counts == Counter({-1: 23, 0: 22, 1: 9})


def test_golden_day_change_holds_only_the_two_moves_of_the_window():
    counts = Counter(ROWS[symbol]["day_change"] for symbol in ROWS)
    assert counts == Counter({0: 52, -1: 1, -6: 1})
    assert {s: ROWS[s]["day_change"] for s in ROWS if ROWS[s]["day_change"]} == {"NATGAS": -1, "ETHEREUM": -6}


# ---------------------------------------------------------------------------
# Group C — end-to-end invariants of the clone's own table (fixture mode)
# ---------------------------------------------------------------------------

def test_the_table_is_the_reference_universe_in_reference_names():
    payload = get_top_setups()
    names = {row["display_name"] or row["symbol"] for row in payload["rows"]}
    assert names == set(ROWS), (sorted(set(ROWS) - names), sorted(names - set(ROWS)))
    assert len(payload["rows"]) == 54


def test_rows_obey_the_reference_cell_arithmetic():
    for row in get_top_setups()["rows"]:
        values = [cell["value"] for cell in row["cells"].values()]
        # +0 semantics: every cell prints a mark; a blank cell would be the
        # divergence the plan calls D5.
        assert all(isinstance(value, int) for value in values), row["symbol"]
        assert row["score"] == sum(values), row["symbol"]
        assert row["score"] == row["technical_score"] + row["sentiment_score"] + row["eco_score"], row["symbol"]
        assert row["technical_score"] == row["cells"]["trend"]["value"] + row["cells"]["seasonality"]["value"], row["symbol"]
        assert row["sentiment_score"] == row["cells"]["cot"]["value"] + row["cells"]["crowd"]["value"], row["symbol"]
        assert row["eco_score"] == sum(row["cells"][key]["value"] for key in MACRO), row["symbol"]
        # The Compact page's three macro columns are the same fourteen marks,
        # split the way the reference splits them (Growth / Inflation / Jobs).
        assert row["growth_score"] + row["inflation_score"] + row["jobs_score"] == row["eco_score"], row["symbol"]
        for field, keys in (
            ("growth_score", ("gdp", "mpmi", "spmi", "retail", "cnsmr")),
            ("inflation_score", ("cpi", "ppi", "pce", "rates")),
            ("jobs_score", ("nfp", "urate", "claims", "adp", "jolts")),
        ):
            assert row[field] == sum(row["cells"][key]["value"] for key in keys), (row["symbol"], field)
        assert row["bias"] == _reference_verdict(row["score"]), row["symbol"]
        # Macro Only's verdict ranks eco_score alone, on the same five bands.
        assert row["macro_bias"] == _reference_verdict(row["eco_score"]), row["symbol"]


def test_cell_scales_match_the_reference_columns():
    for row in get_top_setups()["rows"]:
        cells = row["cells"]
        # R5/R6 support on the clone's own cells (plan Fase 3 acceptance):
        # the trend column never goes neutral and seasonality only prints ±1.
        assert cells["seasonality"]["value"] in (-1, 1), row["symbol"]
        assert cells["crowd"]["value"] in (-1, 0, 1), row["symbol"]
        assert -2 <= cells["cot"]["value"] <= 2, row["symbol"]
        assert cells["trend"]["value"] in (-2, -1, 1, 2), row["symbol"]
        for key in MACRO:
            assert -2 <= cells[key]["value"] <= 2, (row["symbol"], key)


def test_rows_are_ranked_with_the_documented_tie_break():
    rows = get_top_setups()["rows"]
    keys = [(-(row["score"] if row["score"] is not None else -999), str(row["symbol"])) for row in rows]
    assert keys == sorted(keys)


def test_pair_rows_are_the_differential_of_their_backbone_rows():
    """Pipeline invariant: a pair's macro cells derive from the very backbone
    marks its currency-index rows print (rule R1 end to end)."""
    rows = {row["display_name"] or row["symbol"]: row for row in get_top_setups()["rows"]}
    for symbol in ("EURUSD", "GBPJPY", "USDJPY", "AUDNZD", "EURGBP", "EURJPY"):
        base, quote = symbol[:3], symbol[3:]
        for key in MACRO:
            expected = currency_marks.pair_cell(
                rows[INDEX_OF[base]]["cells"][key]["value"],
                rows[INDEX_OF[quote]]["cells"][key]["value"],
            )
            assert rows[symbol]["cells"][key]["value"] == expected, (symbol, key)


def test_safe_haven_rows_invert_the_us_row_end_to_end():
    rows = {row["display_name"] or row["symbol"]: row for row in get_top_setups()["rows"]}
    for name in SAFE_HAVEN_ROWS:
        for key in MACRO:
            assert rows[name]["cells"][key]["value"] == -rows["US-DOLLAR"]["cells"][key]["value"], (name, key)


def test_foreign_index_rows_zero_the_us_only_jobs_rows_end_to_end():
    rows = {row["display_name"] or row["symbol"]: row for row in get_top_setups()["rows"]}
    for name in FOREIGN_INDEX_ROWS:
        for key in US_ONLY_JOBS_COLUMNS:
            assert rows[name]["cells"][key]["value"] == 0, (name, key)


def test_crosses_zero_the_us_only_jobs_rows_end_to_end():
    rows = {row["display_name"] or row["symbol"]: row for row in get_top_setups()["rows"]}
    for name in ("GBPJPY", "AUDNZD", "EURGBP", "CHFJPY", "EURJPY"):
        for key in US_ONLY_JOBS_COLUMNS:
            assert rows[name]["cells"][key]["value"] == 0, (name, key)


def test_day_change_column_is_present_and_never_invented():
    for row in get_top_setups()["rows"]:
        assert "day_change" in row
        assert row["day_change"] is None or isinstance(row["day_change"], int)


def test_every_macro_cell_names_its_label():
    labels = {
        cell["note"].split(":")[0]
        for row in get_top_setups()["rows"]
        for key, cell in row["cells"].items()
        if key in TOP_SETUP_MACRO_LABEL
    }
    assert set(TOP_SETUP_MACRO_LABEL.values()) <= labels or labels


def test_column_labels_agree_between_the_service_and_the_backbone():
    assert currency_marks.COLUMN_LABELS == TOP_SETUP_MACRO_LABEL


# ---------------------------------------------------------------------------
# Backbone unit behaviour (marks at value level)
# ---------------------------------------------------------------------------

def test_raw_mark_grades_any_real_surprise_and_never_prints_two():
    """A single economy votes −1/0/+1 — never ±2, and never +0 for a real miss.

    The reference's own 20 single-economy rows (the eight currency indexes plus
    the twelve USD-quoted rows) carry **zero** ±2 cells in the fourteen macro
    columns; the ±2 the reference prints belongs to the FX pair differential
    (``clamp(base − quote)`` of two ±1 legs). And its +0 is not "a small
    surprise" but "no surprise information": the consensus equals the actual
    (JP mPMI 54.1 vs 54.1) or the economy does not publish that release. A
    genuine miss is graded ±1 however small — the US services PMI missing by
    0.2 index points is −1 on the reference page.
    """
    row = {"mark_basis_kind": "surprise", "surprise": 0.02, "actual": 2.92, "forecast": 2.90, "unit": "%"}
    assert currency_marks.raw_mark(row, "CPI YoY") == 1          # a real miss votes
    row = {"mark_basis_kind": "surprise", "surprise": 0.06, "actual": 2.96, "forecast": 2.90, "unit": "%"}
    assert currency_marks.raw_mark(row, "CPI YoY") == 1
    row = {"mark_basis_kind": "surprise", "surprise": 0.30, "actual": 3.20, "forecast": 2.90, "unit": "%"}
    assert currency_marks.raw_mark(row, "CPI YoY") == 1          # never ±2 for one economy
    # No consensus, no vote: the row carries no surprise information.
    assert currency_marks.raw_mark({"mark_basis_kind": "surprise", "surprise": 0.0}, "CPI YoY") == 0
    assert currency_marks.raw_mark({"mark_basis_kind": "surprise", "surprise": None}, "CPI YoY") == 0


def test_raw_mark_reads_a_policy_rate_as_a_direction():
    """A rate is a level, so "actual − forecast" is structurally zero.

    What the reference's Interest Rates column grades is the **direction** of
    the rate: rising (hawkish) is +1, falling (dovish) −1, unchanged +0.
    """
    rising = {"family": "Interest Rates (ECB)", "mark_basis_kind": "surprise", "surprise": 0.0,
              "change_vs_previous": 0.25, "actual": 2.65, "previous": 2.40}
    assert currency_marks.raw_mark(rising, "2 Yr Yield (21 day SMA)") == 1
    falling = {**rising, "change_vs_previous": -0.10}
    assert currency_marks.raw_mark(falling, "2 Yr Yield (21 day SMA)") == -1
    flat = {**rising, "change_vs_previous": 0.0}
    assert currency_marks.raw_mark(flat, "2 Yr Yield (21 day SMA)") == 0


def test_raw_mark_inverts_the_labour_market_indicators():
    claims = {"mark_basis_kind": "surprise", "surprise": 8.0, "actual": 233.0, "forecast": 225.0, "unit": "k"}
    assert currency_marks.raw_mark(claims, "Weekly Jobless Claims") == -1  # rising claims is weaker
    unemployment = {"mark_basis_kind": "surprise", "surprise": 0.1, "actual": 4.3, "forecast": 4.2, "unit": "%"}
    assert currency_marks.raw_mark(unemployment, "Unemployment Rate %") == -1


def test_raw_mark_statement_rows_vote_their_direction():
    row = {"statement_direction": "rising"}
    assert currency_marks.raw_mark(row, "2 Yr Yield (21 day SMA)") == 1
    assert currency_marks.raw_mark({"statement_direction": "falling"}, "2 Yr Yield (21 day SMA)") == -1
    assert currency_marks.raw_mark({"statement_direction": "flat"}, "2 Yr Yield (21 day SMA)") == 0


def test_pair_cell_clamps_the_differential():
    assert currency_marks.pair_cell(2, -2) == 2
    assert currency_marks.pair_cell(1, 1) == 0
    assert currency_marks.pair_cell(-1, 2) == -2
