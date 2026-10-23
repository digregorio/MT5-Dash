"""The 25 ``pages/Asset Scorecard`` captures, frozen and compared.

``scripts/extract_asset_scorecard_reference.py`` reads the Looker exports by
widget geometry and writes ``fixtures/asset_scorecard_reference``. This module
locks two different things:

* the reference's own page — its score arithmetic is made of **directional
  votes** (±1), so "Very Bullish" is strength, not a second vote; the two
  exports that disagree with themselves are pinned verbatim;
* the clone's one-record rule — inside the 54-row Top Setups universe the Asset
  Scorecard's score, chips and widgets are that asset's Top Setups row
  (``_apply_edgefinder_row`` / ``_apply_edgefinder_inputs``), never a second
  arithmetic.

The comparison against the reference is measured, not estimated: the parities
below are the current residue, and any rule change must move them.
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import date
from pathlib import Path
from unittest import mock

import pytest
from fastapi.testclient import TestClient

from api import aliases, scorecard_service
from api.main import app
from data import history as history_store

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures" / "asset_scorecard_reference" / "asset_scorecard.json"
SNAPSHOT = ROOT / "fixtures" / "contracts" / "v1" / "top_setups_reference_2026-10-22T0618.json"

CAPTURE = json.loads(FIXTURE.read_text(encoding="utf-8"))
ASSETS: dict[str, dict] = CAPTURE["assets"]
TOP_SETUPS = json.loads(SNAPSHOT.read_text(encoding="utf-8"))

MACRO_LABELS = (
    "GDP Growth QoQ", "Manufacturing PMIS", "Services PMIS", "Retail Sales MoM",
    "Consumer Confidence", "CPI YoY", "PPI YoY", "PCE YoY",
    "2 Yr Yield (21 day SMA)", "Non-Farm Payroll", "Unemployment Rate %",
    "Weekly Jobless Claims", "ADP Employment Change", "JOLTS Job Openings",
)
GROWTH_LABELS = ("GDP", "Manufacturing PMI", "Services PMI", "Retail Sales", "Consumer Confid.")
INFLATION_LABELS = ("CPI YoY", "PPI YoY", "PCE YoY", "Interest Rates")
JOBS_LABELS = ("Non-Farm Payroll", "Unemployment Rate %", "Weekly Jobless Claims",
               "ADP Employment Change", "JOLTS Job Openings")
GROUP_COLUMNS = {
    "growth": ("gdp", "mpmi", "spmi", "retail", "cnsmr"),
    "inflation": ("cpi", "ppi", "pce", "rates"),
    "jobs": ("nfp", "urate", "claims", "adp", "jolts"),
}
GROUP_SECTION = {"growth": "eco_growth", "inflation": "inflation", "jobs": "jobs_market"}
GROUP_VERY_AT = {"growth": 2, "inflation": 3, "jobs": 2}

# Reference display name -> the clone row that carries it. Currency indexes are
# Top-Setups-only synthetic rows; US-DOLLAR is the DXY catalog row.
ROW_SYMBOL = {
    "AU-DOLLAR": "AU-DOLLAR", "CA-DOLLAR": "CA-DOLLAR", "CH-FRANC": "CH-FRANC",
    "EURO": "EURO", "GB-POUND": "GB-POUND", "JP-YEN": "JP-YEN", "NZ-DOLLAR": "NZ-DOLLAR",
    "US-DOLLAR": "DXY",
    "BITCOIN": "BTCUSD", "ETHEREUM": "ETHUSD", "GOLD": "XAUUSD", "SILVER": "XAGUSD",
    "COPPER": "COPPER", "NATGAS": "NATGAS", "USOIL": "USOIL",
    "DAX": "GER40", "DOW": "US30", "NASDAQ": "NAS100", "SPX500": "US500",
    "RUSSELL": "RUSSELL", "UK100": "UK100", "CHINA50": "CHINA50",
    "NIKKEI": "JPN225", "US10T": "US10Y", "PLATINUM": "PLATINUM",
}
CURRENCY_INDEX_SPOT = {
    "AU-DOLLAR": "AUDUSD", "CA-DOLLAR": "USDCAD", "CH-FRANC": "USDCHF",
    "EURO": "EURUSD", "GB-POUND": "GBPUSD", "JP-YEN": "USDJPY", "NZ-DOLLAR": "NZDUSD",
}
CATALOG_ROW = {name: symbol for name, symbol in ROW_SYMBOL.items() if name not in CURRENCY_INDEX_SPOT}


# The session the capture describes: bars from this date on were written after
# (or during) it — the 22/10 daily bars landed mid-session — and must never
# move a pin (D-04, §8 of the register). Same discipline as the Technical
# Scanners' ``before=`` (D-35): a pin reads the data the print could see.
CAPTURE_CUTOFF = date(2026, 10, 22)


@pytest.fixture(scope="module", autouse=True)
def bars_before_the_capture():
    """Every stored-bar read in this module stops at the capture's session."""
    original = history_store.daily_sample

    def _cut(symbol, min_rows=30, before=None):
        return original(symbol, min_rows=min_rows, before=before or CAPTURE_CUTOFF)

    with mock.patch.object(history_store, "daily_sample", _cut):
        yield


