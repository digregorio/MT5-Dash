"""Task 7: producer wired into the alert worker (Fase 1.4).

Freezes a ``market-context/v1`` snapshot into each idea's ``features["context"]``
at detection, materializes the latest per-timeframe snapshot in ``kv`` (keyed by
broker symbol, merged per-TF, idempotent), and never spends an extra GET_RATES.
"""
from __future__ import annotations

import importlib.util as _ilu
from pathlib import Path

import config
import pytest

_spec = _ilu.spec_from_file_location("_ict_alert_worker_tests", Path(__file__).with_name("test_ict_alert_worker.py"))
_ict_tests = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_ict_tests)

FakeBridge = _ict_tests.FakeBridge
_bullish_setup_series = _ict_tests._bullish_setup_series
_worker = _ict_tests._worker
_contracts = _ict_tests._contracts
_server_now_iso = _ict_tests._server_now_iso

KV_KEY = "ict_market_context_latest:GOLD"  # broker symbol (the worker iterates broker symbols)


def _ideas(store):
    """All ICT ideas regardless of source/state."""
    return store.list_ideas(source=None, limit=1000) or []


def _run_cycle(worker):
    worker.run_cycle(force=True)


def test_idea_features_carry_context_at_detection(tmp_path, monkeypatch):
    bars = _bullish_setup_series(True)
    bridge = FakeBridge(bars, tick_time=_server_now_iso())
    worker, store, notifier = _worker(tmp_path, bridge, _contracts(tmp_path), monkeypatch)
    monkeypatch.setattr(config, "ICT_CONTEXT_ENABLED", True)

    _run_cycle(worker)

    ideas = _ideas(store)
    assert ideas, "fixture must detect at least one idea"
    with_ctx = [i for i in ideas if (i.get("features") or {}).get("context")]
    assert with_ctx, "detected ideas must freeze a context snapshot in features"
    ctx = with_ctx[0]["features"]["context"]
    assert ctx["schema"] == "market-context/v1"
    assert ctx["regime"] in {"TREND_UP", "TREND_DOWN", "RANGE", "HIGH_VOLATILITY"}


def test_kv_latest_materialized_per_symbol_and_tf(tmp_path, monkeypatch):
    bars = _bullish_setup_series(True)
    bridge = FakeBridge(bars, tick_time=_server_now_iso())
    worker, store, notifier = _worker(tmp_path, bridge, _contracts(tmp_path), monkeypatch)
    monkeypatch.setattr(config, "ICT_CONTEXT_ENABLED", True)

    _run_cycle(worker)

    snap = store.get_value(KV_KEY)
    assert snap, "kv latest must exist after a cycle"
    assert snap["schema_version"] == 1
    assert snap["symbol"] == "GOLD"
    assert snap["canonical_symbol"] == "XAUUSD"
    assert isinstance(snap["server_utc_offset_hours"], (int, float))
    assert set(snap["timeframes"]) == {"M15", "H4"}
    for tf, ctx in snap["timeframes"].items():
        assert ctx["schema"] == "market-context/v1"
        assert ctx["timeframe"] == tf


def test_partial_tf_update_preserves_other_tfs(tmp_path, monkeypatch):
    bars = _bullish_setup_series(True)
    bridge = FakeBridge(bars, tick_time=_server_now_iso())
    worker, store, notifier = _worker(tmp_path, bridge, _contracts(tmp_path), monkeypatch)
    monkeypatch.setattr(config, "ICT_CONTEXT_ENABLED", True)
    # Isolate per-TF bars: the generic FakeBridge returns the same series for
    # every non-M5 timeframe; give H4 its own (unmutated) copy so this test
    # measures per-TF kv merging, not the bridge's shared-array artifact.
    h4_bars = [dict(b) for b in bars]
    bridge.m5_bars = []
    original_wait = bridge.wait_for_result

    def wait_with_h4(command_id, timeout=None):
        action, payload = bridge.commands[int(command_id[1:]) - 1]
        if action == "GET_RATES" and payload["timeframe"] == "H4":
            return {"success": True, "result": {"symbol": payload["symbol"], "timeframe": "H4", "bars": h4_bars,
                                                "last_closed_time": h4_bars[-1]["time"], "server_utc_offset_hours": 2.0}}
        return original_wait(command_id, timeout=timeout)

    bridge.wait_for_result = wait_with_h4
    _run_cycle(worker)
    before = store.get_value(KV_KEY)
    assert set(before["timeframes"]) == {"M15", "H4"}

    # Only M15 is due this cycle: the H4 snapshot must survive untouched.
    worker.next_structure_run[("GOLD", "H4")] = float("inf")
    bars2 = [dict(b) for b in bars]
    bars2.append({**bars2[-1], "close": bars2[-1]["close"] + 0.5,
                  "high": bars2[-1]["high"] + 0.5, "time": _next_bar_time(bars2)})
    bridge.bars = bars2
    worker.run_cycle(force=False)

    after = store.get_value(KV_KEY)
    assert after["timeframes"]["H4"] == before["timeframes"]["H4"]
    assert after["timeframes"]["M15"]["time"] >= before["timeframes"]["M15"]["time"]


