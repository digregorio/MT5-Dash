"""The five Top Setups pages captured on 22/10/2026, frozen and cross-checked.

The 20/10 matrix regression lives in ``test_top_setups_reference.py``; this
module locks the **later** capture set, which is what the register now cites:

* the matrix still obeys its arithmetic (Score = Σ 18 marks, Bias bands, +0),
  and every one of the 54 names is unchanged;
* the sister pages are derived from the same marks by the reference — except
  where the reference itself disagrees with its sibling (five Compact cells and
  two Macro Only cells on this capture), which is recorded verbatim instead of
  being repaired;
* the clone's fixture-mode table measured against this capture, at the exact
  numbers the register quotes.

No provider is reached: ``conftest`` blanks the keys before import, serves the
frozen FXSSI book (``fixtures/crowd_reference/fxssi_book.json``) to the keyless
crowd adapter, reads the release store from its versioned snapshot
(``fixtures/releases_reference/store/``, D-27) and the CFTC feed from the
reference's own report week (``fixtures/cot_reference/cftc_rows.json``). The
stored bars are cut at the capture's session, so the measured counts move only
when the code moves: a release sweep revising a print the macro cells read can
no longer re-measure them, and the columns pinned below hold until a rule does.
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import date
from pathlib import Path
from unittest import mock

import pytest

from api.scorecard_service import _reference_verdict, get_top_setups
from api.trade_plan_service import get_trade_plan
from data import history as history_store

ROOT = Path(__file__).resolve().parents[1]
SIBLINGS = ROOT / "fixtures" / "top_setups_reference"
MATRIX_PATH = ROOT / "fixtures" / "contracts" / "v1" / "top_setups_reference_2026-10-22T0618.json"
MATRIX = json.loads(MATRIX_PATH.read_text(encoding="utf-8"))
COMPACT = json.loads((SIBLINGS / "compact.json").read_text(encoding="utf-8"))
MACRO = json.loads((SIBLINGS / "macro-only.json").read_text(encoding="utf-8"))
INDICATOR = json.loads((SIBLINGS / "indicator.json").read_text(encoding="utf-8"))
IDEAS = json.loads((SIBLINGS / "trade-ideas.json").read_text(encoding="utf-8"))
ROWS = MATRIX["rows"]
COLUMNS = MATRIX["columns"]
MACRO_KEYS = COLUMNS[4:]

needs_store = pytest.mark.skipif(
    not (ROOT / "fixtures" / "store_reference" / "daily_bars").exists(),
    reason="the daily store snapshot is not present in this checkout",
)

# The session the capture describes: bars from this date on were written after
# (or during) it — the 22/10 daily bars landed mid-session — and must never
# move a pin (D-04, §8 of the register). Same discipline as the Technical
# Scanners' ``before=`` (D-35): a pin reads the data the print could see.
CAPTURE_CUTOFF = date(2026, 10, 22)


@pytest.fixture(scope="module", autouse=True)
def bars_before_the_capture():
    """Every stored-bar read in this module stops at the capture's session."""
    original = history_store.daily_sample
    original_load = history_store.load_daily_bars

    def _cut(symbol, min_rows=30, before=None):
        return original(symbol, min_rows=min_rows, before=before or CAPTURE_CUTOFF)

    def _cut_load(symbol, limit=2600):
        # The trade plan reads the bar store directly (SMA 3/14 direction), so
        # it used to be the one pin this fixture did not cover: the worker
        # rewrites intraday bars and the 24/10 broker-day bar flipped
        # ``technical_bias`` between two runs of 23/10. Cut at the capture, the
        # plan answers with the bars the print could see (D-35) and holds.
        cutoff = CAPTURE_CUTOFF.isoformat()
        return [bar for bar in original_load(symbol, limit=limit)
                if str(bar.get("date") or "")[:10] < cutoff]

    with mock.patch.object(history_store, "daily_sample", _cut), \
            mock.patch.object(history_store, "load_daily_bars", _cut_load):
        yield


# --- the matrix capture -------------------------------------------------------

def test_the_capture_set_is_the_22_10_export() -> None:
    assert MATRIX["captured_at"] == "2026-10-22T06:18:52"
    assert "Top Setups (22_10_2026 06：35：31)" in MATRIX["source"]
    # The three tables share one data refresh stamp; the filename stamp is when
    # the page was exported, which is why they are not the same minute.
    assert COMPACT["captured_at"] == MACRO["captured_at"] == MATRIX["captured_at"]
    assert "(Compact) (22_10_2026 06：36：03)" in COMPACT["source"]
    assert "(Macro Only) (22_10_2026 06：36：30)" in MACRO["source"]
    assert INDICATOR["captured_at"] == "2026-10-22T03:00:27"
    assert IDEAS["captured_at"] == "2026-10-22T06:38:37"


