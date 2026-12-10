"""Live DEMA Supertrend ledger: persistence, stop/exit rules and ranking."""
from __future__ import annotations

import json
import logging

import pytest

from services.dema_supertrend_tracker import DemaSupertrendTracker, compute_ranking_full, overall_stats


class FakeStore:
    def __init__(self):
        self.values: dict = {}

    def get_value(self, key, default=None):
        return self.values.get(key, default)

    def set_value(self, key, value):
        self.values[key] = value


class JsonStore:
    """Round-trips through JSON like the real kv store (FakeStore hides identity bugs)."""

    def __init__(self):
        self.kv: dict = {}

    def get_value(self, key, default=None):
        return json.loads(self.kv[key]) if key in self.kv else default

    def set_value(self, key, value):
        self.kv[key] = json.dumps(value)


def _sig(time: str, *, trend: int, armed: bool, close: float, low: float, high: float, stop: float):
    return {
        "ready": True, "time": time, "close": close, "bar_low": low, "bar_high": high,
        "dema": close - 1.0, "above_dema": trend == 1, "trend": trend,
        "supertrend_line": stop, "flipped_on_last_bar": armed, "entry_armed": armed,
        "plan": {"side": "long" if trend == 1 else "short", "stop": stop, "exit": "flip"},
    }


def test_armed_signal_opens_trade_and_same_bar_never_replays():
    store = FakeStore()
    tracker = DemaSupertrendTracker(store)
    events = tracker.process_signal("XAUUSD", "M15", _sig("t1", trend=1, armed=True, close=100.0, low=99.5, high=100.5, stop=98.0))
    assert [k for k, _ in events] == ["opened"]
    trade = events[0][1]
    assert trade["direction"] == "long" and trade["entry_price"] == 100.0 and trade["stop"] == 98.0
    # same bar again: nothing
    assert tracker.process_signal("XAUUSD", "M15", _sig("t1", trend=1, armed=True, close=100.0, low=99.5, high=100.5, stop=98.0)) == []


def test_stop_hit_uses_the_bar_low_and_scores_minus_one_r():
    store = FakeStore()
    tracker = DemaSupertrendTracker(store)
    tracker.process_signal("XAUUSD", "M15", _sig("t1", trend=1, armed=True, close=100.0, low=99.5, high=100.5, stop=98.0))
    # next bar dips into the stop
    events = tracker.process_signal("XAUUSD", "M15", _sig("t2", trend=1, armed=False, close=97.5, low=97.4, high=98.2, stop=98.0))
    kinds = [k for k, _ in events]
    assert kinds == ["closed"]
    closed = events[0][1]
    assert closed["exit_reason"] == "stop_loss" and closed["exit_price"] == 98.0
    assert closed["profit_r"] == -1.0
    assert "XAUUSD|M15" not in tracker.open


def test_supertrend_flip_exits_at_close_with_positive_r():
    store = FakeStore()
    tracker = DemaSupertrendTracker(store)
    tracker.process_signal("XAUUSD", "M15", _sig("t1", trend=1, armed=True, close=100.0, low=99.5, high=100.5, stop=98.0))
    # rally then bearish flip at a higher close
    events = tracker.process_signal("XAUUSD", "M15", _sig("t5", trend=-1, armed=True, close=104.0, low=103.0, high=104.5, stop=105.5))
    closed = events[0][1]
    assert closed["exit_reason"] == "supertrend_exit" and closed["exit_price"] == 104.0
    assert closed["profit_r"] == 2.0  # 4 points / 2 points of risk
    # flip while armed: re-entry allowed on the same bar (short now)
    opened = [t for k, t in events if k == "opened"]
    assert opened and opened[0]["direction"] == "short" and opened[0]["entry_price"] == 104.0


def test_wrong_side_stop_never_opens_ledger_or_intent():
    store = JsonStore()
    tracker = DemaSupertrendTracker(store)
    intent_inputs = []

    events = tracker.process_signal(
        "XAUUSD", "M15",
        _sig("t1", trend=1, armed=True, close=100.0, low=99.5, high=100.5, stop=101.0),
        intent_factory=lambda sig: intent_inputs.append(sig) or {"ready": True},
    )

    assert events == []
    assert tracker.trades == [] and tracker.open == {} and tracker.intents == {}
    assert tracker._seq == 0 and intent_inputs == []
    assert tracker.last_bar["XAUUSD|M15"] == "t1"
    assert store.get_value("dst_trades_state")["last_bar"]["XAUUSD|M15"] == "t1"


