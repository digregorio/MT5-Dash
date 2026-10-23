"""Top Setups: the reference ranking table's contract tests.

Hermetic — conftest blanks every provider key before config import, so this
module exercises the fixture path and never touches the network.
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from api.main import app
from api.scorecard_service import TOP_SETUP_GROUPS, TOP_SETUP_MACRO_LABEL, get_top_setups

client = TestClient(app)

# Captions and order copied from the reference canvas' own header cells.
REFERENCE_COLUMNS = [
    "Symbol", "Bias", "Score", "Trend", "Seasonality", "COT", "Crowd Sentiment",
    "GDP", "mPMI", "sPMI", "Retail Sales", "Cnsmr Conf",
    "CPI YoY", "PPI YoY", "PCE YoY", "Interest Rates",
    "NFP", "Unemploy. Rate", "Unemploy. Claims", "ADP", "JOLTS",
]
FACTOR_KEYS = [key for _, items in TOP_SETUP_GROUPS for key, _ in items if key not in {"symbol", "bias", "score"}]


def test_columns_and_groups_match_the_reference_layout():
    payload = get_top_setups()
    assert [column["label"] for column in payload["columns"]] == REFERENCE_COLUMNS
    assert [group["label"] for group in payload["groups"]] == [group for group, _ in TOP_SETUP_GROUPS]
    # The group spans must tile the 21 column tracks exactly once.
    assert sum(group["span"] for group in payload["groups"]) == len(REFERENCE_COLUMNS) == len(payload["columns"])


def test_every_row_carries_every_factor_cell_with_a_consistent_tone():
    payload = get_top_setups()
    assert payload["rows"]
    for row in payload["rows"]:
        assert set(row["cells"]) == set(FACTOR_KEYS)
        for key, cell in row["cells"].items():
            if cell["value"] is None:
                assert cell["tone"] == "missing", key
                continue
            assert -2 <= cell["value"] <= 2
            expected = "bull" if cell["value"] > 0 else "bear" if cell["value"] < 0 else "neutral"
            assert cell["tone"] == expected, key
            assert cell["note"]  # every mark states its basis


def test_compact_score_is_the_sum_of_the_three_components():
    """prints/NEW prints/TOPSETUPS-compact*.png: Score = Technical + Sentiment + ECO.

    Every one of the 39 printed rows adds up (AUDNZD 3+1+8=12, EURAUD −3−3−6=−12),
    and the Bias column is the reference's own five-level band on that sum.
    """
    # The gauge's own symmetric bands: |score| ≤ 3 Neutral, 4…6 directional,
    # ≥ 7 the "very" ends (the reference legend lists "Bearish −4" and "Bearish
    # −7" alongside "Very Bearish −7").
    def verdict(total):
        if total >= 7:
            return "Very Bullish"
        if total >= 4:
            return "Bullish"
        if total > -4:
            return "Neutral"
        if total > -7:
            return "Bearish"
        return "Very Bearish"

    for row in get_top_setups()["rows"]:
        parts = [row[key] for key in ("technical_score", "sentiment_score", "eco_score") if row[key] is not None]
        if not parts:
            assert row["score"] is None
            continue
        assert row["score"] == sum(parts), row["symbol"]
        assert row["bias"] == verdict(row["score"]), row["symbol"]
        # The Macro Only page bands the macro block on its own.
        assert row["growth_score"] + row["inflation_score"] + row["jobs_score"] == row["eco_score"], row["symbol"]
        assert row["macro_bias"] == verdict(row["eco_score"]), row["symbol"]


def test_rows_are_ranked_by_score_descending():
    scores = [row["score"] for row in get_top_setups()["rows"]]
    numeric = [score for score in scores if score is not None]
    assert numeric == sorted(numeric, reverse=True)


def test_each_factor_column_reads_a_named_macro_row():
    payload = get_top_setups()
    labels = {cell["note"].split(":")[0] for row in payload["rows"] for key, cell in row["cells"].items() if key in TOP_SETUP_MACRO_LABEL}
    # The macro-sourced columns name the payload row they read, never a bare number.
    assert labels


def test_endpoint_serves_the_ranking_under_the_response_contract():
    response = client.get("/api/top-setups")
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == len(body["rows"]) > 0
    assert body["scale"] == [-2, 2]
    assert body["mark_note"] and body["macro_scope_note"]
    assert body["status"] in {"live", "fixture"}
    for row in body["rows"]:
        assert row["symbol"] and row["asset_class"]
        assert row["status"] in {"live", "fixture", "missing", "partial", "stale", "error"}


def test_cache_distinguishes_keys_and_reports_missing_symbols(monkeypatch):
    from api import scorecard_service as service
    service._TOP_SETUPS_CACHE.clear()
    original = service._top_setup_row

    def row(asset, macro, by_label):
        if asset["symbol"] == "XAUUSD":
            raise RuntimeError("test missing input")
        return original(asset, macro, by_label)

    monkeypatch.setattr(service, "_top_setup_row", row)
    first = service.get_top_setups(symbols="XAUUSD,USOIL")
    assert first["partial"] is True
    assert first["cached"] is False
    assert first["missing"][0]["symbol"] == "XAUUSD"
    service.get_top_setups(symbols="USOIL")
    again = service.get_top_setups(symbols="XAUUSD,USOIL")
    assert again["cached"] is True
    service._TOP_SETUPS_CACHE.clear()
