"""One record per asset: every page that prints an asset's EdgeFinder reading
reads the asset's row of the one shared Top Setups table.

The reference shows the identities (tests/test_forex_scorecard_reference.py and
the 07/09 GOLD Asset Scorecard = its Top Setups row): the Forex Scorecard cards
are the row's group sums, its gauge and Symbol list the row's score, the Asset
Scorecard's Total = Technical + Sentiment + ECO of the same row. This module
pins the clone to them through its real code path (hermetic: conftest keeps the
suite in fixture mode and serves the frozen FXSSI book), and pins the
single-source rules that keep them true: one crowd adapter and rule, one
volatility function, one score-history writer and metric.
"""
from __future__ import annotations

from datetime import date

from fastapi.testclient import TestClient

from api import crowd_service, currency_marks, fx_scorecard_service, scorecard_service, technical_scanners_service
from api.main import app
from providers import sentiment

client = TestClient(app)


def _groups(row: dict) -> dict[str, int]:
    return {card: sum(row["cells"][key]["value"] for key in columns)
            for card, columns in fx_scorecard_service.CARD_GROUPS.items()}


def test_the_forex_cards_are_the_groups_of_the_same_table_row() -> None:
    table = scorecard_service.edgefinder_table()
    fx_rows = [row for row in table["rows"] if row["asset_class"] == "forex"]
    assert len(fx_rows) == 29
    for row in fx_rows:
        fx = fx_scorecard_service.fx_scorecard(row["symbol"], table)
        assert {card: value["mark"] for card, value in fx["cards"].items()} == _groups(row), row["symbol"]
        assert (fx["bias"]["total"], fx["bias"]["word"]) == (row["score"], row["bias"])
        assert fx["identity"] == {"six_card_sum": row["score"], "total": row["score"], "holds": True}
        # The Symbol list is the same table's forex rows, in its order, with its scores.
        assert [(item["symbol"], item["score"]) for item in fx["leaderboard"]] == [
            (item["symbol"], item["score"]) for item in fx_rows]
    # Nothing outside the forex rows gets a Forex Scorecard.
    other = next(row for row in table["rows"] if row["asset_class"] != "forex")
    assert fx_scorecard_service.fx_scorecard(other["symbol"], table) is None


def test_the_api_serves_one_record_for_a_pair_on_every_page() -> None:
    rows = {row["symbol"]: row for row in client.get("/api/top-setups", params={"limit": 100}).json()["rows"]}
    for symbol in ("EURUSD", "GBPJPY", "USDCAD"):
        pack = client.get(f"/api/assets/{symbol}/scorecard-pack").json()
        row = rows[symbol]
        assert pack["edgefinder"]["score"] == row["score"]
        split = pack["score_split"]
        assert split["score_source"] == "top_setups_row"
        # Asset Scorecard: Total = Technical + Sentiment + ECO of the row.
        assert (split["technical"], split["sentiment"], split["eco"], split["total"]) == (
            row["technical_score"], row["sentiment_score"], row["eco_score"], row["score"])
        assert (pack["total_score"]["total"], pack["total_score"]["verdict"]) == (row["score"], row["bias"])
        sections = pack["reference_sections"]
        assert sections == {
            "Technicals": row["technical_score"], "Institutional activity": row["cells"]["cot"]["value"],
            "Crowd sentiment signal": row["cells"]["crowd"]["value"], "Economic growth": row["growth_score"],
            "Inflation": row["inflation_score"], "Jobs market": row["jobs_score"],
        }
        # The trend / seasonality / COT / crowd chips are the row's own votes.
        marks = split["marks"]
        assert marks["technical"] == {"4H / Daily Chart Trend": row["cells"]["trend"]["value"],
                                      "Seasonality Trend": row["cells"]["seasonality"]["value"]}
        assert marks["sentiment"]["Crowd sentiment signal"] == row["cells"]["crowd"]["value"]
        assert (marks["sentiment"]["COT - Net Positioning"], marks["sentiment"]["COT - Latest Change"]) == (
            row["cells"]["cot"]["components"]["net"], row["cells"]["cot"]["components"]["change"])
        # Every macro chip is the row's cell for that column.
        key_of = {label: key for key, label in currency_marks.COLUMN_LABELS.items()}
        macro_rows = [item for item in pack["macro_groups"]["rows"] if item["label"] in key_of]
        assert len(macro_rows) == 14
        assert all(item["edgefinder_mark"] == row["cells"][key_of[item["label"]]]["value"] for item in macro_rows)
        # The Forex Scorecard canvas travels in the same pack, from the same row.
        fx = pack["fx_scorecard"]
        assert {card: value["mark"] for card, value in fx["cards"].items()} == _groups(row)
        assert fx["bias"]["total"] == row["score"]


def test_the_cot_cell_carries_the_votes_the_scorecards_print() -> None:
    table = scorecard_service.edgefinder_table()
    for row in table["rows"]:
        components = row["cells"]["cot"]["components"]
        assert set(components) == {"net", "change"}, row["symbol"]
        assert all(vote in (-1, 0, 1, None) for vote in components.values()), row["symbol"]


