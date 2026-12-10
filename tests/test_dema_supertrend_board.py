"""DST board: worker snapshot helper + /board and /chart routes (isolated store)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import api.main as main
from services.storage.sqlite_store import SQLiteStore


@pytest.fixture()
def client(tmp_path, monkeypatch):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    monkeypatch.setattr(main, "storage", SimpleNamespace(sql=store))
    return TestClient(main.app), store


def _sig(symbol_ready: bool = True) -> dict:
    if not symbol_ready:
        return {"ready": False}
    return {"ready": True, "time": "2026-11-08T10:00:00", "close": 1.25, "trend": 1,
            "above_dema": True, "dema": 1.24, "supertrend_line": 1.23, "entry_armed": True,
            "flipped_on_last_bar": True, "plan": {"side": "long", "stop": 1.23, "exit": "close below Supertrend"}}


# ------------------------------------------------- worker snapshot helper (Task 1)
def test_build_dst_board_snapshot_drops_not_ready():
    from services.ict.alert_worker import build_dst_board_snapshot
    out = build_dst_board_snapshot("M15", {
        "A": _sig(True),
        "B": _sig(False),
    })
    assert "A" in out["symbols"] and "B" not in out["symbols"]
    assert out["timeframe"] == "M15" and out["updated_at"]
    rec = out["symbols"]["A"]
    for key in ("time", "close", "trend", "above_dema", "dema", "supertrend_line",
                "entry_armed", "flipped_on_last_bar", "plan"):
        assert key in rec, key
    assert rec["entry_armed"] is True and rec["plan"]["side"] == "long"


# ------------------------------------------------- board route (Task 2)
def test_board_merges_snapshot_with_ledger(client):
    api, store = client
    store.set_value("dst_board_state", {"updated_at": "u1", "timeframe": "M15",
                                        "symbols": {"XAUUSD": _sig(True)}})
    body = api.get("/api/dema-supertrend/board").json()
    assert body["timeframe"] == "M15"
    assert body["updated_at"] == "u1"
    assert body["symbols"][0]["symbol"] == "XAUUSD"
    assert body["symbols"][0]["entry_armed"] is True
    assert body["symbols"][0]["open_trade"] is None
    assert "stats" in body and "recent" in body


def test_board_merges_open_trade_into_symbol(client):
    api, store = client
    store.set_value("dst_board_state", {"updated_at": "u1", "timeframe": "M15",
                                        "symbols": {"XAUUSD": _sig(True)}})
    trade = {"id": 1, "symbol": "XAUUSD", "timeframe": "M15", "direction": "long",
             "entry_time": "2026-11-08T10:00:00", "entry_price": 1.25, "stop": 1.23,
             "exit_time": None, "exit_price": None, "exit_reason": None, "profit_r": 0.0}
    store.set_value("dst_trades_state", {"trades": [trade], "open": {"XAUUSD|M15": trade},
                                         "last_bar": {}, "seq": 1})
    body = api.get("/api/dema-supertrend/board").json()
    xau = next(s for s in body["symbols"] if s["symbol"] == "XAUUSD")
    assert xau["open_trade"]["direction"] == "long"


def test_board_empty_store_is_ok(client):
    api, store = client
    body = api.get("/api/dema-supertrend/board").json()
    assert body["symbols"] == [] and body["updated_at"] is None
    assert body["stats"]["closed_trades"] == 0


def test_board_shows_open_trades_missing_from_snapshot(client):
    api, store = client
    # Snapshot has EURUSD, but an open BTCUSD trade exists with no snapshot record
    store.set_value("dst_board_state", {"updated_at": "u1", "timeframe": "M15",
                                        "symbols": {"EURUSD": _sig(True)}})
    trade = {"id": 1, "symbol": "BTCUSD", "timeframe": "M15", "direction": "long",
             "entry_time": "2026-11-07T12:00:00", "entry_price": 100.0, "stop": 95.0,
             "exit_time": None, "exit_price": None, "exit_reason": None, "profit_r": 0.0}
    store.set_value("dst_trades_state", {"trades": [trade], "open": {"BTCUSD|M15": trade},
                                         "last_bar": {}, "seq": 1})
    body = api.get("/api/dema-supertrend/board").json()
    syms = {s["symbol"]: s for s in body["symbols"]}
    assert "BTCUSD" in syms, "open-trade symbol must appear even without a snapshot record"
    assert syms["BTCUSD"]["open_trade"]["direction"] == "long"


# ------------------------------------------------- profit_factor=inf (500 fix)
def test_bt_stats_as_dict_is_json_safe_on_infinite_profit_factor():
    """All-wins backtests produce profit_factor=inf; FastAPI cannot JSON-encode
    infinity (USDJPY 500 'Falha na API'). as_dict must hand back None instead."""
    import json
    from services.dema_supertrend_indicators import BtStats
    out = BtStats(trades=2, wins=2, profit_factor=float("inf")).as_dict()
    assert out["profit_factor"] is None
    json.dumps(out)  # must not raise


def test_bucket_with_only_open_trades_has_json_safe_zero_expectancy():
    import json
    from services.dema_supertrend_indicators import BtStats

    stats = BtStats()
    stats.by_key = {"X|long": {"trades": 1, "wins": 0, "total_r": 0.0, "open_trades": 1}}
    row = stats.as_dict()["ranking"][0]

    assert row["closed_trades"] == 0 and row["open_trades"] == 1
    assert row["expectancy_r"] == 0.0
    json.dumps(row, allow_nan=False)


def test_backtest_route_survives_infinite_profit_factor(client, monkeypatch):
    api, store = client
    store.upsert_bars("XAUUSD", "M15", _m5_bars(260), keep=0)

    def all_wins(rows, **kw):
        return {"symbol": kw.get("symbol", "XAUUSD"), "bars": len(rows),
                "config": {}, "stats": {"trades": 2, "wins": 2, "losses": 0,
                                        "profit_factor": float("inf"), "total_r": 3.0},
                "trades": []}

    monkeypatch.setattr(main.dst_ind, "run_backtest", all_wins)
    body = api.get("/api/dema-supertrend/backtest?symbol=XAUUSD&timeframe=M15&bars=1500").json()
    assert body["stats"]["profit_factor"] is None


def test_board_tolerates_corrupt_snapshot_record(client):
    api, store = client
    store.set_value("dst_board_state", {"updated_at": "u1", "timeframe": "M15",
                                        "symbols": {"GOOD": _sig(True), "BAD": "oops"}})
    body = api.get("/api/dema-supertrend/board").json()
    syms = {s["symbol"] for s in body["symbols"]}
    assert "GOOD" in syms and "BAD" not in syms


# ------------------------------------------------- risk gate integration (review fixes)
class KvStore:
    """Minimal kv + bars store for worker-level tests."""

    def __init__(self):
        self.data = {}
        self.limits = []

    def get_value(self, key, default=None):
        return self.data.get(key, default)

    def set_value(self, key, value):
        self.data[key] = value

    def list_bars(self, symbol, tf, limit=400):
        self.limits.append(limit)
        return [{"time": "2026-11-06T10:00:00", "close": 1.0}] * limit


def _strict_alert(alerted):
    def _alert(kind, symbol, canonical, tf, *, zone, message, explanation, extra=None):
        alerted.append({"kind": kind, "symbol": symbol, "zone": zone, "message": message, "explanation": explanation})
    return _alert


def _gate_worker(store, notified, alerted):
    from services.ict.alert_worker import IctAlertWorker
    w = object.__new__(IctAlertWorker)
    w.store = store
    w._last_dst_check = 0.0
    w.offset = lambda: 0
    w.notifier = SimpleNamespace(notify=lambda *a, **k: (notified.append(a), {"sent": True})[1])
    w._alert = _strict_alert(alerted)
    return w


def _armed_sig():
    return {"ready": True, "time": "2026-11-06T10:00:00", "close": 1.25, "trend": 1,
            "above_dema": True, "dema": 1.24, "supertrend_line": 1.23, "entry_armed": True,
            "flipped_on_last_bar": True, "plan": {"side": "long", "stop": 1.23, "exit": "close below Supertrend"}}


def _run_gate(monkeypatch, answers=None, gate_enabled=True, raiser=None, api_key="sk-test", patch_signal=True, signal=None, mode="enforce"):
    """Run one _dema_supertrend_alerts cycle with the gate; return (notified, gate_calls)."""
    import services.ict.alert_worker as aw
    import services.dema_supertrend_indicators as dst_ind
    import services.ai.drex_adapter as drex_adapter

    from datetime import datetime
    monkeypatch.setattr(aw, "server_now_from_offset", lambda offset: datetime(2026, 11, 6, 10, 15))
    monkeypatch.setattr(drex_adapter.settings, "api_key_4", lambda: api_key)
    monkeypatch.setattr(aw.config, "DST_DREX_RISK_GATE_MODE", mode)

    monkeypatch.setattr(aw.config, "DST_ALERT_SYMBOLS", ["XAUUSD"])
    monkeypatch.setattr(aw.config, "DST_ALERT_TIMEFRAME", "M15")
    monkeypatch.setattr(aw.config, "DST_DREX_RISK_GATE", gate_enabled)
    if patch_signal:
        monkeypatch.setattr(dst_ind, "signal_series", lambda bars, **kw: [signal or _armed_sig()])
    gate_calls = []

    def fake_systemone(state, questions, api_key, timeout=None):
        gate_calls.append({"state": state, "api_key": api_key, "timeout": timeout})
        if raiser:
            raise raiser
        return {"answers": answers or {}}

    monkeypatch.setattr(drex_adapter, "_systemone", fake_systemone)
    store = KvStore()
    notified, alerted = [], []
    w = _gate_worker(store, notified, alerted)
    w._dema_supertrend_alerts()
    return notified, gate_calls, store


def _stopped_sig():
    sig = {**_armed_sig(), "time": "2026-11-06T10:15:00", "close": 1.20,
           "bar_low": 1.22, "entry_armed": False, "flipped_on_last_bar": False}
    return sig


def _run_two_cycles(monkeypatch, second):
    import services.ict.alert_worker as aw
    import services.dema_supertrend_indicators as dst_ind

    from datetime import datetime
    monkeypatch.setattr(aw, "server_now_from_offset", lambda offset: datetime(2026, 11, 6, 10, 15))
    monkeypatch.setattr(aw.config, "DST_ALERT_SYMBOLS", ["XAUUSD"])
    monkeypatch.setattr(aw.config, "DST_ALERT_TIMEFRAME", "M15")
    monkeypatch.setattr(aw.config, "DST_DREX_RISK_GATE", False)
    signals = iter([_armed_sig(), second])
    monkeypatch.setattr(dst_ind, "signal_series", lambda bars, **kw: [next(signals)])
    store = KvStore()
    notified, alerted = [], []
    w = _gate_worker(store, notified, alerted)
    w._dema_supertrend_alerts()
    w._last_dst_check = 0.0
    w._dema_supertrend_alerts()
    return notified, alerted, store


def _board_after_cycle_with_open_short(monkeypatch):
    trade = {"id": "dst-1", "symbol": "XAUUSD", "timeframe": "M15", "direction": "short",
             "entry_time": "2026-11-06T10:00:00", "entry_price": 1.25, "stop": 1.27,
             "exit_time": None, "exit_price": None, "exit_reason": "open", "profit_r": 0.0}
    store = KvStore()
    store.set_value("dst_trades_state", {"trades": [trade], "open": {"XAUUSD|M15": trade},
                                         "last_bar": {}, "seq": 1})
    import services.ict.alert_worker as aw
    import services.dema_supertrend_indicators as dst_ind
    monkeypatch.setattr(aw.config, "DST_ALERT_SYMBOLS", ["XAUUSD"])
    monkeypatch.setattr(aw.config, "DST_ALERT_TIMEFRAME", "M15")
    monkeypatch.setattr(aw.config, "DST_DREX_RISK_GATE", False)
    monkeypatch.setattr(dst_ind, "signal_series", lambda bars, **kw: [{"ready": False}])
    notified, alerted = [], []
    _gate_worker(store, notified, alerted)._dema_supertrend_alerts()
    return store.get_value("dst_board_state")


def test_closed_trade_emits_no_feed_alert_or_notification(monkeypatch):
    notified, alerted, store = _run_two_cycles(monkeypatch, second=_stopped_sig())
    # User-disabled: closed Supertrend trades emit no feed entry and no
    # external notification; the opening signal alert is unaffected.
    assert [a for a in alerted if a["kind"] == "DST_TRADE_CLOSED"] == []
    assert not any("encerrada" in n[1] for n in notified)
    assert any(a["kind"] == "DST_SIGNAL" for a in alerted)
    # Ledger tracking is intact: the trade closed and its intent is terminal.
    state = store.get_value("dst_trades_state") or {}
    assert any(t.get("exit_reason") not in (None, "open") for t in state.get("trades", []))
    closed_intents = [e for e in (state.get("intents") or {}).values() if e.get("kind") == "closed"]
    assert closed_intents and all(
        e.get("status") == "suppressed" and e.get("reason") == "dst_closed_alerts_disabled"
        for e in closed_intents)


def test_failure_inside_the_dst_block_is_logged_as_warning(monkeypatch, caplog):
    import services.dema_supertrend_indicators as dst_ind
    monkeypatch.setattr(dst_ind, "signal_series", lambda bars, **kw: (_ for _ in ()).throw(RuntimeError("boom")))
    with caplog.at_level("WARNING", logger="ict_alert_worker"):
        _run_gate(monkeypatch, gate_enabled=False, patch_signal=False)
    assert "dema supertrend alert failed for XAUUSD" in caplog.text


def test_board_backfill_does_not_fabricate_indicator_values(monkeypatch):
    board = _board_after_cycle_with_open_short(monkeypatch)
    rec = board["symbols"]["XAUUSD"]
    assert rec["trend"] == -1 and rec["entry_armed"] is False
    assert rec["dema"] is None and rec["above_dema"] is None
    assert rec["flipped_on_last_bar"] is False and rec["stale"] is True


def test_worker_reads_the_configured_window(monkeypatch):
    _, _, store = _run_gate(monkeypatch, gate_enabled=False)
    assert store.limits == [1000]


def test_symbol_below_min_bars_is_skipped_without_alert_or_trade(monkeypatch):
    import config
    monkeypatch.setattr(config, "DST_BARS", 699)          # KvStore devolve `limit` barras
    notified, _, store = _run_gate(monkeypatch, gate_enabled=False)
    assert notified == []
    assert (store.get_value("dst_trades_state") or {}).get("trades", []) == []


def test_risk_gate_blocks_dst_alert(monkeypatch):
    answers = {"news_risk": {"type": "score", "score": 0.9}}
    notified, gate_calls, _ = _run_gate(monkeypatch, answers=answers, mode="enforce")
    assert gate_calls, "gate must be consulted"
    assert notified == [], "NO-GO must suppress the toast"


def test_risk_gate_allows_dst_alert(monkeypatch):
    answers = {"news_risk": {"type": "score", "score": 0.1},
               "regime": {"type": "choice", "choice": "tendencia"}}
    notified, gate_calls, _ = _run_gate(monkeypatch, answers=answers)
    assert len(notified) == 1


def test_drex_failure_fails_open(monkeypatch):
    notified, gate_calls, _ = _run_gate(monkeypatch, raiser=RuntimeError("boom"))
    assert len(gate_calls) == 1
    assert len(notified) == 1, "Drex failure must not lose the signal"


def test_drex_risk_gate_disabled_bypasses(monkeypatch):
    notified, gate_calls, _ = _run_gate(monkeypatch, gate_enabled=False)
    assert gate_calls == []
    assert len(notified) == 1


def test_risk_gate_skips_call_without_key(monkeypatch):
    """No provider key configured: gate must not call Drex at all (fail-open)."""
    notified, gate_calls, _ = _run_gate(monkeypatch, api_key="")
    assert gate_calls == []
    assert len(notified) == 1


def test_risk_gate_uses_provider4_key(monkeypatch):
    _, gate_calls, _ = _run_gate(monkeypatch, api_key="sk-provider4")
    assert gate_calls and gate_calls[0]["api_key"] == "sk-provider4"


def test_risk_gate_uses_short_timeout(monkeypatch):
    """The gate runs inside the worker's hot loop: it must not wait 60s."""
    _, gate_calls, _ = _run_gate(monkeypatch)
    assert gate_calls and gate_calls[0]["timeout"] == 15


