from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import config
import services.dema_supertrend_indicators as indicators
import services.ict.alert_worker as alert_worker
from services.dst_shadow_capture import checkpoint as real_checkpoint
from services.storage.dst_shadow_store import DstShadowStore


class Tracker:
    def __init__(self, calls, events):
        self.calls = calls
        self.events = events
        self.last_bar = {"EURUSD|M15": "before-bar"}
        self.open = {"EURUSD|M15": {"id": "before-open", "meta": {"state": "before"}}}

    def process_bars(self, symbol, timeframe, signals, *, intent_factory):
        self.calls.append("process")
        self.last_bar[f"{symbol}|{timeframe}"] = "after-bar"
        self.open[f"{symbol}|{timeframe}"] = {"id": "after-open", "meta": {"state": "after"}}
        return self.events

    def snapshot(self):
        return {"open": []}


def test_worker_captures_events_with_pre_ledger_checkpoint_before_retry(monkeypatch):
    calls = []
    events = [("opened", {"id": "dst-1", "symbol": "EURUSD", "timeframe": "M15"})]
    tracker = Tracker(calls, events)
    bars = [{"time": "2026-12-10T12:00:00", "open": 1.0, "high": 1.1, "low": 0.9, "close": 1.05}]
    signals = [{"time": "2026-12-10T12:00:00", "ready": False}]
    store = SimpleNamespace(
        list_bars=lambda symbol, timeframe, limit: bars,
        set_value=lambda key, value: None,
    )
    worker = object.__new__(alert_worker.IctAlertWorker)
    worker.store = store
    worker._dst_tracker = tracker
    worker._retry_dst_intents = lambda: calls.append("retry")
    captured = {}

    def checkpoint_spy(tracker_arg, symbol, timeframe):
        calls.append("checkpoint")
        return real_checkpoint(tracker_arg, symbol, timeframe)

    def capture_spy(worker_arg, **kwargs):
        calls.append("capture")
        captured.update(worker=worker_arg, **kwargs)

    monkeypatch.setattr(config, "DST_ALERT_SYMBOLS", ["EURUSD"])
    monkeypatch.setattr(config, "DST_ALERT_TIMEFRAME", "M15")
    monkeypatch.setattr(config, "DST_MIN_BARS", 1)
    monkeypatch.setattr(indicators, "signal_series", lambda *args, **kwargs: signals)
    monkeypatch.setattr(alert_worker, "checkpoint", checkpoint_spy, raising=False)
    monkeypatch.setattr(alert_worker, "capture_from_worker", capture_spy, raising=False)

    worker._dema_supertrend_alerts()

    assert calls == ["retry", "checkpoint", "process", "capture", "retry"]
    assert captured["worker"] is worker
    assert captured["symbol"] == "EURUSD"
    assert captured["timeframe"] == "M15"
    assert captured["bars"] is bars
    assert captured["signals"] is signals
    assert captured["events"] is events
    assert captured["before"] == {
        "last_bar": "before-bar",
        "open": {"id": "before-open", "meta": {"state": "before"}},
    }


class OperationalStore:
    def __init__(self):
        self.data = {}
        self.bars = [{"time": "2026-11-06T10:00:00", "open": 1.0, "high": 1.1,
                      "low": 0.9, "close": 1.05}]

    def get_value(self, key, default=None):
        return self.data.get(key, default)

    def set_value(self, key, value):
        self.data[key] = value

    def list_bars(self, symbol, timeframe, limit):
        return self.bars


def integration_worker(monkeypatch, case_dir, *, shadow_enabled):
    store = OperationalStore()
    alerted, notified = [], []
    worker = object.__new__(alert_worker.IctAlertWorker)
    worker.store = store
    worker.offset = lambda: 0
    worker.server_offset_hours = 0
    worker._context_for = lambda *args: {}
    worker._last_dst_check = 0.0
    worker._alert = lambda kind, symbol, canonical, timeframe, **kwargs: alerted.append(
        dict(kind=kind, symbol=symbol, timeframe=timeframe, **kwargs))
    worker.notifier = SimpleNamespace(notify=lambda *args, **kwargs: (
        notified.append(args), {"sent": True, "receipt": "windows_toast_submitted"})[1])
    archive = case_dir / "shadow.sqlite"
    monkeypatch.setattr(config, "DST_ALERT_SYMBOLS", ["EURUSD"])
    monkeypatch.setattr(config, "DST_ALERT_TIMEFRAME", "M15")
    monkeypatch.setattr(config, "DST_BARS", 1)
    monkeypatch.setattr(config, "DST_MIN_BARS", 1)
    monkeypatch.setattr(config, "DST_DREX_RISK_GATE", False)
    monkeypatch.setattr(config, "DST_DREX_RISK_GATE_MODE", "shadow")
    monkeypatch.setattr(config, "ICT_CONTEXT_ENABLED", False)
    monkeypatch.setattr(config, "DST_SHADOW_FILTERS_ENABLED", shadow_enabled)
    monkeypatch.setattr(config, "DST_SHADOW_MANIFEST_PATH",
                        Path("docs/experiments/dst-shadow-v1.manifest.json"))
    monkeypatch.setattr(config, "DST_SHADOW_DB_PATH", archive)
    monkeypatch.setattr(alert_worker, "server_now_from_offset",
                        lambda offset: datetime(2026, 11, 6, 10, 15))
    return SimpleNamespace(worker=worker, store=store, alerted=alerted,
                           notified=notified, archive=archive)