def _next_bar_time(bars):
    from datetime import datetime, timedelta
    t = datetime.fromisoformat(bars[-1]["time"]) + timedelta(minutes=15)
    return t.isoformat(timespec="seconds")


def test_idempotent_no_rewrite_same_close(tmp_path, monkeypatch):
    bars = _bullish_setup_series(True)
    bridge = FakeBridge(bars, tick_time=_server_now_iso())
    worker, store, notifier = _worker(tmp_path, bridge, _contracts(tmp_path), monkeypatch)
    monkeypatch.setattr(config, "ICT_CONTEXT_ENABLED", True)
    _run_cycle(worker)
    before = store.get_value(KV_KEY)

    writes = {"n": 0}
    original = type(store).set_value

    def counting(self, key, value):
        if key == KV_KEY:
            writes["n"] += 1
        return original(self, key, value)

    monkeypatch.setattr(type(store), "set_value", counting)
    # Force the cycle again without a new bar: same close, same content.
    worker.next_structure_run[("GOLD", "M15")] = 0.0
    worker.next_structure_run[("GOLD", "H4")] = 0.0
    _run_cycle(worker)
    assert writes["n"] == 0, "same close/content must not rewrite kv (idempotency)"
    assert store.get_value(KV_KEY) == before


def test_disabled_flag_no_writes_no_cache_use(tmp_path, monkeypatch):
    bars = _bullish_setup_series(True)
    bridge = FakeBridge(bars, tick_time=_server_now_iso())
    worker, store, notifier = _worker(tmp_path, bridge, _contracts(tmp_path), monkeypatch)
    monkeypatch.setattr(config, "ICT_CONTEXT_ENABLED", False)

    _run_cycle(worker)

    ideas = _ideas(store)
    assert all(not (i.get("features") or {}).get("context") for i in ideas)
    assert store.get_value(KV_KEY) is None


def test_producer_failure_fails_open(tmp_path, monkeypatch):
    bars = _bullish_setup_series(True)
    bridge = FakeBridge(bars, tick_time=_server_now_iso())
    worker, store, notifier = _worker(tmp_path, bridge, _contracts(tmp_path), monkeypatch)
    monkeypatch.setattr(config, "ICT_CONTEXT_ENABLED", True)

    import services.ict.alert_worker as aw
    def boom(*a, **k):
        raise RuntimeError("context producer down")
    monkeypatch.setattr(aw, "market_context", boom)

    _run_cycle(worker)

    # Detection survives without context (fail-open), and the failure is visible.
    ideas = _ideas(store)
    assert ideas, "detection must survive a producer failure"
    assert all(not (i.get("features") or {}).get("context") for i in ideas)
    status = store.get_value("ict_worker_status") or {}
    assert (status.get("context") or {}).get("last_error") == "context producer down"


def test_no_extra_get_rates(tmp_path, monkeypatch):
    (tmp_path / "on").mkdir()
    (tmp_path / "off").mkdir()
    bars = _bullish_setup_series(True)

    def runs(ctx_enabled):
        bridge = FakeBridge([dict(b) for b in bars], tick_time=_server_now_iso())
        worker, store, notifier = _worker(tmp_path / ("on" if ctx_enabled else "off"),
                                          bridge, _contracts(tmp_path), monkeypatch)
        monkeypatch.setattr(config, "ICT_CONTEXT_ENABLED", ctx_enabled)
        worker.run_cycle(force=True)
        return sum(1 for a, _ in bridge.commands if a == "GET_RATES")

    with_ctx = runs(True)
    without_ctx = runs(False)
    assert with_ctx == without_ctx and with_ctx > 0, (
        f"context production must reuse in-memory bars (zero extra GET_RATES): "
        f"with={with_ctx}, without={without_ctx}")


def test_context_time_not_after_detection(tmp_path, monkeypatch):
    bars = _bullish_setup_series(True)
    bridge = FakeBridge(bars, tick_time=_server_now_iso())
    worker, store, notifier = _worker(tmp_path, bridge, _contracts(tmp_path), monkeypatch)
    monkeypatch.setattr(config, "ICT_CONTEXT_ENABLED", True)

    _run_cycle(worker)

    ideas = _ideas(store)
    for idea in ideas:
        ctx = (idea.get("features") or {}).get("context")
        if not ctx:
            continue
        assert ctx["time"] <= idea.get("detected_at") or ctx["time"] <= str(idea.get("detected_at")), (
            f"context time {ctx['time']} after detection {idea.get('detected_at')}")
