"""Unit tests for services.ict.protections.ProtectionManager."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest

from services.ict.protections import ProtectionManager, TIMEFRAME_SECONDS, _parse_ts
from services.storage.sqlite_store import SQLiteStore

UTC = timezone.utc


def _idea(idea_id: str, *, source="live", symbol="GOLD", canonical_symbol="XAUUSD",
          timeframe="M15", direction="long", state="stop", tracking=True,
          score=70, detected_at="2026-10-20T10:00:00", resolved_at: str | None = None,
          outcome: str | None = None, result_r: float | None = None) -> dict[str, Any]:
    return {
        "idea_id": idea_id,
        "source": source,
        "symbol": symbol,
        "canonical_symbol": canonical_symbol,
        "timeframe": timeframe,
        "direction": direction,
        "state": state,
        "tracking": tracking,
        "score": score,
        "tier": "A",
        "detected_at": detected_at,
        "resolved_at": resolved_at,
        "outcome": outcome,
        "result_r": result_r,
    }


def _store(tmp_path, ideas: list[dict]) -> SQLiteStore:
    store = SQLiteStore(tmp_path / "ops.sqlite")
    if ideas:
        store.upsert_ideas(ideas)
    return store


def _now_iso(offset_seconds: float = 0.0) -> str:
    return (datetime.now(tz=UTC) + _timedelta(seconds=offset_seconds)).isoformat(timespec="seconds")


def _timedelta(**kwargs):
    from datetime import timedelta
    return timedelta(**kwargs)


# ---------------------------------------------------------------- cooldown
def test_cooldown_mutes_symbol_after_loss(tmp_path):
    """A loss resolved just now should mute (symbol, tf) for the cooldown window."""
    recent_loss = _idea("c1", state="stop", outcome="stop", result_r=-1.0,
                        detected_at=_now_iso(-3600), resolved_at=_now_iso(-300))
    store = _store(tmp_path, [recent_loss])
    mgr = ProtectionManager(store)
    mgr.refresh()
    assert mgr.is_muted("XAUUSD", "M15") is True
    status = mgr.status()
    muted_keys = {(m["symbol"], m["timeframe"]) for m in status["muted"]}
    assert ("XAUUSD", "M15") in muted_keys
    # A different timeframe should NOT be muted.
    assert mgr.is_muted("XAUUSD", "H1") is False


def test_cooldown_survives_restart(tmp_path):
    """Mute state is derived from the database, so it persists across 'restarts'."""
    recent_loss = _idea("c1", state="stop", outcome="stop", result_r=-1.0,
                        detected_at=_now_iso(-3600), resolved_at=_now_iso(-300))
    store = _store(tmp_path, [recent_loss])
    mgr1 = ProtectionManager(store)
    mgr1.refresh()
    assert mgr1.is_muted("XAUUSD", "M15") is True
    # Simulate a restart: a fresh ProtectionManager instance, same store.
    mgr2 = ProtectionManager(store)
    mgr2.refresh()
    assert mgr2.is_muted("XAUUSD", "M15") is True


def test_cooldown_does_not_mute_after_expiry(tmp_path):
    """A loss resolved more than ICT_PROT_COOLDOWN_BARS ago should not mute."""
    from datetime import timedelta
    old_loss = _idea(
        "c_old",
        state="stop",
        outcome="stop",
        result_r=-1.0,
        detected_at=_now_iso(-86400),
        resolved_at=_now_iso(-86400 + 3600),  # 1 day ago
    )
    store = _store(tmp_path, [old_loss])
    mgr = ProtectionManager(store)
    mgr.refresh()
    # M15: 4 bars * 900s = 3600s; loss was 86400s ago → long expired
    assert mgr.is_muted("XAUUSD", "M15") is False


def test_no_history_symbol_is_allowed(tmp_path):
    """An empty store (no resolved ideas) must never mute any symbol."""
    store = _store(tmp_path, [])
    mgr = ProtectionManager(store)
    mgr.refresh()
    assert mgr.is_muted("ANYTHING", "M15") is False
    assert mgr.status()["muted"] == []
    assert mgr.status()["global_mute"] is False


def test_mute_is_per_timeframe(tmp_path):
    """A loss on M15 must not mute H1 alerts for the same symbol."""
    m15_loss = _idea("c1", timeframe="M15", state="stop", outcome="stop",
                     result_r=-1.0, detected_at=_now_iso(-3600), resolved_at=_now_iso(-300))
    store = _store(tmp_path, [m15_loss])
    mgr = ProtectionManager(store)
    mgr.refresh()
    assert mgr.is_muted("XAUUSD", "M15") is True
    assert mgr.is_muted("XAUUSD", "H1") is False


# ------------------------------------------------------------ stoploss guard
def test_stoploss_guard_mutes_after_n_stops(tmp_path, monkeypatch):
    """N stop outcomes within the window should mute the symbol."""
    import config
    monkeypatch.setattr(config, "ICT_PROT_STOPLOSS_MAX_STOPS", 3, raising=False)
    n = config.ICT_PROT_STOPLOSS_MAX_STOPS
    # Seed N stop-losses within the window
    ideas = [
        _idea(f"sl{i}", state="stop", outcome="stop", result_r=-1.0,
              detected_at=_now_iso(-3600 * (i + 1)),
              resolved_at=_now_iso(-300 * (i + 1)))
        for i in range(n)
    ]
    store = _store(tmp_path, ideas)
    mgr = ProtectionManager(store)
    mgr.refresh()
    assert mgr.is_muted("XAUUSD", "M15") is True


def test_stoploss_guard_not_muted_below_n(tmp_path, monkeypatch):
    """N-1 stop outcomes should NOT mute the symbol."""
    import config
    monkeypatch.setattr(config, "ICT_PROT_COOLDOWN_BARS", 0, raising=False)  # isolate stoploss_guard
    monkeypatch.setattr(config, "ICT_PROT_STOPLOSS_MAX_STOPS", 3, raising=False)
    n = config.ICT_PROT_STOPLOSS_MAX_STOPS
    ideas = [
        _idea(f"sl{i}", state="stop", outcome="stop", result_r=-1.0,
              detected_at=_now_iso(-3600 * (i + 1)),
              resolved_at=_now_iso(-300 * (i + 1)))
        for i in range(n - 1)  # one fewer than the threshold
    ]
    store = _store(tmp_path, ideas)
    mgr = ProtectionManager(store)
    mgr.refresh()
    assert mgr.is_muted("XAUUSD", "M15") is False


# ----------------------------------------------------------- max drawdown
def test_max_drawdown_mutes_all_when_consecutive_losses(tmp_path, monkeypatch):
    """N consecutive losses in the trailing window should trigger a global mute."""
    import config
    monkeypatch.setattr(config, "ICT_PROT_DRAWDOWN_MAX_CONSECUTIVE_LOSSES", 3, raising=False)
    n = config.ICT_PROT_DRAWDOWN_MAX_CONSECUTIVE_LOSSES
    # N consecutive losses (most recent first)
    ideas = [
        _idea(f"dd{i}", symbol=f"SYM{i}", canonical_symbol=f"SYM{i}",
              state="stop", outcome="stop", result_r=-1.0,
              detected_at=_now_iso(-3600 * (n - i)),
              resolved_at=_now_iso(-300 * (n - i)))
        for i in range(n)
    ]
    # Oldest first in the list; resolved_at increases with i
    ideas.sort(key=lambda i: _parse_ts(i["resolved_at"]))
    store = _store(tmp_path, ideas)
    mgr = ProtectionManager(store)
    mgr.refresh()
    assert mgr.status()["global_mute"] is True
    # Global mute means ALL symbols are muted
    assert mgr.is_muted("ANYTHING", "M15") is True


def test_global_mute_clears_when_window_slides(tmp_path, monkeypatch):
    """A win in the trailing window should clear the global mute."""
    import config
    monkeypatch.setattr(config, "ICT_PROT_DRAWDOWN_MAX_CONSECUTIVE_LOSSES", 3, raising=False)
    n = config.ICT_PROT_DRAWDOWN_MAX_CONSECUTIVE_LOSSES
    # N-1 losses then 1 win → not all N are losses → no global mute
    ideas = [
        _idea(f"dd{i}", state="stop", outcome="stop", result_r=-1.0,
              detected_at=_now_iso(-3600 * (n - i)),
              resolved_at=_now_iso(-300 * (n - i)))
        for i in range(n - 1)
    ] + [
        # A win at the most recent position
        _idea("dd_win", state="alvo", outcome="alvo", result_r=2.0,
              detected_at=_now_iso(-300),
              resolved_at=_now_iso(-60))
    ]
    ideas.sort(key=lambda i: _parse_ts(i["resolved_at"]))
    store = _store(tmp_path, ideas)
    mgr = ProtectionManager(store)
    mgr.refresh()
    assert mgr.status()["global_mute"] is False


def test_zero_config_disables_rules(tmp_path, monkeypatch):
    """A configured value of 0 must disable the rule — never mute everything."""
    import config
    store = _store(tmp_path, [])  # empty store
    monkeypatch.setattr(config, "ICT_PROT_DRAWDOWN_MAX_CONSECUTIVE_LOSSES", 0, raising=False)
    mgr = ProtectionManager(store)
    mgr.refresh()
    assert mgr.status()["global_mute"] is False          # 0 losses required: disabled, not vacuous-True
    assert mgr.is_muted("XAUUSD", "M15") is False
    # Same for stoploss guard and lowprofit on a store WITH losses
    monkeypatch.setattr(config, "ICT_PROT_COOLDOWN_BARS", 0, raising=False)
    monkeypatch.setattr(config, "ICT_PROT_STOPLOSS_MAX_STOPS", 0, raising=False)
    monkeypatch.setattr(config, "ICT_PROT_LOWPROFIT_MIN_IDEAS", 0, raising=False)
    store2 = _store(tmp_path / "s2", [_idea("z1", state="stop", outcome="stop", result_r=-1.0,
                                            detected_at=_now_iso(-3600), resolved_at=_now_iso(-300))])
    mgr2 = ProtectionManager(store2)
    mgr2.refresh()
    assert mgr2.is_muted("XAUUSD", "M15") is False


# ----------------------------------------------------------- low profit
def test_lowprofit_pairs_mutes_when_er_below_threshold(tmp_path, monkeypatch):
    """A symbol with mean result_r < threshold over min ideas should be muted."""
    import config
    monkeypatch.setattr(config, "ICT_PROT_LOWPROFIT_MIN_IDEAS", 5, raising=False)
    monkeypatch.setattr(config, "ICT_PROT_LOWPROFIT_MIN_ER", 0.0, raising=False)
    # 5 ideas all with negative result_r (mean = -0.8)
    ideas = [
        _idea(f"lp{i}", state="stop", outcome="stop", result_r=-1.6 + i * 0.1,
              detected_at=_now_iso(-3600 * (5 - i)),
              resolved_at=_now_iso(-300 * (5 - i)))
        for i in range(5)
    ]
    store = _store(tmp_path, ideas)
    mgr = ProtectionManager(store)
    mgr.refresh()
    assert mgr.is_muted("XAUUSD", "M15") is True


def test_lowprofit_pairs_not_muted_when_er_positive(tmp_path, monkeypatch):
    """A symbol with positive mean result_r should NOT be muted."""
    import config
    monkeypatch.setattr(config, "ICT_PROT_LOWPROFIT_MIN_IDEAS", 5, raising=False)
    monkeypatch.setattr(config, "ICT_PROT_LOWPROFIT_MIN_ER", 0.0, raising=False)
    # 5 ideas all with positive result_r (mean = 1.2)
    ideas = [
        _idea(f"lp{i}", state="alvo", outcome="alvo", result_r=1.0,
              detected_at=_now_iso(-3600 * (5 - i)),
              resolved_at=_now_iso(-300 * (5 - i)))
        for i in range(5)
    ]
    store = _store(tmp_path, ideas)
    mgr = ProtectionManager(store)
    mgr.refresh()
    assert mgr.is_muted("XAUUSD", "M15") is False


def test_lowprofit_pairs_needs_min_ideas(tmp_path, monkeypatch):
    """A symbol with fewer than ICT_PROT_LOWPROFIT_MIN_IDEAS resolved ideas is not muted."""
    import config
    monkeypatch.setattr(config, "ICT_PROT_COOLDOWN_BARS", 0, raising=False)  # isolate lowprofit rule
    monkeypatch.setattr(config, "ICT_PROT_STOPLOSS_MAX_STOPS", 99, raising=False)  # isolate lowprofit rule
    monkeypatch.setattr(config, "ICT_PROT_LOWPROFIT_MIN_IDEAS", 10, raising=False)
    monkeypatch.setattr(config, "ICT_PROT_LOWPROFIT_MIN_ER", 0.0, raising=False)
    # Only 3 ideas (below min)
    ideas = [
        _idea(f"lp{i}", state="stop", outcome="stop", result_r=-1.0,
              detected_at=_now_iso(-3600 * (3 - i)),
              resolved_at=_now_iso(-300 * (3 - i)))
        for i in range(3)
    ]
    store = _store(tmp_path, ideas)
    mgr = ProtectionManager(store)
    mgr.refresh()
    assert mgr.is_muted("XAUUSD", "M15") is False


# ---------------------------------------------------------------- worker gate
class _FakeNotifier:
    def __init__(self):
        self.sent = []

    def notify(self, kind, title, lines, *, tag=None, url=None):
        self.sent.append((kind, title))
        return {"sent": True, "reason": None}

    def status(self):
        return {"sent": len(self.sent)}


class _FakeStorage:
    def load_watchlist(self):
        return []


def _worker_with_loss(tmp_path):
    """A worker whose store holds one recent XAUUSD|M15 loss (muted) and nothing else."""
    from services.ict.alert_worker import IctAlertWorker
    store = SQLiteStore(tmp_path / "ops.sqlite")
    worker = IctAlertWorker(bridge=object(), store=store, storage=_FakeStorage(),
                            notifier=_FakeNotifier(), contracts=object())
    store.upsert_ideas([_idea("seed", tracking=False, state="stop", outcome="stop", result_r=-1.0,
                              detected_at=_now_iso(-3600), resolved_at=_now_iso(-300))])
    worker.prot_mgr.refresh()
    return worker, store


def test_worker_gate_suppresses_muted_alerts(tmp_path):
    """The worker's single emission point must drop alerts for muted (symbol, tf)."""
    worker, store = _worker_with_loss(tmp_path)
    assert worker.prot_mgr.is_muted("XAUUSD", "M15")
    zone = {"zone_id": "z1", "kind": "OB", "bias": "bullish", "score": 0}
    worker._alert("MSS_CONFIRMED", "GOLD", "XAUUSD", "M15", zone=zone, message="m1", explanation=[])
    assert store.list_alerts() == []                       # muted -> nothing recorded
    worker._alert("MSS_CONFIRMED", "US30.cash", "US30", "M15", zone=zone, message="m2", explanation=[])
    assert [a["canonical_symbol"] for a in store.list_alerts()] == ["US30"]  # unmuted -> recorded