def test_score_history_is_the_stored_top_setups_score_one_slot_per_day(monkeypatch) -> None:
    entries = [
        {"calculated_at": "2026-10-19T10:00:00+00:00", "score": 1.2, "reference_score": 1},
        {"calculated_at": "2026-10-19T20:00:00+00:00", "score": 1.4, "reference_score": 3},
        # A composite-only snapshot is not an EdgeFinder score: no bar.
        {"calculated_at": "2026-10-20T05:00:00+00:00", "score": 1.5},
        {"calculated_at": "2026-10-21T12:00:00+00:00", "score": 0.9, "reference_score": -2},
        # The current day is the gauge, not a bar (the reference ends at the day before).
        {"calculated_at": "2026-10-22T04:00:00+00:00", "score": 0.9, "reference_score": 5},
    ]
    monkeypatch.setattr(fx_scorecard_service.history_store, "read_score_history", lambda symbol, limit=60: entries)
    slots = fx_scorecard_service.score_history("EURUSD", date(2026, 10, 22))
    assert len(slots) == 30
    assert (slots[0]["date"], slots[-1]["date"]) == ("2026-09-22", "2026-10-21")
    printed = {slot["date"]: slot["score"] for slot in slots if slot["score"] is not None}
    # The last snapshot of a day wins; a day without one stays empty (never carried forward).
    assert printed == {"2026-10-19": 3, "2026-10-21": -2}


def test_the_history_writer_stores_the_score_the_table_prints(monkeypatch) -> None:
    from jobs import persist_daily

    table = scorecard_service.edgefinder_table()
    row = next(item for item in table["rows"] if item["symbol"] == "EURUSD")
    stored = {}
    monkeypatch.setattr(persist_daily.history_store, "append_score_snapshot_once",
                        lambda symbol, score, calculated_at, model_version="edgefinder-v0", reference_score=None:
                        stored.update(symbol=symbol, reference_score=reference_score))
    persist_daily._persist_score("EURUSD")
    assert stored == {"symbol": "EURUSD", "reference_score": row["score"]}
    assert scorecard_service.reference_score_for("EURUSD") == row["score"]


def _daily_rows(bars: int = 300):
    """300 closes (the store's MIN_ROWS is 220): calm moves, then a busy last week."""
    from datetime import datetime, timedelta

    start, rows, value = datetime(2025, 12, 1), [], 1.1
    for index in range(bars):
        value *= 0.996 if index % 7 == 0 else 1.0011 + (0.002 if index > bars - 8 else 0.0)
        rows.append((start + timedelta(days=index), round(value, 5)))
    return rows


def test_volatility_is_the_heatmap_formula_for_the_same_symbol(monkeypatch) -> None:
    monkeypatch.setattr(technical_scanners_service.history_store, "daily_sample",
                        lambda symbol, min_rows=30, before=None: {"rows": _daily_rows(), "source": "test"})
    heatmap = technical_scanners_service.volatility_heatmap()
    labelled = [bar for bar in heatmap["bars"] if bar["symbol"] and bar["live"]]
    assert labelled
    before = technical_scanners_service._capture_date(heatmap["captured_at"])
    for bar in labelled:
        reading = technical_scanners_service.realized_volatility(bar["symbol"], before)
        assert reading["ratio_pct"] == bar["live"]["ratio_pct"], bar["symbol"]
        assert reading["avg_move_7d_pct"] == round(bar["live"]["short_avg_pct"], 2)
        assert reading["avg_move_90d_pct"] == round(bar["live"]["long_avg_pct"], 2)
    table = scorecard_service.edgefinder_table()
    fx = fx_scorecard_service.fx_scorecard("EURUSD", table)
    assert fx["volatility"] == technical_scanners_service.realized_volatility("EURUSD")
    assert fx["volatility"]["band"] == "High" and fx["volatility"]["seven_day_above"] is True


def test_the_volatility_band_cut_offs(monkeypatch) -> None:
    for ratio, band in ((1.06, "High"), (1.05, "Normal"), (1.0, "Normal"), (0.95, "Normal"), (0.94, "Low")):
        monkeypatch.setattr(technical_scanners_service, "_live_ratio", lambda symbol, before=None, r=ratio: {
            "symbol": symbol, "sample_end": "2026-10-21", "ratio_pct": round(r * 100, 2),
            "short_avg_pct": 0.2 * r, "long_avg_pct": 0.2, "ratio": r})
        assert technical_scanners_service.realized_volatility("EURUSD")["band"] == band, ratio


def test_one_crowd_adapter_and_one_contrarian_rule() -> None:
    assert scorecard_service._SENTIMENT is sentiment.shared_adapter()
    assert crowd_service._retail_adapter() is sentiment.shared_adapter()
    assert [sentiment.contrarian_bias(value) for value in (60.0, 59.9, 40.1, 40.0)] == [
        "Bearish", "Neutral", "Neutral", "Bullish"]
    # The Top Setups crowd cell and the scorecard pack read the same reading.
    table = scorecard_service.edgefinder_table()
    for symbol in ("EURUSD", "GBPJPY", "XAUUSD"):
        row = next(item for item in table["rows"] if item["symbol"] == symbol)
        reading = scorecard_service._crowd_sentiment(symbol)
        expected = {"Bullish": 1, "Bearish": -1, "Neutral": 0}.get(reading.get("bias"), 0)
        assert row["cells"]["crowd"]["value"] == expected, symbol
        assert row["inputs"]["crowd"]["long_pct"] == reading["long_pct"], symbol


def test_a_currency_index_reads_its_usd_pair_mirrored_for_the_quote_leg() -> None:
    for currency, pair, mirrored in (("EUR", "EURUSD", False), ("CHF", "USDCHF", True), ("JPY", "USDJPY", True)):
        pair_book = scorecard_service._crowd_sentiment(pair)
        index_book = scorecard_service._currency_crowd(currency)
        if pair_book.get("long_pct") is None:
            continue
        if mirrored:
            assert (index_book["long_pct"], index_book["short_pct"]) == (pair_book["short_pct"], pair_book["long_pct"])
            assert index_book["bias"] == scorecard_service._FLIP_READING[pair_book["bias"]]
            assert "mirrored for the quote leg" in index_book["source"]
        else:
            assert (index_book["long_pct"], index_book["bias"]) == (pair_book["long_pct"], pair_book["bias"])