# ------------------------------------------------- Task 10: shadow mode + annotate
def test_shadow_mode_never_suppresses_but_records_the_veto(monkeypatch):
    """mode=shadow: NO_GO does not suppress, but the gate result is recorded
    on the paper trade (the control sample)."""
    answers = {"news_risk": {"type": "score", "score": 0.9}}
    notified, gate_calls, store = _run_gate(monkeypatch, answers=answers, mode="shadow")
    assert len(notified) == 1, "shadow mode must never suppress the toast"
    trades = (store.get_value("dst_trades_state") or {}).get("trades", [])
    assert trades, "paper trade opens in shadow mode too"
    gate = trades[0].get("gate")
    assert gate and gate["action"] == "NO_GO" and gate["mode"] == "shadow"
    assert gate["status"] == "ok" and gate["reasons"]


def test_enforce_mode_suppresses_the_alert_and_keeps_the_paper_trade(monkeypatch):
    """mode=enforce: NO_GO suppresses the toast, but the paper trade still
    opens (control sample) with the gate annotated in enforce mode."""
    answers = {"news_risk": {"type": "score", "score": 0.9}}
    notified, gate_calls, store = _run_gate(monkeypatch, answers=answers, mode="enforce")
    assert notified == [], "enforce NO_GO must suppress the toast"
    trades = (store.get_value("dst_trades_state") or {}).get("trades", [])
    assert trades, "paper trade must still open in enforce mode"
    assert trades[0]["gate"]["mode"] == "enforce"
    assert trades[0]["gate"]["action"] == "NO_GO"