def _word(value: int | None) -> str | None:
    if value is None:
        return None
    return "Bullish" if value > 0 else "Bearish" if value < 0 else "Neutral"


def _chip(value: int | None, very_at: int) -> str | None:
    if value is None:
        return None
    if value >= very_at:
        return "Very Bullish"
    if value > 0:
        return "Bullish"
    if value == 0:
        return "Neutral"
    if value > -very_at:
        return "Bearish"
    return "Very Bearish"


def _sum(values) -> int:
    return sum(value for value in values if value is not None)


@pytest.fixture(scope="module")
def table() -> dict:
    """The one Top Setups table (54 rows), computed in the suite's fixture mode."""
    return scorecard_service.get_top_setups(limit=500, refresh=True)


@pytest.fixture(scope="module")
def rows(table) -> dict[str, dict]:
    return {row["symbol"]: row for row in table["rows"]}


# --- corpus shape -------------------------------------------------------------


def test_the_corpus_is_25_captures_one_per_asset() -> None:
    assert CAPTURE["contract"] == "edgefinder-asset-scorecard-reference/v1"
    assert CAPTURE["capture_count"] == 25
    assert CAPTURE["unique_assets"] == 25
    assert CAPTURE["duplicates"] == []
    assert CAPTURE["captured_window"] == "2026-10-22T20:19:37..20:28:49"
    assert set(ASSETS) == set(CAPTURE["canonical_symbols"])
    for name, asset in ASSETS.items():
        assert asset["captured_at"].startswith("2026-10-22T20:"), name
        assert asset["data_last_updated"].startswith("10/22/2026"), name


def test_every_capture_has_the_full_widget_set() -> None:
    for name, asset in ASSETS.items():
        assert tuple(asset["scores"]) == ("Total Score", "Technical Score", "Sentiment Score", "ECO Score"), name
        assert tuple(asset["sections"]) == (
            "technical_signal", "trend_reading", "seasonality", "sentiment_bias", "cot_data",
            "cot_net", "cot_change", "eco_growth", "inflation", "jobs_market"), name
        assert tuple(asset["growth"]) == GROWTH_LABELS, name
        assert tuple(asset["inflation"]) == INFLATION_LABELS, name
        assert tuple(asset["macro_rows"]) == MACRO_LABELS, name
        assert set(asset["cot"]) >= {"long", "short", "change", "date", "date_color"}, name
        assert set(asset["crowd"]) >= {"long", "short"}, name
        assert len(asset["score_history"]["values"]) == 60, name
        assert len(asset["score_history"]["dates"]) == 60, name
    for label in MACRO_LABELS:
        assert CAPTURE["macro_label_counts"][label] == 25, label


# --- the reference's own arithmetic ------------------------------------------