def test_the_matrix_keeps_its_arithmetic_on_all_54_rows() -> None:
    assert len(ROWS) == 54
    assert len(MATRIX["display_order"]) == 54
    for name, row in ROWS.items():
        assert row["score"] == sum(row[key] for key in COLUMNS), name
        assert row["bias"] == _reference_verdict(row["score"]), name
        assert all(-2 <= row[key] <= 2 for key in COLUMNS), name


def test_the_mark_distributions_still_describe_the_reference_scale() -> None:
    assert Counter(ROWS[name]["trend"] for name in ROWS) == Counter({-2: 22, 2: 19, 1: 8, -1: 5})
    assert Counter(ROWS[name]["seasonality"] for name in ROWS) == Counter({1: 33, -1: 21})
    assert Counter(ROWS[name]["cot"] for name in ROWS) == Counter({0: 28, -2: 15, 2: 7, 1: 2, -1: 2})
    assert Counter(ROWS[name]["crowd"] for name in ROWS) == Counter({-1: 21, 0: 19, 1: 14})
    assert Counter(ROWS[name]["bias"] for name in ROWS) == Counter({
        "Neutral": 28, "Bearish": 9, "Very Bullish": 7, "Bullish": 7, "Very Bearish": 3,
    })


def test_the_day_change_table_is_printed_and_never_invented() -> None:
    assert set(ROWS[name]["day_change"] for name in ROWS) - {0, None} == {3, 2, -1, -2, -3, -6}
    assert sum(1 for name in ROWS if ROWS[name]["day_change"] not in (0, None)) == 16
    assert ROWS["ETHEREUM"]["day_change"] == -6
    assert ROWS["NATGAS"]["day_change"] == -3


def test_the_universe_did_not_change_from_the_previous_capture() -> None:
    previous = json.loads((ROOT / "fixtures" / "contracts" / "v1" / "top_setups_reference.json")
                          .read_text(encoding="utf-8"))
    assert set(ROWS) == set(previous["rows"])
    # Only the data moved: 35 rows changed, all in trend/crowd/CPI. A rule
    # change would move more columns than the three the feeds update.
    changed = Counter()
    for name, row in ROWS.items():
        for key in COLUMNS:
            if row[key] != previous["rows"][name][key]:
                changed[key] += 1
    assert sum(changed.values()) == 46
    assert dict(changed) == {"trend": 15, "crowd": 15, "cpi": 16}


# --- sister pages: derived from the same marks, with the reference's own gaps --

def test_the_compact_page_identity_holds_except_its_documented_gap() -> None:
    assert set(COMPACT["rows"]) == set(ROWS)
    assert COMPACT["identity"]["score_equals_groups"] == 53
    assert COMPACT["identity"]["failures"] == [{
        "asset": "JP-YEN", "score": -4, "groups_sum": -3, "groups": [0, -1, 0, -1, 0, -1],
    }]


def test_the_compact_mismatches_are_recorded_not_repaired() -> None:
    assert COMPACT["cross_page"]["mismatches"] == [
        {"asset": "GBPNZD", "field": "crowd", "compact": 0, "wide_sum": 1},
        {"asset": "GBPAUD", "field": "technical", "compact": 2, "wide_sum": 3},
        {"asset": "GBPAUD", "field": "crowd", "compact": 0, "wide_sum": 1},
        {"asset": "AUDNZD", "field": "crowd", "compact": 1, "wide_sum": 0},
        {"asset": "JP-YEN", "field": "inflation", "compact": 0, "wide_sum": -1},
    ]


def test_the_macro_only_page_obeys_its_own_score() -> None:
    assert set(MACRO["rows"]) == set(ROWS)
    assert MACRO["identity"]["score_equals_marks"] == 54
    assert MACRO["identity"]["failures"] == []
    assert MACRO["cross_page"]["mismatches"] == [
        {"asset": "JP-YEN", "field": "cpi", "macro_only": 0, "wide": -1},
        {"asset": "JP-YEN", "field": "score", "macro_only": -2, "wide_eco": -3},
    ]
    for name, row in MACRO["rows"].items():
        assert row["bias"] == _reference_verdict(row["score"]), name


def test_the_indicator_capture_publishes_controls_but_no_values() -> None:
    assert INDICATOR["published_values"] is False
    assert INDICATOR["ranges"] == ["1M", "3M", "6M", "1Y", "All"]
    assert INDICATOR["moving_averages"] == [3, 14, 20, 50, 100, 200]
    assert INDICATOR["score_flip_lines"] is True
    assert INDICATOR["score_axis"] == [-10, 0, 10]
    assert "OHLC Chart - EURUSD" in INDICATOR["chart_source"]


def test_the_trade_ideas_capture_freezes_the_printed_plan_panel() -> None:
    assert IDEAS["asset"] == "EURUSD"
    assert IDEAS["top_setups_algo_bias"] == "No data"
    assert IDEAS["algo_bias"] == "Neutral"
    assert IDEAS["technical_bias"] == "Bullish"
    assert IDEAS["entry_zone"] == {"min": 1.12183, "max": 1.12295}
    assert IDEAS["stop_idea"] == 1.1216
    assert IDEAS["target_idea"] == 1.12877
    assert IDEAS["entry_zone"]["min"] < IDEAS["entry_zone"]["max"]


