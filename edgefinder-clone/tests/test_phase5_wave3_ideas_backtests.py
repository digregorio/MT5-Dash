"""Phase 5 wave 3 acceptance tests: trade ideas, backtests, multi-region heatmaps.

No network access happens in tests: FRED is exercised against injected fakes,
daily samples are synthetic, and the suite runs in fixture mode (conftest).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import api.macro_service as macro_service
import config
from api.main import app
from core.macro_protocols import MacroObservation, MacroRequest, MacroResult

client = TestClient(app)


# --- Trade ideas ----------------------------------------------------------------

def test_trade_idea_contract_and_shape() -> None:
    payload = client.get("/api/assets/XAUUSD/idea").json()
    assert payload["symbol"] == "XAUUSD"
    assert payload["idea_state"] in {"aligned_bullish", "aligned_bearish", "mixed", "no_signal"}
    assert payload["direction"] in {"bullish_context", "bearish_context", "mixed_context", "no_directional_context"}
    assert payload["headline"]
    assert payload["conditions"], "idea must expose every evaluated factor condition"
    for condition in payload["conditions"]:
        assert {"factor", "requirement", "current", "met"} <= set(condition)
        assert isinstance(condition["met"], bool)
    # Non-executable by design: no targets, stops, sizes, or forecast language.
    assert "not advice" in payload["not_advice_note"].lower()
    assert "target" not in payload["context"]
    assert {"composite_score", "completeness", "bull_factors", "bear_factors"} <= set(payload["context"])


def test_trade_idea_state_matches_conditions() -> None:
    payload = client.get("/api/assets/XAUUSD/idea").json()
    bull = payload["context"]["bull_factors"]
    bear = payload["context"]["bear_factors"]
    if bull >= 2 and bull > bear:
        assert payload["idea_state"] == "aligned_bullish"
    elif bear >= 2 and bear > bull:
        assert payload["idea_state"] == "aligned_bearish"
    elif bull or bear:
        assert payload["idea_state"] == "mixed"
    else:
        assert payload["idea_state"] == "no_signal"


def test_trade_ideas_default_endpoint_uses_leading_asset() -> None:
    payload = client.get("/api/ideas").json()
    assert payload["symbol"] == config.DEFAULT_SYMBOL == "XAUUSD"


# --- Scenario backtests -----------------------------------------------------------

def _fake_daily_sample(monkeypatch: pytest.MonkeyPatch, closes: list[float]) -> None:
    """Inject a synthetic stored daily sample (60 rows, provider-labeled)."""
    start = datetime(2026, 6, 1, tzinfo=timezone.utc)
    rows = [(start + timedelta(days=index), close) for index, close in enumerate(closes)]
    monkeypatch.setattr(
        "data.history.daily_sample",
        lambda symbol, min_rows=30: {"rows": rows, "source": "provider"},
    )


def test_backtest_outcomes_use_only_forward_closes(monkeypatch: pytest.MonkeyPatch) -> None:
    # Controlled series: 0..29=100, 30=110 (single continuation trigger, +10%),
    # 31..34=100, 35..39=90 (deep dip), 40..59=100. The day-30 trigger's +5d
    # outcome uses close[35]=90 → −18.18%. If the service leaked the future
    # (terminal close=100), the worst outcome would be −9.09% instead — this
    # assertion is the no-look-ahead proof. Later triggers (45..49, from the
    # rebound off the dip) all have full forward windows and zero outcomes.
    closes = [100.0] * 60
    closes[30] = 110.0
    for index in range(35, 40):
        closes[index] = 90.0
    _fake_daily_sample(monkeypatch, closes)

    payload = client.get("/api/assets/XAUUSD/backtest/trend_continuation?horizons=5").json()
    assert payload["symbol"] == "XAUUSD"
    assert payload["status"] == "live"  # provider-labeled sample
    assert payload["sample_size"] == 6  # triggers at 30, 45, 46, 47, 48, 49

    outcome = payload["outcomes"][0]
    assert outcome["observations"] == 6
    assert outcome["worst_outcome_pct"] == pytest.approx(-18.182, abs=0.01)
    assert outcome["median_outcome_pct"] == pytest.approx(0.0, abs=0.001)
    assert outcome["best_outcome_pct"] == pytest.approx(0.0, abs=0.001)
    assert outcome["hit_rate_pct"] == 0.0
    assert "look-ahead" in payload["methodology_note"].lower()
    assert payload["limitations"], "backtest must state its limitations"


def test_backtest_unknown_scenario_returns_404_with_available_list() -> None:
    response = client.get("/api/assets/XAUUSD/backtest/does_not_exist")
    assert response.status_code == 404
    assert "trend_continuation" in response.json()["detail"]
    assert "score_reversal" in response.json()["detail"]


def test_backtest_horizon_validation() -> None:
    assert client.get("/api/assets/XAUUSD/backtest/trend_continuation?horizons=0").status_code == 422
    assert client.get("/api/assets/XAUUSD/backtest/trend_continuation?horizons=abc").status_code == 422
    assert client.get("/api/assets/XAUUSD/backtest/trend_continuation?horizons=500").status_code == 422


def test_backtest_without_daily_sample_is_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("data.history.daily_sample", lambda symbol, min_rows=30: None)
    response = client.get("/api/assets/XAUUSD/backtest/trend_continuation")
    assert response.status_code == 404
    assert "persistence job" in response.json()["detail"]


# --- Multi-region heatmaps ---------------------------------------------------------

class _FakeFred:
    """Offline stand-in for FredAdapter returning a stable monthly series."""

    def __init__(self, api_key: str, retry_attempts: int = 2, **_kwargs) -> None:
        assert api_key  # built only when a key is configured

    def fetch(self, request: MacroRequest) -> MacroResult:
        meta = macro_service.SERIES_CATALOG[request.series_id]
        end = datetime(2026, 8, 1, tzinfo=timezone.utc)
        records = tuple(
            MacroObservation(
                series_id=request.series_id,
                timestamp=end - timedelta(days=30 * offset),
                value=round(4.0 + 0.1 * offset, 3),
                unit=meta["unit"],
                release_at=end - timedelta(days=30 * offset),
            )
            for offset in range(request.points or 8)
        )
        return MacroResult(
            series_id=request.series_id,
            label=meta["label"],
            unit=meta["unit"],
            frequency=meta["frequency"],
            records=records,
            source=f"FRED ({request.series_id})",
            observed_at=records[-1].timestamp,
            retrieved_at=datetime.now(tz=timezone.utc),
            status="live",
            warnings=(),
        )


@pytest.fixture()
def fake_fred(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(config, "FRED_API_KEY", "test-key")
    monkeypatch.setattr(macro_service, "FredAdapter", _FakeFred)
    monkeypatch.setattr(macro_service, "_FRED", None)
    yield


def test_regional_heatmap_au_live(fake_fred) -> None:
    response = client.get("/api/economic-heatmap/AU?window=6")
    assert response.status_code == 200
    payload = response.json()
    assert payload["region"] == "AU"
    assert payload["coverage_note"]
    assert len(payload["rows"]) == 4
    assert {row["status"] for row in payload["rows"]} == {"live"}
    for row in payload["rows"]:
        assert len(row["cells"]) == 6
        for cell in row["cells"]:
            assert cell["forecast"] is None, "consensus is never faked"


def test_regional_heatmap_all_approved_regions(fake_fred) -> None:
    for region in ("AU", "CN", "EU", "JP", "UK", "US"):
        assert client.get(f"/api/economic-heatmap/{region}").status_code == 200


def test_regional_heatmap_unapproved_region_404() -> None:
    response = client.get("/api/economic-heatmap/BR")
    assert response.status_code == 404
    assert "AU" in response.json()["detail"] and "US" in response.json()["detail"]


def test_regional_heatmap_fixture_mode_is_labeled() -> None:
    # Fixture mode (conftest clears the FRED key): regional heatmaps serve the
    # deterministic labeled fixture instead of pretending to be live.
    response = client.get("/api/economic-heatmap/JP?window=4")
    assert response.status_code == 200
    payload = response.json()
    assert payload["region"] == "JP"
    assert {row["status"] for row in payload["rows"]} == {"fixture"}
    assert "fixture" in payload["consensus_note"].lower() or payload["consensus_note"]


def test_macro_overview_fixture_labels_are_consistent() -> None:
    # Regression: the regime card must not mix live and fixture series.
    payload = client.get("/api/macro/overview").json()
    assert payload["regime"]["quality"] == "fixture"
    assert {observation["status"] for observation in payload["observations"]} == {"fixture"}