def test_worker_gate_exempts_broadcast_alerts(tmp_path):
    """Killzone/summary records (symbol == "*") are never suppressed."""
    worker, store = _worker_with_loss(tmp_path)
    worker._alert("KILLZONE_OPEN", "*", "*", "*", zone={"zone_id": "kz", "kind": "killzone", "bias": None, "score": 0},
                  message="kz", explanation=[])
    assert [a["type"] for a in store.list_alerts()] == ["KILLZONE_OPEN"]


def test_worker_wires_protections_into_tracker(tmp_path):
    """The tracker must share the worker's ProtectionManager instance."""
    worker, _ = _worker_with_loss(tmp_path)
    assert worker.tracker.protections is worker.prot_mgr


def test_tracker_suppresses_push_and_record_for_muted_symbol(tmp_path):
    """A muted (symbol, tf) suppresses both the desktop push and the feed record."""
    from services.ict.idea_tracker import IdeaTracker
    store = SQLiteStore(tmp_path / "ops.sqlite")
    notifier = _FakeNotifier()
    recorded: list[tuple] = []
    store.upsert_ideas([_idea("seed", tracking=False, state="stop", outcome="stop", result_r=-1.0,
                              detected_at=_now_iso(-3600), resolved_at=_now_iso(-300))])
    prot = ProtectionManager(store)
    prot.refresh()
    tracker = IdeaTracker(store, notifier, lambda *a, **k: recorded.append(a), protections=prot,
                          min_score=0, notify_score=0)
    idea = {"idea_id": "i1", "symbol": "GOLD", "canonical_symbol": "XAUUSD", "timeframe": "M15",
            "direction": "long", "tier": "A", "score": 80, "eligible": True, "fresh": True}
    event = {"state": "armada", "at": "2026-11-08T12:00:00", "text": "x"}
    # bypass texts() (needs levels/digits); the gate sits before it
    tracker.texts = lambda idea, state, event: ("t", ["l"])
    tracker._publish(idea, event)
    assert notifier.sent == [] and recorded == []          # muted: nothing pushed, nothing recorded
    # Same idea on an unmuted symbol goes through
    tracker.texts = lambda idea, state, event: ("t2", ["l2"])
    tracker._publish({**idea, "symbol": "US30.cash", "canonical_symbol": "US30", "idea_id": "i2"}, event)
    assert len(notifier.sent) == 1 and len(recorded) == 1  # unmuted: pushed + recorded


