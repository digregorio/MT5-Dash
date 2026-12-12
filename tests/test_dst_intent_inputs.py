from datetime import datetime
from types import SimpleNamespace

import config
import services.ai.drex_adapter as drex_adapter
import services.dema_supertrend_indicators as indicators
import services.ict.alert_worker as alert_worker


NOW = datetime(2026, 11, 6, 10, 15)
INACTIONABLE = {
    "enabled": False,
    "mode": "shadow",
    "actionable": False,
    "risk": None,
    "market_context": None,
    "minutes_to_event": None,
}


def opening_signal(**overrides):
    signal = {
        "ready": True,
        "time": "2026-11-06T10:00:00",
        "close": 1.25,
        "trend": 1,
        "above_dema": True,
        "dema": 1.24,
        "supertrend_line": 1.23,
        "entry_armed": True,
        "flipped_on_last_bar": True,
        "plan": {"side": "long", "stop": 1.23, "exit": "close below Supertrend"},
    }
    signal.update(overrides)
    return signal


class OpeningTracker:
    """Ledger seam that records the exact inputs frozen for each opening."""

    def __init__(self):
        self.intents = {}
        self.inputs = {}
        self.processed = []
        self.last_bar = {}
        self.open = {}
        self._seq = 0

    def process_bars(self, symbol, timeframe, signals, *, intent_factory):
        self.processed.append(symbol)
        signal = signals[-1]
        inputs = intent_factory(signal)
        self.inputs[symbol] = inputs
        self._seq += 1
        trade = {
            "id": f"dst-{self._seq}",
            "symbol": symbol,
            "timeframe": timeframe,
            "direction": "long",
            # A durable trade may have a valid entry time even when a malformed
            # opening stub does not; actionable=False must still expire it.
            "entry_time": signal.get("time") or "2026-11-06T10:00:00",
            "entry_price": 1.25,
            "stop": 1.23,
            "exit_time": None,
        }
        event_id = f"{trade['id']}:opened"
        self.intents[event_id] = {
            "id": event_id,
            "kind": "opened",
            "trade": trade,
            "signal": signal,
            "inputs": inputs,
            "gate": None,
            "status": "pending_gate",
        }
        return [("opened", trade)]

    def update_intent(self, event_id, **fields):
        self.intents[event_id].update(fields)

    def _find(self, trade_id):
        return next(
            (event["trade"] for event in self.intents.values()
             if event["trade"]["id"] == trade_id),
            None,
        )

    def snapshot(self):
        return {"open": []}


class Store:
    def __init__(self, bars_by_symbol):
        self.bars_by_symbol = bars_by_symbol
        self.values = {}

    def list_bars(self, symbol, timeframe, limit):
        return self.bars_by_symbol[symbol]

    def get_value(self, key, default=None):
        return self.values.get(key, default)

    def set_value(self, key, value):
        self.values[key] = value


def run_worker(monkeypatch, signals_by_symbol):
    bars_by_symbol = {
        symbol: [{
            "time": signal.get("time") or "2026-11-06T10:00:00",
            "open": 1.24,
            "high": 1.26,
            "low": 1.22,
            "close": signal["close"],
        }]
        for symbol, signal in signals_by_symbol.items()
    }
    signal_iter = iter(signals_by_symbol.values())
    monkeypatch.setattr(indicators, "signal_series", lambda *args, **kwargs: [next(signal_iter)])
    monkeypatch.setattr(alert_worker, "capture_from_worker", lambda *args, **kwargs: None)
    monkeypatch.setattr(alert_worker, "server_now_from_offset", lambda offset: NOW)
    monkeypatch.setattr(config, "DST_ALERT_SYMBOLS", list(signals_by_symbol))
    monkeypatch.setattr(config, "DST_ALERT_TIMEFRAME", "M15")
    monkeypatch.setattr(config, "DST_BARS", 1)
    monkeypatch.setattr(config, "DST_MIN_BARS", 1)
    monkeypatch.setattr(config, "DST_DREX_RISK_GATE", True)
    monkeypatch.setattr(config, "DST_DREX_RISK_GATE_MODE", "shadow")
    monkeypatch.setattr(config, "ICT_CONTEXT_ENABLED", False)

    tracker = OpeningTracker()
    alerted, notified = [], []
    worker = object.__new__(alert_worker.IctAlertWorker)
    worker.store = Store(bars_by_symbol)
    worker._dst_tracker = tracker
    worker._last_dst_check = 0.0
    worker.offset = lambda: 0
    worker.symbols = {}
    worker.contracts = SimpleNamespace(context=lambda: {})
    worker._context_for = lambda *args: {}
    worker.prot_mgr = SimpleNamespace(is_muted=lambda *args: False)
    worker._alert = lambda kind, symbol, *args, **kwargs: alerted.append((kind, symbol))
    worker.notifier = SimpleNamespace(notify=lambda *args, **kwargs: (
        notified.append(args), {"sent": True, "receipt": "windows_toast_submitted"}
    )[1])
    worker._dema_supertrend_alerts()
    return tracker, alerted, notified


def test_real_signal_series_stub_carries_time():
    bar = {
        "time": "2026-11-06T10:00:00",
        "open": 1.24,
        "high": 1.26,
        "low": 1.22,
        "close": 1.25,
    }

    assert indicators.signal_series([bar]) == [
        {"ready": False, "time": "2026-11-06T10:00:00"}
    ]


def test_intent_inputs_tolerates_stub_without_time(monkeypatch):
    tracker, _, _ = run_worker(monkeypatch, {"MISSING": opening_signal(time="")})

    assert tracker.inputs.get("MISSING") == INACTIONABLE


def test_open_sig_without_time_is_inactionable_and_does_not_abort_other_symbols(monkeypatch):
    provider_calls = []

    def provider(symbol, timeframe, signal, **kwargs):
        provider_calls.append(symbol)
        return {"action": "GO", "status": "ok", "reasons": []}

    monkeypatch.setattr(drex_adapter, "dst_risk_gate", provider)
    tracker, alerted, notified = run_worker(monkeypatch, {
        "MISSING": opening_signal(time=""),
        "GOOD": opening_signal(),
    })

    assert tracker.processed == ["MISSING", "GOOD"]
    assert tracker.inputs.get("MISSING") == INACTIONABLE
    assert tracker.intents["dst-1:opened"]["status"] == "expired"
    assert provider_calls == ["GOOD"]
    assert alerted == [("DST_SIGNAL", "GOOD")]
    assert len(notified) == 1
