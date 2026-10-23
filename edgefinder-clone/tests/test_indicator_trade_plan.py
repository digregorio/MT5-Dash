"""Contracts for the two reference pages added after P0.

* Top Setups Indicator: stored daily bars + stored score snapshots + SMAs.
* Trade Ideas: deterministic research levels on top of those same bars.

The tests monkeypatch the history store so they never depend on which symbols
happen to have a populated `data/store` on the machine running them.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from api.main import app
from data import history as history_store

client = TestClient(app)


def _bars(closes: list[float], start: date = date(2025, 11, 1)) -> list[dict]:
    rows = []
    for index, close in enumerate(closes):
        rows.append({
            "date": (start + timedelta(days=index)).isoformat(),
            "open": close,
            "high": close + 1.0,
            "low": close - 1.0,
            "close": close,
            "volume": 1000.0,
        })
    return rows


def _install(monkeypatch: pytest.MonkeyPatch, bars: list[dict], scores: list[dict] | None = None) -> None:
    monkeypatch.setattr(history_store, "load_daily_bars", lambda symbol, limit=2600: bars)
    monkeypatch.setattr(history_store, "read_score_history", lambda symbol, limit=5000: scores or [])
    monkeypatch.setattr(history_store, "stored_daily_bar_state", lambda symbol: {"source": "provider"})


def test_indicator_uses_stored_scores_without_interpolation(monkeypatch: pytest.MonkeyPatch) -> None:
    closes = [100.0 + index * 0.1 for index in range(300)]
    bars = _bars(closes)
    scores = [
        {"calculated_at": f"{bars[250]['date']}T10:00:00+00:00", "score": 5.0},
        {"calculated_at": f"{bars[260]['date']}T10:00:00+00:00", "score": -5.0},
        {"calculated_at": f"{bars[280]['date']}T10:00:00+00:00", "score": 0.0},
    ]
    _install(monkeypatch, bars, scores)

    response = client.get("/api/assets/XAUUSD/indicator?range=1Y")
    assert response.status_code == 200
    payload = response.json()
    assert payload["symbol"] == "XAUUSD"
    assert payload["range"] == "1Y"
    assert len(payload["bars"]) == 300
    assert payload["moving_averages"] == [3, 14, 20, 50, 100, 200]
    assert set(payload["bars"][-1]["moving_averages"]) == {"3", "14", "20", "50", "100", "200"}

    # Score marks exist only on days with a stored snapshot, not on the other 297.
    scored = [bar for bar in payload["bars"] if bar["score"] is not None]
    assert [bar["date"] for bar in scored] == [bars[250]["date"], bars[260]["date"], bars[280]["date"]]
    assert [bar["score"] for bar in scored] == [5.0, -5.0, 0.0]
    assert payload["coverage"]["score_snapshots"] == 3
    assert "never interpolated" in payload["coverage"]["note"].lower()

    # The ±4 threshold crossings are derived from the persisted snapshots.
    assert len(payload["flips"]) == 2
    assert payload["flips"][0]["threshold"] == 4.0
    assert payload["flips"][0]["direction"] == "bearish"
    assert payload["flips"][1]["threshold"] == -4.0
    assert payload["flips"][1]["direction"] == "bullish"
    assert payload["latest_score"] == 0.0
    assert payload["latest_bias"] == "Neutral"

    # SMA(3) is reproducible from the closes in the payload.
    sample = payload["bars"][-3:]
    expected = sum(bar["close"] for bar in sample) / 3
    assert payload["bars"][-1]["moving_averages"]["3"] == pytest.approx(expected, abs=1e-4)


def test_indicator_bias_uses_the_scorecard_reference_bands() -> None:
    from api.indicator_service import _initial_bias

    assert _initial_bias(7.0) == "Very Bullish"
    assert _initial_bias(4.0) == "Bullish"
    assert _initial_bias(3.9) == "Neutral"
    assert _initial_bias(-3.9) == "Neutral"
    assert _initial_bias(-4.0) == "Bearish"
    assert _initial_bias(-7.0) == "Very Bearish"


def test_indicator_mas_filter_and_invalid_range(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, _bars([100.0 + index * 0.1 for index in range(250)]))
    response = client.get("/api/assets/XAUUSD/indicator?range=3M&mas=20,50")
    assert response.status_code == 200
    payload = response.json()
    assert payload["moving_averages"] == [20, 50]
    assert set(payload["bars"][-1]["moving_averages"]) == {"20", "50"}
    assert client.get("/api/assets/XAUUSD/indicator?range=2Y").status_code == 400
    assert client.get("/api/assets/XAUUSD/indicator?mas=7").status_code == 400


def test_trade_plan_bullish_levels_are_ordered(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, _bars([100.0 + index * 0.5 for index in range(60)]))
    response = client.get("/api/assets/XAUUSD/setup-plan?sessions=32")
    assert response.status_code == 200
    payload = response.json()
    assert payload["technical_bias"] == "Bullish"
    assert payload["setup_available"] is True
    assert payload["sessions"] == 32
    entry = payload["entry_zone"]
    assert entry["min"] < entry["max"]
    assert payload["stop_idea"] < entry["min"]
    assert payload["target_idea"] > entry["max"]
    assert payload["reward_risk"] > 0
    assert payload["atr"] > 0
    assert "not an order" in payload["method_note"].lower()
    assert "not financial advice" in payload["not_advice_note"].lower()
    assert len(payload["bars"]) == 32
    assert payload["bars"][-1]["trend_close"] is not None
    assert payload["bars"][-1]["trend_plus"] > payload["bars"][-1]["trend_minus"]


def test_trade_plan_bearish_levels_are_ordered(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, _bars([160.0 - index * 0.5 for index in range(60)]))
    payload = client.get("/api/assets/XAUUSD/setup-plan").json()
    assert payload["technical_bias"] == "Bearish"
    entry = payload["entry_zone"]
    assert payload["target_idea"] < entry["min"] < entry["max"] < payload["stop_idea"]


def test_trade_plan_neutral_publishes_no_directional_levels(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, _bars([100.0] * 60))
    payload = client.get("/api/assets/XAUUSD/setup-plan").json()
    assert payload["technical_bias"] == "Neutral"
    assert payload["setup_available"] is False
    assert payload["entry_zone"] is None
    assert payload["stop_idea"] is None
    assert payload["target_idea"] is None
    assert payload["reward_risk"] is None
    assert len(payload["bars"]) == 32


def test_trade_plan_validates_session_window(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, _bars([100.0 + index for index in range(60)]))
    assert client.get("/api/assets/XAUUSD/setup-plan?sessions=10").status_code == 422
    assert client.get("/api/assets/XAUUSD/setup-plan?sessions=121").status_code == 422