# -------------------------------------------------- worker publish + fail-open
def test_worker_publishes_protection_state(tmp_path):
    """publish_status carries the current protection status (the API reads the kv
    instead of rescanning ideas per request — review #10)."""
    from services.ict.alert_worker import IctAlertWorker
    store = SQLiteStore(tmp_path / "ops.sqlite")
    worker = IctAlertWorker(bridge=object(), store=store, storage=_FakeStorage(),
                            notifier=_FakeNotifier(), contracts=object())
    store.upsert_ideas([_idea("seed", tracking=False, state="stop", outcome="stop", result_r=-1.0,
                              detected_at=_now_iso(-3600), resolved_at=_now_iso(-300))])
    worker.prot_mgr.refresh()
    worker.publish_status("RUNNING")
    published = store.get_value("ict_worker_status")["protections"]
    assert published["global_mute"] is False
    assert any(m["symbol"] == "XAUUSD" and m["timeframe"] == "M15" for m in published["muted"])


def test_protection_refresh_failure_clears_mutes(tmp_path, monkeypatch):
    """Fail-open: a failed refresh must NOT keep stale suppression (finding #15)."""
    import config
    from services.ict.alert_worker import IctAlertWorker

    class _CycleBridge:
        def read_snapshot(self, max_age=None):
            return {"state": "MONITORING", "connected": True, "stale": False, "published_at": 0}

    monkeypatch.setattr(config, "ICT_DAILY_SUMMARY", False)
    monkeypatch.setattr(config, "ICT_WEEKLY_REPORT", False)
    store = SQLiteStore(tmp_path / "ops.sqlite")
    worker = IctAlertWorker(bridge=_CycleBridge(), store=store, storage=_FakeStorage(),
                            notifier=_FakeNotifier(), contracts=object())
    store.upsert_ideas([_idea("seed", tracking=False, state="stop", outcome="stop", result_r=-1.0,
                              detected_at=_now_iso(-3600), resolved_at=_now_iso(-300))])
    worker.prot_mgr.refresh()
    assert worker.prot_mgr.is_muted("XAUUSD", "M15")

    def flaky():
        raise RuntimeError("db glitch")

    worker.prot_mgr.refresh = flaky
    worker.run_cycle(force=True)     # its top-of-cycle refresh raises → fail-open reset
    assert worker.prot_mgr.is_muted("XAUUSD", "M15") is False   # cleared, not stale
    assert any("protections" in e for e in worker.errors)