# --- the clone measured against this capture ---------------------------------

@pytest.fixture(scope="module")
def clone_rows() -> dict[str, dict]:
    # Recompute: the worker's persisted table is a snapshot of an older code
    # state, so measuring it would test that artifact, not the clone.
    return {row["display_name"] or row["symbol"]: row
            for row in get_top_setups(limit=500, refresh=True)["rows"]}


@needs_store
def test_the_clone_presents_the_same_54_names(clone_rows) -> None:
    assert set(clone_rows) == set(ROWS)


@needs_store
def test_the_fixture_mode_measurement_against_the_22_10_capture(clone_rows) -> None:
    """The numbers the register quotes for the 22/10 capture (fixture mode)."""
    scores = biases = cells = total = 0
    per_column = Counter()
    for name, golden in ROWS.items():
        row = clone_rows[name]
        scores += int(row["score"] == golden["score"])
        biases += int(row["bias"] == golden["bias"])
        for key in COLUMNS:
            value = (row["cells"].get(key) or {}).get("value")
            total += 1
            if value == golden[key]:
                per_column[key] += 1
                cells += 1
    # Measured on the capture bars (cut at 22/10) after the regional release
    # refresh filled the overdue CPI rows (S1: the local legs' CPI cells) and
    # the two rules this suite pins moved: the ±2 trend threshold at 0.4 %
    # (D-04/D-51: trend 34 → 39 of 54) and the JP Household Spending row under
    # "PCE YoY" (D-55: pce 24 → 26). The release reading behind those cells is
    # the frozen snapshot, so the count no longer moves with a sweep (D-27).
    # Register D-53 carries the trajectory.
    #
    # The eleven JPY legs of the CPI column are release-store counters, not
    # code: they read the store's JP CPI YoY row, and the 23/10 03:10 UTC sweep
    # put the print of 22/10 23:30 UTC there (2.1 vs previous 1.9 → +1 under
    # ``change_vs_previous``) where the capture grades the JPY leg −1. No print
    # now in the store can reproduce that leg, so the counters moved 640 → 629
    # and Bias 31 → 32 between the 23/10 06:50 measurement and the next run.
    # Every release sweep can move this pair (D-27 revises ``previous`` too);
    # the seven columns pinned below never do.
    assert (scores, biases, cells, total) == (9, 32, 629, 972)
    assert per_column["nfp"] == per_column["claims"] == per_column["adp"] == per_column["jolts"] == 54
    assert per_column["urate"] == 53
    assert per_column["seasonality"] == 46
    # One crowd book for every page (the Retail Sentiment row, 60/40 contrarian
    # band, currency indices mirrored from their USD pair): 34/54. The 20 left
    # are 16 rows FXSSI does not publish (12 crosses, US10T, BITCOIN, ETHEREUM,
    # PLATINUM) and four books that moved between 21/10 and the 22/10 capture.
    assert per_column["crowd"] == 34
    assert per_column["cnsmr"] == 7


@needs_store
def test_the_clone_derives_compact_and_macro_from_one_payload(clone_rows) -> None:
    """Centrality: the clone's sisters cannot disagree with the wide table."""
    for name, row in clone_rows.items():
        cells = row["cells"]
        assert row["technical_score"] == cells["trend"]["value"] + cells["seasonality"]["value"]
        assert row["sentiment_score"] == cells["cot"]["value"] + cells["crowd"]["value"]
        assert row["growth_score"] + row["inflation_score"] + row["jobs_score"] == row["eco_score"]
        assert row["score"] == row["technical_score"] + row["sentiment_score"] + row["eco_score"]
    # The clone's own compact identity is 54/54 — it cannot inherit JP-YEN's
    # reference gap because both pages read the same cells.
    assert all(row["score"] == row["technical_score"] + row["sentiment_score"] + row["eco_score"]
               for row in clone_rows.values())


@needs_store
def test_trade_ideas_matches_the_reference_bias_but_not_its_levels() -> None:
    """The reference panel is frozen; the clone's ATR arithmetic is measured."""
    plan = get_trade_plan("EURUSD", sessions=30)
    # The bias is a rule the clone reproduces; the levels are its own
    # arithmetic (ATR 14 + SMA 3/14), so they are compared, never tuned.
    assert plan["technical_bias"] == IDEAS["technical_bias"] == "Bullish"
    assert plan["setup_available"] is True
    assert plan["inputs"]["volatility"].startswith("ATR(14)")
    assert plan["entry_zone"]["min"] > plan["stop_idea"]
    assert plan["target_idea"] > plan["entry_zone"]["max"]
    assert (plan["entry_zone"]["min"], plan["stop_idea"], plan["target_idea"]) != (
        IDEAS["entry_zone"]["min"], IDEAS["stop_idea"], IDEAS["target_idea"])