def test_the_reference_score_is_directional_votes_not_chip_magnitude() -> None:
    """Total = Technical + Sentiment + ECO; each section = its printed votes.

    "Very Bullish/Bearish" is a word about strength; it carries ONE vote. The
    measured identities are the reference's own, and the two exports that break
    them stay counted as broken.
    """
    matches = Counter()
    for name, asset in ASSETS.items():
        identity = asset["identity"]
        for group in ("technical_marks", "sentiment_marks", "growth_marks",
                      "inflation_marks", "jobs_marks"):
            assert set(identity[group].values()) - {None} <= {-1, 0, 1}, (name, group)
        assert identity["technical"] == _sum(identity["technical_marks"].values()), name
        assert identity["sentiment"] == _sum(identity["sentiment_marks"].values()), name
        assert identity["growth"] == _sum(identity["growth_marks"].values()), name
        assert identity["inflation"] == _sum(identity["inflation_marks"].values()), name
        assert identity["jobs"] == _sum(identity["jobs_marks"].values()), name
        assert identity["eco"] == identity["growth"] + identity["inflation"] + identity["jobs"], name
        calculated_total = identity["technical"] + identity["sentiment"] + identity["eco"]
        matches["total_is_section_sum"] += calculated_total == asset["scores"]["Total Score"]
        matches["technical_matches"] += identity["technical"] == asset["scores"]["Technical Score"]
        matches["sentiment_matches"] += identity["sentiment"] == asset["scores"]["Sentiment Score"]
        matches["eco_matches"] += identity["eco"] == asset["scores"]["ECO Score"]
        for group, labels in (
            ("growth", GROWTH_LABELS), ("inflation", INFLATION_LABELS), ("jobs", JOBS_LABELS)
        ):
            marks = identity[f"{group}_marks"]
            chip = asset["sections"][GROUP_SECTION[group]]
            matches[f"{group}_chip_matches"] += _chip(_sum(marks[label] for label in labels),
                                                     GROUP_VERY_AT[group]) == chip
        cot = _word(_sum(identity["sentiment_marks"][label] for label in
                         ("COT Net Positioning", "COT Weekly Change")))
        matches["cot_chip_matches"] += cot == asset["sections"]["cot_data"]

    assert dict(matches) == {key: value for key, value in CAPTURE["identities"].items() if key != "assets"}
    assert matches["total_is_section_sum"] == 23
    assert matches["technical_matches"] == 25
    assert matches["sentiment_matches"] == 24
    assert matches["eco_matches"] == 25
    assert matches["growth_chip_matches"] == 25
    assert matches["inflation_chip_matches"] == 25
    assert matches["jobs_chip_matches"] == 25
    assert matches["cot_chip_matches"] == 24


def test_the_group_chip_bands_are_the_measured_reference_rule() -> None:
    """Growth/jobs turn "Very" at ±2; inflation only at ±3. Measured 25/25."""
    assert "2 or more" in CAPTURE["chip_rules"]["growth"]
    assert "3 or more" in CAPTURE["chip_rules"]["inflation"]
    for name, asset in ASSETS.items():
        assert asset["sections"]["eco_growth"] == _chip(asset["identity"]["growth"], 2), name
        assert asset["sections"]["inflation"] == _chip(asset["identity"]["inflation"], 3), name
        assert asset["sections"]["jobs_market"] == _chip(asset["identity"]["jobs"], 2), name
    # The clone applies the same bands to the section rows it prints.
    assert scorecard_service._section_verdict(2, very_at=2) == "Very Bullish"
    assert scorecard_service._section_verdict(-2, very_at=2) == "Very Bearish"
    assert scorecard_service._section_verdict(2, very_at=3) == "Bullish"
    assert scorecard_service._section_verdict(-3, very_at=3) == "Very Bearish"


def test_the_reference_disagreements_are_pinned_verbatim() -> None:
    """CHINA50 and JP-YEN disagree with themselves; the values stay as printed."""
    china = ASSETS["CHINA50"]
    assert CAPTURE["anomalies"]["CHINA50"]["failed"] == [
        "cot_chip_matches", "sentiment_matches", "total_is_section_sum"]
    assert china["scores"] == {
        "Total Score": 0, "Technical Score": -3, "Sentiment Score": -1, "ECO Score": 4}
    assert china["identity"]["sentiment"] == -2
    assert china["sections"]["cot_data"] == "Neutral" and china["identity"]["sentiment_marks"]["COT Net Positioning"] == -1
    assert china["cot"]["change_value"] is None and china["sections"]["cot_change"] == "Neutral"
    assert china["identity"]["total"] == -1

    yen = ASSETS["JP-YEN"]
    assert CAPTURE["anomalies"]["JP-YEN"]["failed"] == ["total_is_section_sum"]
    assert yen["scores"] == {
        "Total Score": -2, "Technical Score": 1, "Sentiment Score": 0, "ECO Score": -2}
    assert yen["identity"]["total"] == -1
    assert (yen["identity"]["technical"], yen["identity"]["sentiment"], yen["identity"]["eco"]) == (1, 0, -2)