def test_worker_gate_uses_canonical_for_broker_named_alerts(tmp_path):
    """DST-style alerts now pass canonical_symbol(broker) as canonical (review #8);
    the gate must suppress them via the muted canonical, not the broker name."""
    from services.instrument_identity import canonical_symbol
    from services.ict.alert_worker import IctAlertWorker
    store = SQLiteStore(tmp_path / "ops.sqlite")
    worker = IctAlertWorker(bridge=object(), store=store, storage=_FakeStorage(),
                            notifier=_FakeNotifier(), contracts=object())
    store.upsert_ideas([_idea("seed", tracking=False, state="stop", outcome="stop", result_r=-1.0,
                              detected_at=_now_iso(-3600), resolved_at=_now_iso(-300))])
    worker.prot_mgr.refresh()
    zone = {"zone_id": "d1", "kind": "dema_supertrend", "bias": None, "score": 0}
    # what the fixed DST call sites pass: canonical_symbol(broker)
    worker._alert("DST_SIGNAL", "GOLD", canonical_symbol("GOLD"), "M15", zone=zone, message="x", explanation=[])
    assert store.list_alerts() == []      # muted via canonical XAUUSD, not GOLD
    # an unmuted canonical still records
    worker._alert("DST_SIGNAL", "US30.cash", canonical_symbol("US30.cash"), "M15", zone=zone, message="y", explanation=[])
    assert [a["canonical_symbol"] for a in store.list_alerts()] == ["US30"]
