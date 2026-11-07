"""Live DEMA Supertrend ledger: persistence, stop/exit rules and ranking."""
from __future__ import annotations

from services.dema_supertrend_tracker import DemaSupertrendTracker, compute_ranking_full, overall_stats


class FakeStore:
    def __init__(self):
        self.values: dict = {}

    def get_value(self, key, default=None):
        return self.values.get(key, default)

    def set_value(self, key, value):
        self.values[key] = value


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
    events = tracker.process_signal("XAUUSD", "M15", _sig("t5", trend=-1, armed=True, close=104.0, low=103.0, high=104.5, stop=103.5))
    closed = events[0][1]
    assert closed["exit_reason"] == "supertrend_exit" and closed["exit_price"] == 104.0
    assert closed["profit_r"] == 2.0  # 4 points / 2 points of risk
    # flip while armed: re-entry allowed on the same bar (short now)
    opened = [t for k, t in events if k == "opened"]
    assert opened and opened[0]["direction"] == "short" and opened[0]["entry_price"] == 104.0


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
