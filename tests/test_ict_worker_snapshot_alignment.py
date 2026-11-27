"""Real-engine snapshots must not consume HTF closes beyond their own TF close."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest

from services.ict import alert_worker as aw
from test_ict_worker_integration_regressions import make_worker
from test_ict_engine import _bullish_setup_series


def shifted_series(last_open, step):
    bars = _bullish_setup_series(True)
    return [{**bar, "time": (last_open - step * (len(bars) - 1 - i)).isoformat()}
            for i, bar in enumerate(bars)]


def snapshot_worker(tmp_path, monkeypatch, buffers, offset):
    worker, store, _ = make_worker(tmp_path, monkeypatch)
    worker.symbols = {"GOLD": "XAUUSD"}
    worker.server_offset_hours = offset
    worker.tracker.server_offset = offset

    def rates(action, payload):
        assert action == "GET_RATES" and payload["symbol"] == "GOLD"
        bars = deepcopy(buffers[payload["timeframe"]])
        return {"bars": bars, "last_closed_time": bars[-1]["time"] if bars else None,
                "server_utc_offset_hours": offset}

    monkeypatch.setattr(worker, "_command", rates)
    # Observe the real output at the persistence boundary; do not replace engine
    # analysis or skip storage/tracker effects.
    captured = {}
    persist = worker._persist_timeframe

    def record(symbol, canonical, tf, result, bias, bars, **kwargs):
        captured[tf] = {"result": deepcopy(result), "persisted_bias": bias}
        return persist(symbol, canonical, tf, result, bias, bars, **kwargs)

    monkeypatch.setattr(worker, "_persist_timeframe", record)
    monkeypatch.setattr(aw, "server_now_from_offset", lambda offset: datetime(2026, 3, 2, 12, 5))
    return worker, store, captured


@pytest.mark.parametrize("offset,aware_htf", [(0, False), (-5, False), (2, False), (5.5, False), (5.5, True)])
@pytest.mark.parametrize("cutoff", [datetime(2026, 3, 2, 11, 45), datetime(2026, 3, 2, 12)])
def test_snapshot_nonempty_output_invariant_to_future_htf(tmp_path, monkeypatch, offset, aware_htf, cutoff):
    # At 11:45 only H4 closing 08:00 is eligible; at 12:00 include H4
    # closing exactly 12:00. Opening timestamps alone cannot decide this.
    htf_open = datetime(2026, 3, 2, 4 if cutoff.minute else 8)
    ltf = shifted_series(cutoff - timedelta(minutes=15), timedelta(minutes=15))
    htf = shifted_series(htf_open, timedelta(hours=4))
    poison = {**htf[-1], "time": (htf_open + timedelta(hours=4)).isoformat(),
              "open": 101, "high": 102, "low": 50, "close": 51}
    if aware_htf:
        for bar in [*htf, poison]:
            bar["time"] = datetime.fromisoformat(bar["time"]).replace(
                tzinfo=timezone(timedelta(hours=offset))).isoformat()
    buffers = {"H4": htf, "M15": ltf}
    worker, store, captured = snapshot_worker(tmp_path, monkeypatch, buffers, offset)
    worker.analyze_symbol("GOLD", {}, force=True)
    baseline = deepcopy(captured["M15"])
    assert baseline["persisted_bias"] == baseline["result"]["bias"] == "bullish"
    assert len(baseline["result"]["setups"]) == 1
    setup = baseline["result"]["setups"][0]
    assert setup["direction"] == "long" and setup["features"]["htf_trend"] == "bullish"
    # The engine's live bars_ref contract uses HTF opening, not closing.
    assert setup["bars_ref"]["htf_time"] == htf_open.isoformat(timespec="seconds")
    assert any(pool["kind"] == "PDH" for pool in baseline["result"]["liquidity"])

    buffers["H4"] = [*htf, poison]
    worker.analyze_symbol("GOLD", {}, force=True)
    assert captured["H4"]["result"]["bias"] == "bearish"  # Poison is effective, not a no-op.
    assert captured["M15"] == baseline  # Includes bias, refs/liquidity, trend, score and setups.
    persisted = next(s for s in store.list_setups() if s["timeframe"] == "M15")
    assert persisted["features"]["context"]["trend"]["htf_bias"] == "BULLISH"
    assert not any("market_context(GOLD,M15)" in error for error in worker.errors)
    assert len(store.list_bars("GOLD", "H4", limit=1000)) == len(htf) + 1  # Do not truncate the cache.
    context = store.get_value("ict_market_context_latest:GOLD")
    if context:
        assert context["timeframes"]["M15"]["trend"]["htf_bias"] == "BULLISH"


def test_snapshot_aligns_each_tf_independently_not_to_the_oldest_close(tmp_path, monkeypatch):
    htf = shifted_series(datetime(2026, 3, 2, 4), timedelta(hours=4))
    poison = {**htf[-1], "time": "2026-03-02T08:00:00", "open": 101, "high": 102, "low": 50, "close": 51}
    buffers = {"H4": [*htf, poison],
               "M15": shifted_series(datetime(2026, 3, 2, 11, 30), timedelta(minutes=15)),
               "H1": shifted_series(datetime(2026, 3, 2, 11), timedelta(hours=1))}
    worker, store, captured = snapshot_worker(tmp_path, monkeypatch, buffers, 2)
    worker.timeframes = ["H4", "H1", "M15"]
    worker.analyze_symbol("GOLD", {}, force=True)
    assert captured["M15"]["result"]["bias"] == captured["M15"]["persisted_bias"] == "bullish"
    assert captured["M15"]["result"]["setups"]
    assert captured["H1"]["result"]["bias"] == captured["H1"]["persisted_bias"] == "bearish"
    assert captured["H4"]["result"]["bias"] == "bearish"
    health = next(row for row in store.list_ict_health() if row["symbol"] == "GOLD")
    assert set(health["bars"]) == {"H4", "H1", "M15"}