def run_cycle(monkeypatch, fixture, signal):
    monkeypatch.setattr(indicators, "signal_series", lambda *args, **kwargs: [signal])
    fixture.worker._last_dst_check = 0.0
    fixture.worker._dema_supertrend_alerts()


def opening_signal():
    return {"ready": True, "time": "2026-11-06T10:00:00", "close": 1.25,
            "trend": 1, "above_dema": True, "dema": 1.24, "supertrend_line": 1.23,
            "entry_armed": True, "flipped_on_last_bar": True,
            "plan": {"side": "long", "stop": 1.23, "exit": "close below Supertrend"}}


def closing_signal():
    return {**opening_signal(), "time": "2026-11-06T10:15:00", "close": 1.20,
            "bar_low": 1.22, "bar_high": 1.24, "entry_armed": False,
            "flipped_on_last_bar": False}


def assert_closed_suppressed(fixture):
    state = fixture.store.data["dst_trades_state"]
    assert len(state["trades"]) == 1
    assert state["trades"][0]["exit_time"] == "2026-11-06T10:15:00"
    assert state["trades"][0]["exit_price"] == 1.23
    closed = [event for event in state["intents"].values() if event["kind"] == "closed"]
    assert closed and all(event["status"] == "suppressed" and
                          event["reason"] == "dst_closed_alerts_disabled" for event in closed)
    assert [alert["kind"] for alert in fixture.alerted] == ["DST_SIGNAL"]
    assert len(fixture.notified) == 1 and fixture.notified[0][0] == "dst_signal"


def test_closed_event_reaches_shadow_without_feed_or_toast(monkeypatch, tmp_path):
    fixture = integration_worker(monkeypatch, tmp_path, shadow_enabled=True)
    run_cycle(monkeypatch, fixture, opening_signal())
    run_cycle(monkeypatch, fixture, closing_signal())

    archive = DstShadowStore(fixture.archive, readonly=True)
    events = archive.read_records("trade_event")
    assert [row["payload"]["event"] for row in events] == ["opened", "closed"]
    assert_closed_suppressed(fixture)

    # A later poll/retry neither recaptures nor re-emits the same identities.
    run_cycle(monkeypatch, fixture, closing_signal())
    repeated = archive.read_records("trade_event")
    assert [row["payload"]["event"] for row in repeated] == ["opened", "closed"]
    assert len({row["identity"] for row in repeated}) == 2
    assert_closed_suppressed(fixture)


def test_capture_failure_does_not_change_ledger_or_retry(monkeypatch, tmp_path):
    baseline = integration_worker(monkeypatch, tmp_path / "baseline", shadow_enabled=False)
    run_cycle(monkeypatch, baseline, opening_signal())
    run_cycle(monkeypatch, baseline, closing_signal())

    def fail_capture(*args, **kwargs):
        raise RuntimeError("capture failed outside its fail-open boundary")

    monkeypatch.setattr(alert_worker, "capture_from_worker", fail_capture)
    fixture = integration_worker(monkeypatch, tmp_path / "failure", shadow_enabled=False)
    retries = []
    real_retry = fixture.worker._retry_dst_intents

    def retry_spy():
        retries.append("retry")
        return real_retry()

    fixture.worker._retry_dst_intents = retry_spy
    run_cycle(monkeypatch, fixture, opening_signal())
    run_cycle(monkeypatch, fixture, closing_signal())

    assert retries == ["retry"] * 4
    assert fixture.store.data["dst_trades_state"] == baseline.store.data["dst_trades_state"]
    assert fixture.alerted == baseline.alerted
    assert fixture.notified == baseline.notified
    assert_closed_suppressed(fixture)


def test_disabled_capture_does_no_io(monkeypatch, tmp_path):
    # Disabled returns before manifest/store access; an enabled bad manifest is
    # likewise fail-open and cannot interrupt delivery or create the archive.
    for enabled, name in ((False, "disabled"), (True, "bad-manifest")):
        case_dir = tmp_path / name
        fixture = integration_worker(monkeypatch, case_dir, shadow_enabled=enabled)
        monkeypatch.setattr(config, "DST_SHADOW_MANIFEST_PATH", case_dir / "missing.json")
        run_cycle(monkeypatch, fixture, opening_signal())
        run_cycle(monkeypatch, fixture, closing_signal())

        assert not case_dir.exists()
        assert_closed_suppressed(fixture)
