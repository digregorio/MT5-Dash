"""Hedging Pressure study (file 055) — spec gates as tests."""
from __future__ import annotations

from fastapi.testclient import TestClient

from api import hedging_pressure_service as hp
from api.main import app
from api.schemas import HedgingPressureHistoryResponse, HedgingPressureResponse

client = TestClient(app)


def test_hp_definition_and_missing_rule():
    assert hp.hedging_pressure(100, 0) == 1.0
    assert hp.hedging_pressure(0, 100) == 0.0
    assert hp.hedging_pressure(30, 70) == 0.3
    assert hp.hedging_pressure(0, 0) is None      # missing, never 0.5
    assert hp.hedging_pressure(None, 10) is None


def test_causal_uses_publication_not_snapshot():
    # Positions as of Tuesday 2026-09-08 are published Friday 2026-09-11.
    reports = [{"report_date": "2026-09-08", "published_date": "2026-09-11"}, {"report_date": "2026-09-01", "published_date": "2026-09-04"}]
    assert hp.latest_public_report(reports, "2026-09-10")["report_date"] == "2026-09-01"   # Friday print not yet public
    assert hp.latest_public_report(reports, "2026-09-11")["report_date"] == "2026-09-01"   # same day is not "before the fill"
    assert hp.latest_public_report(reports, "2026-09-12")["report_date"] == "2026-09-08"
    assert hp.latest_public_report(reports, "2026-09-01") is None


def test_double_sort_and_zero_cost_book():
    spec = {"A": 0.9, "B": 0.8, "C": 0.7, "D": 0.6, "E": 0.4, "F": 0.3, "G": 0.2, "H": 0.1}
    hedger = {"A": 0.1, "B": 0.5, "C": 0.6, "D": 0.2, "E": 0.7, "F": 0.95, "G": 0.5, "H": 0.9}
    sort = hp.double_sort(spec, hedger)
    # 8 names -> the quintile screen keeps percentile ranks <= 0.2 (two names per tail).
    assert sort["longs"] == ["A", "D"]       # upper half by spec HP AND bottom-quintile hedger HP
    assert sort["shorts"] == ["F", "H"]      # lower half by spec HP AND top-quintile hedger HP
    assert set(sort["flat"]) == {"B", "C", "E", "G"}
    weights = hp.zero_cost_weights(sort["longs"], sort["shorts"])
    assert abs(hp.gross(weights) - 1.0) < 1e-9
    assert hp.dollar_neutral(weights)
    assert weights["A"] == 0.25 and weights["F"] == -0.25
    assert hp.zero_cost_weights(["A"], []) == {}   # one-sided book is flat


def test_double_sort_needs_two_names():
    assert hp.double_sort({"A": 0.5}, {"A": 0.5})["longs"] == []


def test_endpoint_contract_and_kill_switch_on_fixture(monkeypatch):
    monkeypatch.setenv("STORE_DIR", "tests/_hp_missing_store")  # no stored prints -> fixture or live
    hp.reset_state()
    response = client.get("/api/hedging-pressure", params={"backtest": "true"})
    assert response.status_code == 200
    parsed = HedgingPressureResponse.model_validate(response.json())
    assert parsed.field_map["hedgers"]["label"] == "commercial"
    assert set(parsed.universe) == set(hp.COMMODITY_UNIVERSE)
    assert parsed.book.causal is True
    assert parsed.book.dollar_neutral is True
    if parsed.status == "fixture":
        assert parsed.kill_switch.triggered is True
        assert any("fixture" in reason for reason in parsed.kill_switch.reasons)
    for row in parsed.rows:
        if row.status == "ok":
            assert 0 <= row.hp_speculators <= 1 and 0 <= row.hp_hedgers <= 1
            assert row.published_date < parsed.book.asof
    hp.reset_state()


def test_history_endpoint_contract():
    response = client.get("/api/hedging-pressure/XAUUSD/history", params={"weeks": 8})
    assert response.status_code == 200
    parsed = HedgingPressureHistoryResponse.model_validate(response.json())
    assert parsed.symbol == "XAUUSD" and parsed.weeks <= 8
    assert client.get("/api/hedging-pressure/NOPE/history").status_code == 404
    assert client.get("/api/hedging-pressure", params={"asof": "bad"}).status_code == 422
