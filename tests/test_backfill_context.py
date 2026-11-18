"""Task 12: state_code triage view + causal context in replay (Fase 2.4 + F3).

- The worker exposes per-symbol/tf state_code in the worker status (context block).
- backfill.replay_symbol(include_context=True) freezes a causal context snapshot
  (time == detection close) into each replay idea's features; the default keeps
  the baseline result byte-identical.
"""
from __future__ import annotations

import importlib.util as ilu
from datetime import datetime, timedelta
from pathlib import Path

import config
import pytest
from hyperopt_fixture import REPLAY_WINDOW, replay_fixture

_spec = ilu.spec_from_file_location("_ict_alert_worker_tests", Path(__file__).with_name("test_ict_alert_worker.py"))
_ict_tests = ilu.module_from_spec(_spec)
_ict_tests_spec_loaded = True
_spec.loader.exec_module(_ict_tests)

FakeBridge = _ict_tests.FakeBridge
_bullish_setup_series = _ict_tests._bullish_setup_series
_worker = _ict_tests._worker
_contracts = _ict_tests._contracts
_server_now_iso = _ict_tests._server_now_iso


def _replay(symbol: str = "GOLD", **kwargs):
    """Replay over the shared synthetic fixture (window=75, the only setting
    under which the fixture's setup is detected — see hyperopt_fixture)."""
    from services.ict import backfill
    fx = replay_fixture()
    bars = fx["TEST"]
    return backfill.replay_symbol(
        symbol, {"M15": bars["M15"], "H4": bars["H4"]},
        m5_bars=bars.get("M5"), timeframes=["M15", "H4"], htf="H4",
        window=REPLAY_WINDOW, min_score=55, **kwargs)


def test_worker_status_carries_state_code_per_symbol_tf(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ICT_CONTEXT_ENABLED", True)
    bars = _bullish_setup_series(True)
    bridge = FakeBridge(bars, tick_time=_server_now_iso())
    worker, store, notifier = _worker(tmp_path, bridge, _contracts(tmp_path), monkeypatch)
    worker.run_cycle(force=True)

    status = store.get_value("ict_worker_status") or {}
    ctx_block = status.get("context") or {}
    assert ctx_block.get("enabled") is True
    states = ctx_block.get("states") or {}
    assert "GOLD" in states, "worker must publish state_code per symbol"
    gold = states["GOLD"]
    assert "M15" in gold and "H4" in gold
    for tf, sc in gold.items():
        assert sc.startswith("CTX|GOLD|"), f"state_code {sc} malformed for {tf}"


def test_replay_include_context_freezes_causal_snapshot(tmp_path, monkeypatch):
    result = _replay(include_context=True)
    ideas = result["ideas"]
    assert ideas, "fixture must produce replay ideas"
    with_ctx = [i for i in ideas if (i.get("features") or {}).get("context")]
    assert with_ctx, "include_context=True must freeze context into replay ideas"
    for idea in with_ctx:
        ctx = idea["features"]["context"]
        assert ctx["schema"] == "market-context/v1"
        # Causality: context time never after the idea's detection close.
        detected = datetime.fromisoformat(idea["detected_at"])
        ctx_time = datetime.fromisoformat(ctx["time"])
        assert ctx_time <= detected, f"context {ctx['time']} after detection {idea['detected_at']}"


def test_replay_baseline_unchanged_without_option(tmp_path, monkeypatch):
    """Baseline (no option) keeps the current result: no context key at all."""
    baseline = _replay()
    assert baseline["ideas"], "fixture must produce ideas"
    assert all(not (i.get("features") or {}).get("context") for i in baseline["ideas"])


def test_replay_future_append_does_not_change_context(tmp_path, monkeypatch):
    """Appending future bars must not alter an earlier idea's frozen context."""
    from services.ict import backfill
    fx = replay_fixture()
    base_bars = fx["TEST"]["M15"]
    base_h4 = fx["TEST"]["H4"]
    bars_full = [dict(b) for b in base_bars]
    h4_full = [dict(b) for b in base_h4]

    short = _replay(include_context=True)
    # Extend with future bars.
    t_last = datetime.fromisoformat(bars_full[-1]["time"])
    for k in range(1, 6):
        bars_full.append({**bars_full[-1], "time": (t_last + timedelta(minutes=15 * k)).isoformat(timespec="seconds")})
    h4_full.append({**h4_full[-1], "time": (t_last + timedelta(minutes=15)).isoformat(timespec="seconds")})
    full = backfill.replay_symbol("GOLD", {"M15": bars_full, "H4": h4_full},
                                  m5_bars=fx["TEST"].get("M5"), timeframes=["M15", "H4"], htf="H4",
                                  window=REPLAY_WINDOW, min_score=55, include_context=True)

    def ctx_by_id(res):
        return {i["idea_id"]: (i.get("features") or {}).get("context") for i in res["ideas"]}

    short_ctx = ctx_by_id(short)
    full_ctx = ctx_by_id(full)
    assert any(v is not None for v in short_ctx.values()), "short replay must freeze at least one context"
    for idea_id, ctx in short_ctx.items():
        if ctx is None:
            continue
        assert full_ctx.get(idea_id) == ctx, (
            f"context for {idea_id} changed when future bars were appended")