def test_the_score_history_is_sixty_days_with_five_pinned_blank_pairs() -> None:
    blanks = {"BITCOIN", "CHINA50", "NATGAS", "RUSSELL", "US-DOLLAR"}
    for name, asset in ASSETS.items():
        history = asset["score_history"]
        assert history["dates"][0] == "2026-08-23" and history["dates"][-1] == "2026-10-21", name
        assert len(history["dates"]) == len(history["values"]) == 60, name
        assert history["missing_values"] == ([6, 7] if name in blanks else []), name
        for index, value in enumerate(history["values"]):
            assert (value is None) == (index in history["missing_values"]), (name, index)


def test_the_clone_scorecard_history_window_is_the_reference_sixty_days() -> None:
    """D-54, resolved: the reference plots 60 daily bars ending the day before
    the capture; the pack serves the same 60 dated slots (gaps kept) from the
    one stored score, and the canvas draws that block, not a 30-point slice."""
    from datetime import date

    from api import fx_scorecard_service, scorecard_service

    assert scorecard_service.ASSET_HISTORY_DAYS == 60
    assert {len(asset["score_history"]["dates"]) for asset in ASSETS.values()} == {60}
    assert {asset["score_history"]["dates"][-1] for asset in ASSETS.values()} == {"2026-10-21"}
    slots = fx_scorecard_service.score_history("XAUUSD", date(2026, 10, 22), scorecard_service.ASSET_HISTORY_DAYS)
    assert (len(slots), slots[0]["date"], slots[-1]["date"]) == (60, "2026-08-23", "2026-10-21")
    scorecard = (ROOT / "src" / "Scorecard.jsx").read_text(encoding="utf-8")
    assert "history={pack.score_history}" in scorecard
    assert ".slice(-30)" not in scorecard


# --- one record per asset: the Top Setups row --------------------------------


def test_the_asset_scorecard_pack_is_the_top_setups_row(rows) -> None:
    for name, symbol in CATALOG_ROW.items():
        row = rows[symbol]
        pack = scorecard_service.get_scorecard_pack(symbol)
        split = pack["score_split"]
        assert pack["symbol"] == symbol, name
        assert split["score_source"] == "top_setups_row", name
        assert (split["technical"], split["sentiment"], split["eco"], split["total"]) == (
            row["technical_score"], row["sentiment_score"], row["eco_score"], row["score"]), name
        assert pack["edgefinder"]["score"] == row["score"], name
        assert pack["reference_sections"] == {
            "Technicals": row["technical_score"],
            "Institutional activity": row["cells"]["cot"]["value"],
            "Crowd sentiment signal": row["cells"]["crowd"]["value"],
            "Economic growth": row["growth_score"],
            "Inflation": row["inflation_score"],
            "Jobs market": row["jobs_score"],
        }, name
        assert split["marks"]["technical"] == {
            "4H / Daily Chart Trend": row["cells"]["trend"]["value"],
            "Seasonality Trend": row["cells"]["seasonality"]["value"],
        }, name
        assert split["marks"]["sentiment"] == {
            "COT - Net Positioning": row["cells"]["cot"]["components"]["net"],
            "COT - Latest Change": row["cells"]["cot"]["components"]["change"],
            "Crowd sentiment signal": row["cells"]["crowd"]["value"],
        }, name

        # Every widget on the canvas is the row's own input, never a second book.
        base = (row["inputs"]["cot"] or {}).get("base") or {}
        assert pack["cot"]["long_share_pct"] == base.get("long_pct"), name
        assert pack["cot"]["short_share_pct"] == base.get("short_pct"), name
        assert pack["cot"]["change_pct"] == base.get("net_pct_change"), name
        assert pack["cot"]["net_noncommercial"] == base.get("net_position"), name
        assert pack["crowd_sentiment"]["long_pct"] == row["inputs"]["crowd"]["long_pct"], name
        assert pack["crowd_sentiment"]["short_pct"] == row["inputs"]["crowd"]["short_pct"], name
        assert pack["crowd_sentiment"]["bias"] == row["inputs"]["crowd"]["bias"], name
        assert pack["technical_signal"]["signal"] == row["inputs"]["trend"]["signal"], name
        assert pack["seasonality_signal"]["seasonality_signal"] == row["inputs"]["seasonality"]["seasonality_signal"], name

        # The three macro group bars use the reference's own "Very" bands.
        verdicts = {item["label"]: item["verdict"] for item in pack["summary_verdict"]["rows"]}
        assert verdicts["Economic growth"] == scorecard_service._section_verdict(row["growth_score"], very_at=2), name
        assert verdicts["Inflation"] == scorecard_service._section_verdict(row["inflation_score"], very_at=3), name
        assert verdicts["Jobs market"] == scorecard_service._section_verdict(row["jobs_score"], very_at=2), name

        if row["asset_class"] == "forex":
            fx = pack["fx_scorecard"]
            assert fx is not None, name
            assert fx["bias"]["total"] == row["score"], name
            assert fx["identity"]["holds"] is True, name