def test_valid_close_survives_rejected_reentry():
    tracker = DemaSupertrendTracker(JsonStore())
    tracker.process_signal(
        "XAUUSD", "M15",
        _sig("t1", trend=1, armed=True, close=100.0, low=99.5, high=100.5, stop=98.0),
    )

    events = tracker.process_signal(
        "XAUUSD", "M15",
        _sig("t2", trend=-1, armed=True, close=104.0, low=103.0, high=104.5, stop=103.5),
    )

    assert [kind for kind, _ in events] == ["closed"]
    assert events[0][1]["exit_reason"] == "supertrend_exit"
    assert tracker.open == {}
    assert set(tracker.intents) == {"dst-1:opened", "dst-1:closed"}
    assert not any(event_id.startswith("dst-2:") for event_id in tracker.intents)
    assert tracker.last_bar["XAUUSD|M15"] == "t2"


def test_rejected_entry_write_failure_rolls_back_cursor():
    class FailingStore(FakeStore):
        def set_value(self, key, value):
            raise OSError("injected write failure")

    tracker = DemaSupertrendTracker(FailingStore())
    with pytest.raises(OSError, match="injected write failure"):
        tracker.process_signal(
            "XAUUSD", "M15",
            _sig("t1", trend=1, armed=True, close=100.0, low=99.5, high=100.5, stop=101.0),
        )

    assert tracker.last_bar == {}
    assert tracker.trades == [] and tracker.open == {} and tracker.intents == {}
    assert tracker._seq == 0


def test_ranking_and_stats_from_ledger():
    store = FakeStore()
    tracker = DemaSupertrendTracker(store)
    tracker.process_signal("XAUUSD", "M15", _sig("t1", trend=1, armed=True, close=100.0, low=99.5, high=100.5, stop=98.0))
    tracker.process_signal("XAUUSD", "M15", _sig("t2", trend=1, armed=False, close=104.0, low=103.0, high=104.5, stop=98.0))
    tracker.process_signal("XAUUSD", "M15", _sig("t3", trend=-1, armed=True, close=103.0, low=102.0, high=103.5, stop=105.5))
    tracker.process_signal("EURUSD", "M15", _sig("t4", trend=-1, armed=True, close=1.10, low=1.0995, high=1.1005, stop=1.1020))
    snap = tracker.snapshot()
    stats = snap["stats"]
    assert stats["closed_trades"] == 1 and stats["wins"] == 1
    assert stats["open_trades"] == 2 and stats["total_r"] == 1.5  # (103-100)/2R
    ranking = snap["ranking"]
    top = ranking[0]
    assert top["key"] == "XAUUSD|M15|long" and top["expectancy_r"] == 1.5 and top["profit_factor"] is None


def test_state_survives_a_restart():
    store = FakeStore()
    tracker = DemaSupertrendTracker(store)
    tracker.process_signal("XAUUSD", "M15", _sig("t1", trend=1, armed=True, close=100.0, low=99.5, high=100.5, stop=98.0))
    restarted = DemaSupertrendTracker(store)
    assert "XAUUSD|M15" in restarted.open
    # and it does not reprocess the already-seen bar
    assert restarted.process_signal("XAUUSD", "M15", _sig("t1", trend=1, armed=True, close=100.0, low=99.5, high=100.5, stop=98.0)) == []


def test_compute_ranking_full_profit_factor():
    trades = [
        {"symbol": "A", "timeframe": "M15", "direction": "long", "exit_price": 1.0, "profit_r": 2.0, "exit_time": "t2"},
        {"symbol": "A", "timeframe": "M15", "direction": "long", "exit_price": 1.0, "profit_r": -1.0, "exit_time": "t3"},
    ]
    ranking = compute_ranking_full(trades)
    assert ranking[0]["profit_factor"] == 2.0
    stats = overall_stats(trades)
    assert stats["closed_trades"] == 2 and stats["win_rate"] == 0.5 and stats["total_r"] == 1.0


def test_close_after_restart_is_persisted_in_the_ledger():
    store = JsonStore()
    DemaSupertrendTracker(store).process_signal(
        "XAUUSD", "M15", _sig("t1", trend=1, armed=True, close=100.0, low=99.5, high=100.5, stop=98.0))
    restarted = DemaSupertrendTracker(store)
    events = restarted.process_signal(
        "XAUUSD", "M15", _sig("t2", trend=1, armed=False, close=97.5, low=97.4, high=98.2, stop=98.0))
    assert [k for k, _ in events] == ["closed"]
    state = store.get_value("dst_trades_state")
    assert state["open"] == {}
    assert state["trades"][0]["exit_reason"] == "stop_loss" and state["trades"][0]["exit_price"] == 98.0
    stats = restarted.snapshot()["stats"]
    assert stats["closed_trades"] == 1 and stats["open_trades"] == 0 and stats["total_r"] == -1.0