def test_worker_passes_real_risk_context_to_the_gate(monkeypatch):
    """The gate call state carries the three risk keys + minutes_to_event."""
    answers = {"news_risk": {"type": "score", "score": 0.1}}
    notified, gate_calls, _ = _run_gate(monkeypatch, answers=answers, mode="shadow")
    assert gate_calls
    state = gate_calls[0]["state"]
    for key in ("atr_ratio", "dema_distance_atr", "flips_last_50"):
        assert key in state, key


def test_gate_failure_still_opens_trade_and_notifies(monkeypatch):
    """A Drex failure fails open in both modes: trade opens, toast goes out."""
    notified, gate_calls, store = _run_gate(monkeypatch, raiser=RuntimeError("boom"), mode="shadow")
    assert len(notified) == 1
    trades = (store.get_value("dst_trades_state") or {}).get("trades", [])
    assert trades, "paper trade opens even when the gate fails"


def test_catchup_open_on_unarmed_last_bar_is_still_gated_and_annotated(monkeypatch):
    """Critical #2 (final review): when process_bars replays missed bars it can
    OPEN a trade on an intermediate armed bar while the LAST signal is not
    armed. The gate must still run for this cycle and annotate the opened
    trade with gate={...}; the un-armed last bar fires no DST toast."""
    import services.ict.alert_worker as aw
    import services.dema_supertrend_indicators as dst_ind
    import services.ai.drex_adapter as drex_adapter

    monkeypatch.setattr(drex_adapter.settings, "api_key_4", lambda: "sk-test")
    monkeypatch.setattr(aw.config, "DST_DREX_RISK_GATE_MODE", "shadow")
    monkeypatch.setattr(aw.config, "DST_ALERT_SYMBOLS", ["XAUUSD"])
    monkeypatch.setattr(aw.config, "DST_ALERT_TIMEFRAME", "M15")
    monkeypatch.setattr(aw.config, "DST_DREX_RISK_GATE", True)
    # Cycle 1: only an un-armed bar (first sight -> tracker remembers it,
    # opens nothing). Cycle 2 replays the missed bars: the intermediate armed
    # bar OPENS the trade, the LAST bar is not armed (no flip, no wick data ->
    # the trade keeps running).
    sig0 = {**_armed_sig(), "time": "2026-11-06T09:45:00", "close": 1.22,
            "entry_armed": False, "flipped_on_last_bar": False}
    sig1 = {**_armed_sig(), "time": "2026-11-06T10:00:00", "close": 1.25}
    sig2 = {**_armed_sig(), "time": "2026-11-06T10:15:00", "close": 1.24,
            "entry_armed": False, "flipped_on_last_bar": False, "trend": 1}
    signals = iter([[sig0], [sig0, sig1, sig2]])
    monkeypatch.setattr(dst_ind, "signal_series", lambda bars, **kw: list(next(signals)))
    gate_calls = []
    monkeypatch.setattr(drex_adapter, "_systemone",
                        lambda state, questions, api_key, timeout=None: (
                            gate_calls.append({"state": state, "timeout": timeout}),
                            {"answers": {"news_risk": {"type": "score", "score": 0.1}}})[1])
    store = KvStore()
    notified, alerted = [], []
    w = _gate_worker(store, notified, alerted)
    w._dema_supertrend_alerts()
    w._last_dst_check = 0.0
    w._dema_supertrend_alerts()

    assert len(gate_calls) == 1, "gate must run on the catch-up cycle despite the un-armed last bar"
    trades = (store.get_value("dst_trades_state") or {}).get("trades", [])
    assert len(trades) == 1, "paper trade opens on the intermediate armed bar"
    assert trades[0]["entry_time"] == "2026-11-06T10:00:00"
    assert trades[0].get("gate"), "opened trade must be annotated with gate={...}"
    assert trades[0]["gate"]["action"] == "GO" and trades[0]["gate"]["mode"] == "shadow"
    assert alerted == [] and notified == [], "un-armed last bar fires no DST toast"