def test_the_score_history_writer_stores_the_table_score(monkeypatch, rows) -> None:
    from jobs import persist_daily

    for symbol in ("XAUUSD", "EURUSD", "CHINA50"):
        stored: dict = {}
        monkeypatch.setattr(
            persist_daily.history_store, "append_score_snapshot_once",
            lambda symbol, score, calculated_at, model_version="edgefinder-v0", reference_score=None:
            stored.update(symbol=symbol, reference_score=reference_score),
        )
        persist_daily._persist_score(symbol)
        assert stored == {"symbol": symbol, "reference_score": rows[symbol]["score"]}
        assert scorecard_service.reference_score_for(symbol) == rows[symbol]["score"]


def test_currency_index_rows_are_served_as_themselves(rows) -> None:
    """D-52, resolved: the seven reference currency indexes are Asset Scorecard
    assets of their own (8 of the 25 captures, with US-DOLLAR = DXY).

    ``api.aliases`` still resolves their names to the USD spot pair for the
    price/history routes (the index owns no price series), but the Asset
    Scorecard serves the synthetic index row the Top Setups table carries ?
    never the pair's row under the index's name.
    """
    for name, spot in CURRENCY_INDEX_SPOT.items():
        index_row = scorecard_service.edgefinder_row(name)
        assert index_row is not None and index_row["asset_class"] == "currency_index", name
        assert aliases.resolve(name) == spot, name
        assert spot in rows and rows[spot]["score"] is not None, name
        pack = scorecard_service.get_scorecard_pack(name)
        assert (pack["symbol"], pack["asset_class"]) == (name, "currency_index"), name
        assert pack["edgefinder"]["score"] == index_row["score"] == pack["score_split"]["total"], name


def test_the_api_serves_the_index_row_for_a_currency_index_name() -> None:
    response = TestClient(app).get("/api/assets/EURO/scorecard-pack")
    assert response.status_code == 200
    payload = response.json()
    assert payload["symbol"] == "EURO"
    assert payload["edgefinder"]["score"] == scorecard_service.edgefinder_row("EURO")["score"]

def test_a_persisted_table_without_row_inputs_is_ignored(monkeypatch, tmp_path) -> None:
    """D-53: old tables cannot pair new marks with the pack's old widgets."""
    from data import history as history_module

    monkeypatch.setattr(history_module, "_DAILY_DIR", tmp_path / "score_history")
    key = "live=False|symbols=ALL"
    path = tmp_path / "top_setups.json"

    path.write_text(json.dumps({"key": key, "payload": {"rows": [{"symbol": "EURUSD"}]}}),
                    encoding="utf-8")
    assert scorecard_service._top_setups_persisted(key) is None

    payload = {"rows": [{"symbol": "EURUSD", "inputs": {}}]}
    path.write_text(json.dumps({"key": key, "payload": payload}), encoding="utf-8")
    assert scorecard_service._top_setups_persisted(key) == payload


# --- measured parity ----------------------------------------------------------


