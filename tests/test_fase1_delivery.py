"""Fase 1: falha de escrita não consome o setup; catch_up não gera push."""
from datetime import datetime, timedelta

from services.ict import calibration, idea_tracker
from services.ict.idea_tracker import IdeaTracker
from services.storage.sqlite_store import SQLiteStore
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location("_ict_ideas_tests", Path(__file__).with_name("test_ict_ideas.py"))
_ideas_tests = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_ideas_tests)
APPROACH, drift, m5_rows, to_h1, START = (_ideas_tests.APPROACH, _ideas_tests.drift, _ideas_tests.m5_rows,
                                           _ideas_tests.to_h1, _ideas_tests.START)


class FakeNotifier:
    def __init__(self):
        self.sent = []

    def notify(self, kind, title, lines, **kw):
        self.sent.append(kind)
        return {"sent": True, "reason": None}

    def status(self):
        return {}


def _setup(sid="S1"):
    detected = START - timedelta(hours=1)
    return {"setup_id": sid, "symbol": "GOLD", "timeframe": "H1", "direction": "long", "bias": "bullish",
            "zone_id": f"Z-{sid}", "zone_kind": "OB", "zone_top": 100.0, "zone_bottom": 99.5, "zone_ce": 99.75,
            "levels": {"entry_ref": 100.0, "stop": 99.0, "target": 104.0, "target_name": "PDH", "atr": 1.0},
            "score": 82, "tier": calibration.tier_of(82), "features": {"rr": 4.0}, "confluences": [],
            "created_bar_time": detected.isoformat(), "detected_bar_time": detected.isoformat()}


def test_failed_write_does_not_consume_setup(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    tracker = IdeaTracker(store, FakeNotifier(), lambda *a: None, min_score=55)
    original = store.upsert_ideas

    def flaky(*args, **kw):
        raise RuntimeError("disk gone")

    store.upsert_ideas = flaky
    try:
        tracker.on_setups("GOLD", "XAUUSD", "H1", [_setup()])
    except RuntimeError:
        pass
    assert "S1" not in tracker.known_setups
    assert "S1" not in tracker.active  # falhou antes de persistir: volta ao retry
    store.upsert_ideas = original
    assert tracker.on_setups("GOLD", "XAUUSD", "H1", [_setup()]) == {"created": 1, "attached": 0}
    assert "S1" in tracker.known_setups


def test_catch_up_transition_is_recorded_but_never_pushed(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    notifier = FakeNotifier()
    alerts = []
    tracker = IdeaTracker(store, notifier, lambda kind, idea, msg, expl, extra: alerts.append((kind, extra)),
                          min_score=55)
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_setup()])
    # IdeaTracker sem commit_event: caminho legacy apenas grava `mode`.
    idea = next(iter(tracker.active.values()))
    event = {"state": "na_zona", "at": (START - timedelta(days=2)).isoformat(), "text": "old"}
    tracker._publish(idea, event, now=START)
    zone_alerts = [(k, ex) for k, ex in alerts if k == "IDEA_IN_ZONE"]
    assert len(zone_alerts) == 1  # registrado como histórico...
    assert zone_alerts[0][1]["mode"] == "catch_up"
    assert "in_zone" not in notifier.sent  # ...mas nunca como push acionável