def test_open_entry_missing_from_trades_is_readopted_not_lost():
    store = JsonStore()
    orphan_open = {"id": "dst-9", "symbol": "XAUUSD", "timeframe": "M15", "direction": "long",
                   "entry_time": "t1", "entry_price": 100.0, "stop": 98.0,
                   "exit_time": None, "exit_price": None, "exit_reason": "open", "profit_r": 0.0}
    store.set_value("dst_trades_state", {"trades": [], "open": {"XAUUSD|M15": orphan_open}, "last_bar": {}, "seq": 9})
    tracker = DemaSupertrendTracker(store)
    assert tracker.open["XAUUSD|M15"] is tracker.trades[0]


def test_malformed_state_preserves_valid_entries_and_warns(caplog):
    store = JsonStore()
    valid_trade = {"id": "dst-valid"}
    store.set_value("dst_trades_state", {
        "trades": [valid_trade, {"id": ["bad"]}, {"id": {"bad": True}}, {"symbol": "X"}, "garbage"],
        "open": {
            "X|M15": {"id": "dst-valid"},
            "list-id": {"id": ["bad"]},
            "dict-id": {"id": {"bad": True}},
            "none": None,
        },
        "seq": "7",
    })
    caplog.set_level(logging.WARNING, logger="dema_supertrend_tracker")
    tracker = DemaSupertrendTracker(store)
    assert tracker.trades == [valid_trade]
    assert tracker.open["X|M15"] is tracker.trades[0]
    assert len(tracker.open) == 1 and tracker._seq == 7
    warnings = [r for r in caplog.records if "Discarding malformed" in r.message]
    assert len(warnings) == 7


def test_annotate_persists_fields_on_trade():
    store = JsonStore()
    tracker = DemaSupertrendTracker(store)
    tracker.process_signal("XAUUSD", "M15", _sig("t1", trend=1, armed=True, close=100.0, low=99.5, high=100.5, stop=98.0))
    assert tracker.annotate("dst-1", gate={"action": "NO_GO", "status": "ok", "reasons": ["x"], "mode": "shadow"}) is True
    reloaded = DemaSupertrendTracker(store)
    assert reloaded.trades[0]["gate"]["action"] == "NO_GO"
    assert reloaded.trades[0]["gate"]["mode"] == "shadow"


def test_annotate_unknown_trade_returns_false():
    assert DemaSupertrendTracker(FakeStore()).annotate("nope", gate={"a": 1}) is False


# ------------------------------------------------------- missed bars (Task 7)
def test_persistence_keeps_open_trade_and_500_latest_closed():
    store = JsonStore()
    open_trade = {"id": "dst-open", "exit_price": None}
    closed = [{"id": f"dst-{n}", "exit_price": 1.0} for n in range(501)]
    store.set_value("dst_trades_state", {
        "trades": [open_trade, *closed],
        "open": {"XAUUSD|M15": open_trade},
    })
    tracker = DemaSupertrendTracker(store)
    tracker._persist()
    trades = store.get_value("dst_trades_state")["trades"]
    assert len(trades) == 501
    assert trades[0]["id"] == "dst-open"
    assert [t["id"] for t in trades[1:]] == [f"dst-{n}" for n in range(1, 501)]


# ------------------------------------------------------- missed bars (Task 7)
def test_process_bars_catches_a_stop_hit_while_the_worker_was_down():
    store = JsonStore()
    t = DemaSupertrendTracker(store)
    t.process_signal("XAUUSD", "M15", _sig("t1", trend=1, armed=True, close=100.0, low=99.5, high=100.5, stop=98.0))
    missed = [_sig("t1", trend=1, armed=True, close=100.0, low=99.5, high=100.5, stop=98.0),
              _sig("t2", trend=1, armed=False, close=99.0, low=97.5, high=100.0, stop=98.0),   # stop tocado aqui
              _sig("t3", trend=1, armed=False, close=101.0, low=100.0, high=101.5, stop=98.0)]
    events = DemaSupertrendTracker(store).process_bars("XAUUSD", "M15", missed)
    assert [(k, tr["exit_time"]) for k, tr in events] == [("closed", "t2")]


def test_process_bars_first_sight_only_uses_the_last_bar():
    t = DemaSupertrendTracker(JsonStore())
    history = [_sig("t1", trend=1, armed=True, close=100.0, low=99.5, high=100.5, stop=98.0),
               _sig("t2", trend=1, armed=False, close=101.0, low=100.5, high=101.5, stop=98.0)]
    assert t.process_bars("XAUUSD", "M15", history) == [] and t.trades == []


def test_replay_resumes_after_opaque_cursor_across_digit_boundary_and_restart():
    store = JsonStore()
    t = DemaSupertrendTracker(store)
    signals = [_sig(label, trend=1, armed=(i == 0), close=100., low=97. if i == 1 else 99., high=101., stop=98.)
               for i, label in enumerate(["b59", "b60", "b100"])]
    t.process_signal("X", "M15", signals[0])
    restarted = DemaSupertrendTracker(store)
    events = restarted.process_bars("X", "M15", signals)
    assert [(kind, tr["exit_time"]) for kind, tr in events] == [("closed", "b60")]
    assert restarted.last_bar["X|M15"] == "b100"
    assert DemaSupertrendTracker(store).process_bars("X", "M15", signals) == []