def _parity_counts(rows: dict[str, dict]) -> dict[str, tuple[int, int]]:
    counts: Counter = Counter()
    totals: Counter = Counter()
    for name, asset in ASSETS.items():
        row = rows[ROW_SYMBOL[name]]
        identity = asset["identity"]
        for panel_key, clone_key in (
            ("Total Score", "score"), ("Technical Score", "technical_score"),
            ("Sentiment Score", "sentiment_score"), ("ECO Score", "eco_score"),
        ):
            totals[panel_key] += 1
            counts[panel_key] += asset["scores"][panel_key] == row[clone_key]
        for group, keys in GROUP_COLUMNS.items():
            reference_sum = _sum(identity[f"{group}_marks"].values())
            totals[f"{group}_sum"] += 1
            counts[f"{group}_sum"] += row[f"{group}_score"] == reference_sum
            totals[f"{group}_word"] += 1
            counts[f"{group}_word"] += _chip(row[f"{group}_score"], GROUP_VERY_AT[group]) == asset["sections"][GROUP_SECTION[group]]
        comparisons = {
            "trend_word": (_word(row["cells"]["trend"]["value"]), asset["sections"]["trend_reading"]),
            "trend_mark": (row["cells"]["trend"]["value"], identity["technical_marks"]["Trend reading"]),
            "seasonality_word": (_word(row["cells"]["seasonality"]["value"]), asset["sections"]["seasonality"]),
            "cot_word": (_word(row["cells"]["cot"]["value"]), asset["sections"]["cot_data"]),
            "cot_net": (row["cells"]["cot"]["components"]["net"], identity["sentiment_marks"]["COT Net Positioning"]),
            "cot_change": (row["cells"]["cot"]["components"]["change"], identity["sentiment_marks"]["COT Weekly Change"]),
            "crowd_mark": (row["cells"]["crowd"]["value"], identity["sentiment_marks"]["Sentiment Bias"]),
        }
        for key, (clone, reference) in comparisons.items():
            totals[key] += 1
            counts[key] += clone == reference
        base = (row["inputs"]["cot"] or {}).get("base") or {}
        if asset["cot"]["long_value"] is not None:
            totals["cot_book"] += 1
            counts["cot_book"] += (
                base.get("long_pct") == asset["cot"]["long_value"]
                and base.get("short_pct") == asset["cot"]["short_value"])
        crowd = row["inputs"]["crowd"]
        if asset["crowd"]["long_value"] is not None:
            totals["crowd_book"] += 1
            counts["crowd_book"] += (
                crowd.get("long_pct") == asset["crowd"]["long_value"]
                and crowd.get("short_pct") == asset["crowd"]["short_value"])
        macro_labels = {
            "gdp": "GDP", "mpmi": "Manufacturing PMI", "spmi": "Services PMI",
            "retail": "Retail Sales", "cnsmr": "Consumer Confid.", "cpi": "CPI YoY",
            "ppi": "PPI YoY", "pce": "PCE YoY", "rates": "Interest Rates",
            "nfp": "Non-Farm Payroll", "urate": "Unemployment Rate %",
            "claims": "Weekly Jobless Claims", "adp": "ADP Employment Change",
            "jolts": "JOLTS Job Openings",
        }
        for group, keys in GROUP_COLUMNS.items():
            labels = dict(zip(keys, (macro_labels[key] for key in keys)))
            for key, label in labels.items():
                reference = identity[f"{group}_marks"].get(label)
                if reference is not None:
                    totals["macro"] += 1
                    counts["macro"] += row["cells"][key]["value"] == reference
    return {key: (counts[key], totals[key]) for key in totals}


