"""Synthetic producer/consumer and recovery regressions; never use operational data."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
import config
from services.ict import alert_worker as aw, watermark
from services.context.reader import validate_context
from test_ict_alert_worker import _worker, _contracts, FakeBridge, _bullish_setup_series, _server_now_iso


def make_worker(tmp_path, monkeypatch):
    return _worker(tmp_path, FakeBridge(_bullish_setup_series(True), _server_now_iso()),
                   _contracts(tmp_path), monkeypatch)


def structure_result(n):
    return {"status": "ok", "bias": "bullish", "zones": [], "setups": [],
            "structure": {"trend": "bullish", "events": [
                {"type": "BOS", "direction": "bullish", "index": n - 1, "time": "event"}]},
            "swings": [{"kind": "high", "price": 120.0, "index": n - 2}],
            "sweeps": [{"index": n - 2, "time": "sweep"}]}


def test_materialized_structure_survives_contract_reader(tmp_path, monkeypatch):
    worker, store, _ = make_worker(tmp_path, monkeypatch)
    bars = _bullish_setup_series(True)
    result = structure_result(len(bars))
    monkeypatch.setattr(aw.engine, "analyze_symbol", lambda *a, **kw: {"timeframes": {"M15": result}})
    worker._materialize_context_kv("GOLD", "XAUUSD", {"M15": bars}, 2)
    ctx = store.get_value("ict_market_context_latest:GOLD")["timeframes"]["M15"]
    assert ctx["structure"]["bias"] == "bullish"
    assert ctx["structure"]["event"] == "MSS"
    assert ctx["structure"]["bars_since_sweep"] == 1
    assert validate_context(ctx) == []


@pytest.mark.parametrize("context_enabled", [True, False])
def test_historical_setup_recomputes_own_prefix_even_one_bar_behind(tmp_path, monkeypatch, context_enabled):
    worker, store, _ = make_worker(tmp_path, monkeypatch)
    monkeypatch.setattr(config, "ICT_CONTEXT_ENABLED", context_enabled)
    bars = _bullish_setup_series(True)
    # Older detection's close equals the latest opening: previously missed by <.
    result = structure_result(len(bars))
    result["setups"] = [{"setup_id": "historical", "detected_bar_time": bars[-2]["time"], "features": {}}]
    old = structure_result(len(bars) - 1)
    old["structure"]["trend"] = "bearish"
    old["structure"]["events"][0]["direction"] = "bearish"
    calls = []
    def analyze(symbol, windows, **kwargs):
        calls.append(deepcopy(windows))
        return {"timeframes": {"M15": old}}
    monkeypatch.setattr(aw.engine, "analyze_symbol", analyze)
    # Intercept after feature production, before persistence of synthetic setup.
    captured = []
    monkeypatch.setattr(store, "upsert_setups", lambda setups: captured.extend(deepcopy(setups)))
    monkeypatch.setattr(worker.tracker, "on_setups", lambda *args: None)
    worker.seen[("GOLD", "M15")] = {"initialized": False}
    expected = datetime.fromisoformat(bars[-2]["time"]) + timedelta(minutes=15)
    htf = [{**bars[-1], "time": (expected - timedelta(hours=4)).isoformat()},
           {**bars[-1], "time": (expected - timedelta(hours=3)).isoformat()}]
    worker._persist_timeframe("GOLD", "XAUUSD", "M15", result, "bullish", bars,
                              bars_by_tf={"M15": bars, "H4": htf})
    assert calls and calls[-1]["M15"] == bars[:-1]
    assert calls[-1]["H4"] == htf[:1]  # Opening before detection is not enough: HTF must be closed.
    if context_enabled:
        ctx = captured[0]["features"]["context"]
        assert datetime.fromisoformat(ctx["time"]) == expected
        assert ctx["structure"]["bias"] == "bearish"
    else:
        assert "context" not in captured[0]["features"]
    assert captured[0]["bars_since_sweep"] == 1
    assert captured[0]["bars_since_mss"] == 0


@pytest.mark.parametrize("offset", [-5, 0, 2, 5.5])
def test_watermark_worker_converts_broker_open_to_utc_close(tmp_path, monkeypatch, offset):
    worker, store, _ = make_worker(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    broker_open = (now.replace(tzinfo=None) + timedelta(hours=offset, minutes=-15)).isoformat()
    monkeypatch.setattr(worker, "offset", lambda: offset)
    worker._record_watermark("GOLD", "M15", last_success=now.isoformat(), last_closed_bar=broker_open, ok=True)
    worker.publish_status("RUNNING")
    row = store.get_value("ict_worker_status")["watermark_rows"][0]
    assert row["status"] == "fresh"


def test_watermark_future_and_old_success_cannot_be_fresh():
    assert watermark.classify(10000, market_open=True, tf="M15", now_epoch=10000,
                              last_closed_bar_epoch=14000) == "stale"
    assert watermark.classify(1, market_open=True, tf="M15", now_epoch=10000,
                              last_closed_bar_epoch=10000) == "stale"
    assert watermark.classify(10000, market_open=True, tf="M15", now_epoch=10000,
                               last_closed_bar_epoch=7000, expected_open_at=9500) == "stale"


def test_watermark_numeric_epoch_is_utc_and_invalid_input_is_ignored():
    assert watermark.broker_close_epoch(10000, "M15", 5.5) == 10900
    assert watermark.broker_close_epoch("2026-11-27T12:00:00+00:00", "M15", 5.5) == (
        datetime(2026, 11, 27, 12, 15, tzinfo=timezone.utc).timestamp())
    assert watermark.broker_close_epoch("invalid", "M15", 5.5) is None


def test_retry_precedes_empty_symbols_and_operational_returns(tmp_path, monkeypatch):
    worker, _, _ = make_worker(tmp_path, monkeypatch)
    calls = []
    monkeypatch.setattr(worker.tracker, "retry_pending", lambda *, now: calls.append(now))
    monkeypatch.setattr(worker.tracker, "symbols_to_watch", lambda: [])
    worker.track_ideas()
    assert len(calls) == 1
    calls.clear()
    monkeypatch.setattr(worker, "worker_ready", lambda: False)
    worker.run_cycle()
    assert len(calls) == 1
    assert isinstance(calls[0], datetime) and calls[0].tzinfo is None


def test_retry_only_once_per_full_cycle(tmp_path, monkeypatch):
    worker, _, _ = make_worker(tmp_path, monkeypatch)
    calls = []
    monkeypatch.setattr(worker.tracker, "retry_pending", lambda *, now: calls.append(now))
    worker.run_cycle(force=True)
    assert len(calls) == 1
    worker.run_cycle(force=True)
    assert len(calls) == 2
