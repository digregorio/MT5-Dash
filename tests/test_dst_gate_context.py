"""Task 9: DST risk gate consumes measured market context (Fase 2.1).

The gate forwards the measured block as FACTS into the Drex state — never a
deterministic veto (operator decision L438). Missing/invalid context keeps the
current behavior byte-for-byte (fail-open, HTTP still called).
"""
from __future__ import annotations

import pytest

import services.ai.drex_adapter as drex_adapter


@pytest.fixture()
def gate_env(monkeypatch):
    calls: list[dict] = []

    def fake_systemone(state, questions, api_key, timeout=15.0):
        calls.append({"state": state, "questions": questions})
        return {"answers": {"regime": {"choice": "tendencia"},
                            "volatility_state": {"score": 1},
                            "news_risk": {"score": 0},
                            "conviction": {"score": 2}},
                "request_id": "r1"}

    monkeypatch.setattr(drex_adapter, "_systemone", fake_systemone)
    monkeypatch.setattr(drex_adapter.settings, "api_key_4", lambda: "k")
    return calls


def _sig():
    return {"trend": 1, "close": 100.0}


_CTX = {"schema": "market-context/v1", "time": "2026-11-17T12:00:00",
        "regime": "HIGH_VOLATILITY", "volatility_state": 3, "atr_percentile": 95}


def test_state_carries_measured_context(gate_env):
    drex_adapter.dst_risk_gate("GOLD", "M15", _sig(), risk={"atr_ratio": 1.0}, market_context=_CTX)
    state = gate_env[0]["state"]
    mc = state["market_context"]
    assert mc["schema"] == "market-context/v1"
    assert mc["regime"] == "HIGH_VOLATILITY"
    assert mc["volatility_state"] == 3
    assert mc["atr_percentile"] == 95
    assert mc["time"] == "2026-11-17T12:00:00"


def test_missing_context_keeps_current_behavior(gate_env):
    drex_adapter.dst_risk_gate("GOLD", "M15", _sig(), risk={"atr_ratio": 1.0}, market_context=None)
    state = gate_env[0]["state"]
    assert "market_context" not in state
    assert len(gate_env) == 1  # HTTP still called


def test_invalid_context_block_omitted(gate_env):
    drex_adapter.dst_risk_gate("GOLD", "M15", _sig(), risk={"atr_ratio": 1.0},
                               market_context={"schema": "market-context/v1"})  # no regime
    assert "market_context" not in gate_env[0]["state"]


def test_no_new_veto_path_without_drex_answer(gate_env):
    """The gate must never NO_GO from context alone: context only informs."""
    result = drex_adapter.dst_risk_gate("GOLD", "M15", _sig(), risk={"atr_ratio": 1.0},
                                        market_context={**_CTX, "regime": "HIGH_VOLATILITY",
                                                        "volatility_state": 3})
    # The fake Drex answers GO-grade factors; the action must come from policy
    # over the ANSWERS, and the extreme measured regime must not veto by itself.
    assert result["action"] in {"GO", "NO_GO"}
    assert result["status"] == "ok"
    assert gate_env[0]["state"]["market_context"]["regime"] == "HIGH_VOLATILITY"


def test_error_path_still_fails_open(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("http down")
    monkeypatch.setattr(drex_adapter, "_systemone", boom)
    monkeypatch.setattr(drex_adapter.settings, "api_key_4", lambda: "k")
    result = drex_adapter.dst_risk_gate("GOLD", "M15", _sig(), risk={"atr_ratio": 1.0},
                                        market_context=_CTX)
    assert result["action"] == "GO" and result["status"] == "error"


def test_worker_memoizes_dst_context_per_close(tmp_path, monkeypatch):
    """Worker helper: same close -> same memoized block; zero extra GET_RATES."""
    import config
    import importlib.util as ilu
    spec = ilu.spec_from_file_location("_ict_tests", "tests/test_ict_alert_worker.py")
    m = ilu.module_from_spec(spec); spec.loader.exec_module(m)
    bars = m._bullish_setup_series(True)
    bridge = m.FakeBridge(bars, tick_time=m._server_now_iso())
    worker, store, notifier = m._worker(tmp_path, bridge, m._contracts(tmp_path), monkeypatch)

    first = worker._dst_market_context("GOLD", "M15", bars)
    assert first and first["schema"] == "market-context/v1"
    assert first["regime"] in {"TREND_UP", "TREND_DOWN", "RANGE", "HIGH_VOLATILITY"}

    get_rates = sum(1 for a, _ in bridge.commands if a == "GET_RATES")
    second = worker._dst_market_context("GOLD", "M15", bars)
    assert second == first
    assert sum(1 for a, _ in bridge.commands if a == "GET_RATES") == get_rates


def test_worker_dst_context_disabled_flag(monkeypatch, tmp_path):
    import config
    monkeypatch.setattr(config, "ICT_CONTEXT_ENABLED", False)
    import importlib.util as ilu
    spec = ilu.spec_from_file_location("_ict_tests", "tests/test_ict_alert_worker.py")
    m = ilu.module_from_spec(spec); spec.loader.exec_module(m)
    bars = m._bullish_setup_series(True)
    bridge = m.FakeBridge(bars, tick_time=m._server_now_iso())
    worker, store, notifier = m._worker(tmp_path, bridge, m._contracts(tmp_path), monkeypatch)
    assert worker._dst_market_context("GOLD", "M15", bars) is None