def test_the_fixture_mode_parity_of_the_model_readings(rows) -> None:
    """The clone's stable residue against the 25 reference captures.

    The suite runs in fixture mode, where the macro rows are labelled development
    data, so this pins the readings that do not depend on that vintage: the
    technical model, trend/seasonality/COT words and the two books. The books
    and the COT words read frozen sources (the FXSSI book and the reference's
    own CFTC report week, ``fixtures/cot_reference/cftc_rows.json``) — the live
    CFTC roll of 23/10 moved cot_word 24→11 and cot_book 22/23→0/23 before the
    feed was frozen (D-53). The live
    audit (total, groups, macro and crowd mark) is dated in
    ``docs/PARITY_REGISTER.md`` and reproducible with
    ``scripts/audit_asset_scorecard_parity.py``; it is not estimated here. A zero
    is a measurement, not an absence of comparison.
    """
    counts = _parity_counts(rows)
    assert {
        key: counts[key] for key in (
            "Technical Score", "trend_word", "trend_mark", "seasonality_word",
            "cot_word", "cot_net", "cot_change", "cot_book", "crowd_book",
        )
    } == {
        # Technical Score 14 → 18 and trend_mark 7 → 2 are the ±2 threshold at
        # 0.4 % (D-04/D-51): the clone's trend now grades the marks the
        # reference's three-mark panel sums, and the ±2-vs-±1 offset that used
        # to compensate it lands on fewer panels. The trend *words* do not
        # move (the reading is unchanged), and D-53 carries the trajectory.
        "Technical Score": (18, 25),
        "trend_word": (22, 25),
        "trend_mark": (2, 25),
        "seasonality_word": (22, 25),
        "cot_word": (24, 25),
        "cot_net": (24, 25),
        "cot_change": (23, 25),
        "cot_book": (22, 23),
        "crowd_book": (0, 22),
    }


def test_the_clone_group_scores_are_the_sum_of_their_own_cells(rows) -> None:
    """One arithmetic in the clone: a group is its five/four printed cells."""
    for name, symbol in ROW_SYMBOL.items():
        row = rows[symbol]
        for group, keys in GROUP_COLUMNS.items():
            assert row[f"{group}_score"] == sum(
                row["cells"][key]["value"] or 0 for key in keys
            ), (name, group)


def test_the_clone_prints_two_technical_marks_where_the_reference_prints_three(rows) -> None:
    """D-51: the reference's extra "Technical Signal" has no clone counterpart.

    The Top Setups technical score is trend + seasonality; the Asset Scorecard's
    third mark is a structural addition of the reference page, not a second
    arithmetic to copy. The matching panels are an **offset**, not an absent
    signal: the clone's trend is ±2 where the reference normalizes it to ±1, and
    the extra ±1 vote compensates. Only EURO has a zero extra vote, with both
    trends at +1. The count (18 since the ±2 threshold moved to 0.4 %, D-51)
    is measured, not estimated: any trend rule change moves it.
    """
    for asset in ASSETS.values():
        assert set(asset["identity"]["technical_marks"]) == {
            "Technical Signal", "Trend reading", "Seasonality"}
    for name, symbol in CATALOG_ROW.items():
        row = rows[symbol]
        split = scorecard_service.get_scorecard_pack(symbol)["score_split"]
        assert set(split["marks"]["technical"]) == {
            "4H / Daily Chart Trend", "Seasonality Trend"}, name
        assert split["technical"] == (
            row["cells"]["trend"]["value"] + row["cells"]["seasonality"]["value"]), name

    matching = 0
    zero_extra = 0
    for name, symbol in ROW_SYMBOL.items():
        asset = ASSETS[name]
        row = rows[symbol]
        if asset["scores"]["Technical Score"] != row["technical_score"]:
            continue
        matching += 1
        marks = asset["identity"]["technical_marks"]
        assert asset["scores"]["Technical Score"] == (
            marks["Technical Signal"] + marks["Trend reading"] + marks["Seasonality"]), name
        assert row["technical_score"] == (
            row["cells"]["trend"]["value"] + row["cells"]["seasonality"]["value"]), name
        assert marks["Technical Signal"] == (
            row["cells"]["trend"]["value"] - marks["Trend reading"]), name
        zero_extra += marks["Technical Signal"] == 0
    assert matching == 18
    assert zero_extra == 1


def test_the_0618_snapshot_is_a_second_print_of_the_same_universe() -> None:
    """The 06:18 matrix carries every Asset Scorecard asset and its own arithmetic.

    The Asset Scorecard captures are 14 hours later, so cell equality is not an
    identity between the two prints; the row shape and Score = Σ 18 are.
    """
    assert set(TOP_SETUPS["columns"]) == {
        "trend", "seasonality", "cot", "crowd", "gdp", "mpmi", "spmi", "retail",
        "cnsmr", "cpi", "ppi", "pce", "rates", "nfp", "urate", "claims", "adp", "jolts"}
    for name in ASSETS:
        snapshot = TOP_SETUPS["rows"][name]
        assert snapshot["score"] == sum(snapshot[key] for key in TOP_SETUPS["columns"]), name
