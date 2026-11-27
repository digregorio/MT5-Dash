"""Durable DST cursor → gate → delivery, with no provider or market access."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
import config
from services.dema_supertrend_tracker import DemaSupertrendTracker, STATE_KEY
from services.ict.alert_worker import IctAlertWorker
from services.storage.sqlite_store import SQLiteStore
import services.dema_supertrend_indicators as indicators
import services.ai.drex_adapter as drex


NOW = datetime(2026, 11, 27, 12)


def sig(minute, trend=1, armed=True):
    return {"time": (NOW + timedelta(minutes=minute)).isoformat(), "ready": True,
            "trend": trend, "close": 100.0, "bar_low": 99.5, "bar_high": 100.5,
            "entry_armed": armed, "plan": {"stop": 99.0 if trend == 1 else 101.0, "exit": "flip"}}


def environment(tmp_path, monkeypatch, *, muted=False, receipt=None):
    store = SQLiteStore(tmp_path / "dst.sqlite")
    worker = object.__new__(IctAlertWorker)
    worker.store, worker.errors, worker.symbols = store, [], {"GOLD": "XAUUSD"}
    worker.offset = lambda: 0
    worker.prot_mgr = SimpleNamespace(is_muted=lambda *a: muted)
    worker._alert = lambda *a, **kw: None
    worker.contracts = SimpleNamespace(context=lambda: {"status": "missing"})
    calls, gates = [], []
    def notify(*a, **kw):
        calls.append((a, kw))
        return deepcopy(receipt if receipt is not None else {"sent": True})
    worker.notifier = SimpleNamespace(notify=notify)
    monkeypatch.setattr(config, "DST_ALERT_SYMBOLS", ["GOLD"])
    monkeypatch.setattr(config, "DST_ALERT_TIMEFRAME", "M15")
    monkeypatch.setattr(config, "DST_MIN_BARS", 1)
    monkeypatch.setattr(config, "DST_DREX_RISK_GATE", True)
    monkeypatch.setattr(config, "DST_DREX_RISK_GATE_MODE", "enforce")
    import services.ict.alert_worker as aw
    monkeypatch.setattr(aw, "server_now_from_offset", lambda offset: NOW + timedelta(minutes=45))
    monkeypatch.setattr(indicators, "dst_risk_context", lambda bars, signals, **kw: {"prefix": [s["time"] for s in signals]})
    def gate(symbol, tf, signal, **kw):
        gates.append((deepcopy(signal), deepcopy(kw)))
        return {"action": "NO_GO" if signal["trend"] == 1 else "GO", "status": "ok", "reasons": []}
    monkeypatch.setattr(drex, "dst_risk_gate", gate)
    return worker, store, calls, gates


def prepare(worker, store, monkeypatch, signals):
    tracker = DemaSupertrendTracker(store)
    tracker.last_bar["GOLD|M15"] = sig(-15)["time"]
    tracker._persist()
    worker._dst_tracker = tracker
    bars = [{"time": s["time"], "open": 100., "close": 100., "high": 101., "low": 99.} for s in signals]
    store.upsert_bars("GOLD", "M15", bars)
    monkeypatch.setattr(indicators, "signal_series", lambda *a, **kw: deepcopy(signals))


def test_every_opening_has_own_causal_gate_and_latest_signal_cannot_inherit_veto(tmp_path, monkeypatch):
    w, store, calls, gates = environment(tmp_path, monkeypatch)
    prepare(w, store, monkeypatch, [sig(0), sig(15, -1), sig(30, -1)])
    w._dema_supertrend_alerts()
    assert len(gates) == 2
    assert gates[0][1]["risk"]["prefix"] == [sig(0)["time"]]
    assert gates[1][1]["risk"]["prefix"] == [sig(0)["time"], sig(15)["time"]]
    trades = sorted(DemaSupertrendTracker(store).trades, key=lambda t: t["entry_time"])
    assert [t["gate"]["action"] for t in trades] == ["NO_GO", "GO"]
    # No new opening at 12:30: never toast that final armed signal as a new trade.
    assert not any(a[0] == "dst_signal" for a, _ in calls)


def test_restart_recovers_gate_inputs_without_symbols_bars_or_new_signal(tmp_path, monkeypatch):
    w, store, calls, gates = environment(tmp_path, monkeypatch)
    prepare(w, store, monkeypatch, [sig(30, -1)])
    with monkeypatch.context() as pause:
        pause.setattr(w, "_retry_dst_intents", lambda: None)
        w._dema_supertrend_alerts()
    assert not gates and not calls
    assert store.get_value(STATE_KEY).get("intents")
    # A fresh worker shares only the persisted store, not tracker memory.
    del w._dst_tracker
    monkeypatch.setattr(config, "DST_ALERT_SYMBOLS", [])
    monkeypatch.setattr(store, "list_bars", lambda *a, **kw: pytest.fail("recovery must not read bars"))
    w._dema_supertrend_alerts()
    assert len(gates) == 1 and gates[0][1]["risk"]["prefix"] == [sig(30)["time"]]
    assert len(calls) == 1


@pytest.mark.parametrize("receipt,status", [
    ({"sent": False, "reason": "transport_failed"}, "pending"),
    ({"sent": True, "receipt": "dry_run"}, "simulated"),
    ({"sent": False, "receipt": "unconfirmed"}, "delivery_unknown"),
    ({"sent": False, "reason": "receipt_pending"}, "delivery_unknown"),
    ({"sent": True, "receipt": "windows_toast_submitted", "channels": {"toast": True}}, "delivered"),
    ({"sent": True, "receipt": "ntfy_http_accepted"}, "delivered"),
    ({"sent": True}, "delivered"),
])
def test_receipt_state_survives_restart_and_controls_retry(tmp_path, monkeypatch, receipt, status):
    w, store, calls, gates = environment(tmp_path, monkeypatch, receipt=receipt)
    prepare(w, store, monkeypatch, [sig(30, -1)])
    w._dema_supertrend_alerts()
    intents = store.get_value(STATE_KEY).get("intents") or {}
    assert len(intents) == 1
    event = next(iter(intents.values()))
    assert event["status"] == status
    assert event["delivery"] == receipt
    assert event.get("pushed", False) is (status == "delivered")
    assert event.get("delivered", False) is (status == "delivered")
    assert event.get("delivery_confirmed", False) is False
    del w._dst_tracker
    monkeypatch.setattr(config, "DST_ALERT_SYMBOLS", [])
    w._dema_supertrend_alerts()
    assert len(gates) == 1
    assert len(calls) == (2 if status == "pending" else 1)


def test_mute_suppresses_delivery_not_ledger_or_gate(tmp_path, monkeypatch):
    w, store, calls, gates = environment(tmp_path, monkeypatch, muted=True)
    prepare(w, store, monkeypatch, [sig(0), sig(15, -1), sig(30, -1, False)])
    w._dema_supertrend_alerts()
    assert len(DemaSupertrendTracker(store).trades) == 2
    assert len(gates) == 2
    assert not calls


def test_failed_cursor_persist_rolls_back_memory_and_no_gate_delivery(tmp_path, monkeypatch):
    w, store, calls, gates = environment(tmp_path, monkeypatch)
    prepare(w, store, monkeypatch, [sig(30, -1)])
    def fail(*a, **kw):
        raise RuntimeError("disk busy")
    monkeypatch.setattr(store, "save_dst_state", fail)
    w._dema_supertrend_alerts()
    assert not calls and not gates
    assert w._dst_tracker.last_bar["GOLD|M15"] == sig(-15)["time"]


def test_persisted_veto_cannot_be_bypassed_on_restart(tmp_path, monkeypatch):
    w, store, calls, gates = environment(tmp_path, monkeypatch)
    prepare(w, store, monkeypatch, [sig(30)])
    w._dema_supertrend_alerts()
    assert len(gates) == 1 and not calls
    del w._dst_tracker
    monkeypatch.setattr(config, "DST_ALERT_SYMBOLS", [])
    w._dema_supertrend_alerts()
    assert len(gates) == 1 and not calls


def test_gate_commit_failure_cannot_notify_and_retries_original_inputs(tmp_path, monkeypatch):
    w, store, calls, gates = environment(tmp_path, monkeypatch)
    prepare(w, store, monkeypatch, [sig(30)])
    save = store.save_dst_state
    def fail_gate(trades, state):
        if any(e.get("gate") for e in state.get("intents", {}).values()):
            raise RuntimeError("gate write failed")
        return save(trades, state)
    with monkeypatch.context() as failure:
        failure.setattr(store, "save_dst_state", fail_gate)
        w._dema_supertrend_alerts()
    assert len(gates) == 1 and not calls
    assert next(iter(store.get_value(STATE_KEY)["intents"].values()))["status"] == "pending_gate"
    del w._dst_tracker
    monkeypatch.setattr(config, "DST_ALERT_SYMBOLS", [])
    w._dema_supertrend_alerts()
    assert len(gates) == 2 and gates[0] == gates[1] and not calls
    assert next(iter(store.get_value(STATE_KEY)["intents"].values()))["status"] == "vetoed"
    del w._dst_tracker
    monkeypatch.setattr(config, "DST_ALERT_SYMBOLS", [])
    w._dema_supertrend_alerts()
    assert len(gates) == 2 and not calls


@pytest.mark.parametrize("failure", ["write_ahead", "notify", "ack"])
def test_delivery_crash_boundaries_never_blindly_resend(tmp_path, monkeypatch, failure):
    w, store, calls, gates = environment(tmp_path, monkeypatch)
    prepare(w, store, monkeypatch, [sig(30, -1)])
    save, notify = store.save_dst_state, w.notifier.notify
    def fail_write(trades, state):
        events = state.get("intents", {}).values()
        if any(e.get("status") == ("delivery_unknown" if failure == "write_ahead" else "delivered") for e in events):
            raise RuntimeError("synthetic interrupted write")
        return save(trades, state)
    def fail_notify(*args, **kwargs):
        notify(*args, **kwargs)
        raise RuntimeError("provider outcome unknown")
    with monkeypatch.context() as crash:
        if failure == "notify":
            crash.setattr(w.notifier, "notify", fail_notify)
        else:
            crash.setattr(store, "save_dst_state", fail_write)
        w._dema_supertrend_alerts()
    event = next(iter(store.get_value(STATE_KEY)["intents"].values()))
    assert event["status"] == ("pending" if failure == "write_ahead" else "delivery_unknown")
    assert len(calls) == (0 if failure == "write_ahead" else 1)
    del w._dst_tracker
    monkeypatch.setattr(config, "DST_ALERT_SYMBOLS", [])
    w._dema_supertrend_alerts()
    assert len(gates) == 1  # The committed gate is never evaluated again.
    assert len(calls) == 1


def test_run_cycle_recovers_dst_once_before_unavailable_mt5_return(tmp_path, monkeypatch):
    w, store, calls, gates = environment(tmp_path, monkeypatch, receipt={"sent": False, "reason": "transport_failed"})
    prepare(w, store, monkeypatch, [sig(30, -1)])
    with monkeypatch.context() as pause:
        pause.setattr(w, "_retry_dst_intents", lambda: None)
        w._dema_supertrend_alerts()
    # Use the normal synthetic worker so publish/operational-return paths are real.
    from test_ict_worker_integration_regressions import make_worker
    recovered, _, _ = make_worker(tmp_path, monkeypatch)
    recovered.store = store
    recovered.notifier.notify = w.notifier.notify
    recovered._alert = w._alert
    monkeypatch.setattr(recovered, "worker_ready", lambda: False)
    recovered.run_cycle()
    assert len(calls) == 1 and len(gates) == 1
    recovered.run_cycle()
    assert len(calls) == 2 and len(gates) == 1


@pytest.mark.parametrize("latest_minute,expected_news", [(30, 5), (-60, None)])
def test_current_opening_freezes_real_news_minutes_and_restart_does_not_refresh(tmp_path, monkeypatch, latest_minute, expected_news):
    import services.ict.alert_worker as aw
    w, store, calls, gates = environment(tmp_path, monkeypatch)
    now = (NOW + timedelta(minutes=45)).replace(tzinfo=timezone.utc)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz else now.replace(tzinfo=None)

    monkeypatch.setattr(aw, "datetime", Clock)
    context = {"status": "live", "events": [
        {"currency": "EUR", "scheduled_at": (now + timedelta(minutes=1)).isoformat()},
        {"currency": "USD", "scheduled_at": (now + timedelta(minutes=5)).isoformat()}]}
    w.contracts.context = lambda: deepcopy(context)
    assert aw.minutes_to_next_event(context["events"], {"USD"}) == 5  # Real helper, not a stub.
    prepare(w, store, monkeypatch, [sig(latest_minute, -1)])
    # Older latest bar must also be processed, not hidden by the seeded cursor.
    w._dst_tracker.last_bar["GOLD|M15"] = sig(latest_minute - 15)["time"]
    w._dst_tracker._persist()
    with monkeypatch.context() as pause:
        pause.setattr(w, "_retry_dst_intents", lambda: None)
        w._dema_supertrend_alerts()
    event = next(iter(store.get_value(STATE_KEY)["intents"].values()))
    assert event["inputs"]["minutes_to_event"] == expected_news
    assert event["inputs"]["actionable"] is (latest_minute == 30)
    # Reboot shares only durable state; current news has since changed.
    del w._dst_tracker
    context["events"] = [{"currency": "USD", "scheduled_at": (now + timedelta(minutes=1)).isoformat()}]
    monkeypatch.setattr(config, "DST_ALERT_SYMBOLS", [])
    monkeypatch.setattr(w.contracts, "context", lambda: pytest.fail("retry must not read new news"))
    w._dema_supertrend_alerts()
    assert len(gates) == 1
    assert gates[0][1]["minutes_to_event"] == expected_news


def test_missing_news_does_not_rollback_current_opening_or_block_durable_gate(tmp_path, monkeypatch):
    w, store, calls, gates = environment(tmp_path, monkeypatch)
    prepare(w, store, monkeypatch, [sig(30, -1)])
    monkeypatch.setattr(w.contracts, "context", lambda: (_ for _ in ()).throw(OSError("news unavailable")))
    w._dema_supertrend_alerts()
    tracker = DemaSupertrendTracker(store)
    assert len(tracker.trades) == 1
    assert len(gates) == 1 and gates[0][1]["minutes_to_event"] is None
    assert len(calls) == 1
    assert tracker.last_bar["GOLD|M15"] == sig(30)["time"]