def test_iso_cursor_rejects_older_bar_even_when_it_would_stop_open_trade():
    tracker = DemaSupertrendTracker(JsonStore())
    tracker.process_signal("X", "M15", _sig("2026-11-27T12:15:00", trend=1, armed=True, close=100., low=99., high=101., stop=98.))
    assert tracker.process_signal("X", "M15", _sig("2026-11-27T12:00:00", trend=1, armed=False, close=97., low=96., high=100., stop=98.)) == []
    assert tracker.open["X|M15"]["exit_time"] is None


def test_first_seen_seed_logs_ignored_history_without_replay(caplog):
    tracker = DemaSupertrendTracker(JsonStore())
    history = [
        _sig(f"t{i}", trend=1, armed=False, close=100.0, low=99.0, high=101.0, stop=98.0)
        for i in range(100)
    ]

    with caplog.at_level(logging.INFO, logger="dema_supertrend_tracker"):
        events = tracker.process_bars("X", "M15", history)

    assert events == [] and tracker.trades == []
    assert tracker.last_bar["X|M15"] == "t99"
    record = next(record for record in caplog.records if record.getMessage() == "dst_seed")
    assert (record.symbol, record.timeframe) == ("X", "M15")
    assert record.received_bars == 100
    assert record.ignored_bars == 99
    assert record.processed_bars == 1


def test_seed_write_failure_has_no_success_log_or_advanced_cursor(caplog):
    class FailingStore(JsonStore):
        def set_value(self, key, value):
            raise OSError("injected write failure")

    tracker = DemaSupertrendTracker(FailingStore())
    history = [_sig("t1", trend=1, armed=True, close=100.0, low=99.0, high=101.0, stop=98.0)]
    with caplog.at_level(logging.INFO, logger="dema_supertrend_tracker"):
        with pytest.raises(OSError, match="injected write failure"):
            tracker.process_bars("X", "M15", history)

    assert tracker.last_bar == {} and tracker.trades == [] and tracker.intents == {}
    assert not [record for record in caplog.records if record.getMessage() == "dst_seed"]


def test_restart_with_cursor_replays_only_new_bars(caplog):
    store = JsonStore()
    tracker = DemaSupertrendTracker(store)
    tracker.process_signal(
        "X", "M15", _sig("t1", trend=1, armed=True, close=100.0, low=99.0, high=101.0, stop=98.0)
    )
    history = [
        _sig("t1", trend=1, armed=True, close=100.0, low=99.0, high=101.0, stop=98.0),
        _sig("t2", trend=1, armed=False, close=99.0, low=97.0, high=100.0, stop=98.0),
        _sig("t3", trend=1, armed=False, close=101.0, low=100.0, high=102.0, stop=98.0),
    ]

    with caplog.at_level(logging.INFO, logger="dema_supertrend_tracker"):
        events = DemaSupertrendTracker(store).process_bars("X", "M15", history)

    assert [(kind, trade["exit_time"]) for kind, trade in events] == [("closed", "t2")]
    assert not [record for record in caplog.records if record.getMessage() == "dst_seed"]


def test_resume_with_cursor_missing_from_batch_logs_warning(caplog):
    tracker = DemaSupertrendTracker(JsonStore())
    tracker.process_signal(
        "X", "M15", _sig("t1", trend=1, armed=True, close=100.0, low=99.0, high=101.0, stop=98.0)
    )
    later = [
        _sig("t2", trend=1, armed=False, close=100.0, low=99.0, high=101.0, stop=98.0),
        _sig("t3", trend=1, armed=False, close=101.0, low=100.0, high=102.0, stop=98.0),
    ]

    with caplog.at_level(logging.WARNING, logger="dema_supertrend_tracker"):
        tracker.process_bars("X", "M15", later)

    record = next(record for record in caplog.records if record.getMessage() == "dst_resume_cursor_missing")
    assert record.cursor == "t1" and record.received_bars == 2
    assert tracker.last_bar["X|M15"] == "t3"


@pytest.mark.parametrize("signals", [[], [{"ready": False, "time": "t1"}]])
def test_empty_or_unready_seed_has_no_success_log_or_cursor(signals, caplog):
    tracker = DemaSupertrendTracker(JsonStore())

    with caplog.at_level(logging.INFO, logger="dema_supertrend_tracker"):
        assert tracker.process_bars("X", "M15", signals) == []

    assert tracker.last_bar == {} and tracker.trades == []
    assert not [record for record in caplog.records if record.getMessage() == "dst_seed"]