def _m5_bars(n=260, start=100.0):
    from datetime import datetime, timedelta
    rows = []
    price = start
    t0 = datetime(2026, 11, 1, 0, 0)
    for i in range(n):
        o = price
        c = price + 0.1
        rows.append({"time": (t0 + timedelta(minutes=5 * i)).strftime("%Y-%m-%dT%H:%M:%S"),
                     "open": o, "high": max(o, c) + 0.05, "low": min(o, c) - 0.05, "close": c})
        price = c
    return rows


def test_chart_returns_bars_and_indicator_series(client):
    """DEMA(200) has a 2x warm-up: only ~400 bars make the tail value defined."""
    api, store = client
    store.upsert_bars("XAUUSD", "M15", _m5_bars(420), keep=0)
    body = api.get("/api/dema-supertrend/chart?symbol=XAUUSD&timeframe=M15&count=420").json()
    assert body["ready"] is True
    assert len(body["bars"]) == 420
    assert len(body["dema"]) == 420
    assert len(body["supertrend"]) == 420
    assert body["dema"][0]["value"] is None        # warm-up
    assert body["dema"][-1]["value"] is not None   # defined at the tail
    assert body["supertrend"][-1]["value"] is not None
    assert body["supertrend"][-1]["trend"] in (1, -1)


def test_chart_insufficient_bars_returns_not_ready(client):
    api, store = client
    store.upsert_bars("XAUUSD", "M15", _m5_bars(50), keep=0)
    body = api.get("/api/dema-supertrend/chart?symbol=XAUUSD&timeframe=M15&count=50").json()
    assert body["ready"] is False and "reason" in body
