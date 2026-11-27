import importlib.util
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from services.ict import calibration, idea_tracker
from services.ict.idea_tracker import IdeaTracker
from services.ict.notifier import IctNotifier, toast_xml
from services.storage.sqlite_store import SQLiteStore

_spec = importlib.util.spec_from_file_location("_ict_ideas_tests", Path(__file__).with_name("test_ict_ideas.py"))
_ideas_tests = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_ideas_tests)
APPROACH, drift, m5_rows, to_h1, START = (_ideas_tests.APPROACH, _ideas_tests.drift, _ideas_tests.m5_rows,
                                           _ideas_tests.to_h1, _ideas_tests.START)


class FakeNotifier:
    def __init__(self, sent=True):
        self.sent = []
        self.ok = sent

    def notify(self, kind, title, lines, *, tag=None, url=None):
        self.sent.append((kind, title, url))
        return {"sent": self.ok, "reason": None if self.ok else "budget"}

    def status(self):
        return {"sent": len(self.sent)}


def _setup(sid="S1", score=82, tf="H1", top=100.0, bottom=99.5, mss_bars_ago=0, direction="long"):
    detected = START - timedelta(hours=1)                    # bar 09:00 closes at 10:00
    return {"setup_id": sid, "symbol": "GOLD", "timeframe": tf, "direction": direction, "bias": "bullish" if direction == "long" else "bearish",
            "zone_id": f"Z-{sid}", "zone_kind": "OB", "zone_top": top, "zone_bottom": bottom, "zone_ce": (top + bottom) / 2,
            "levels": {"entry_ref": top, "stop": 99.0, "target": 104.0, "target_name": "PDH", "atr": 1.0},
            "score": score, "tier": calibration.tier_of(score), "features": {"rr": 4.0}, "confluences": ["Viés HTF bullish", "Sweep de ASIA_L"],
            "created_bar_time": (detected - timedelta(hours=mss_bars_ago)).isoformat(), "detected_bar_time": detected.isoformat()}


def _tracker(tmp_path, rows=None, notifier=None):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    if rows is not None:
        m5 = m5_rows(rows)
        store.upsert_bars("GOLD", "M5", m5, keep=0)
        store.upsert_bars("GOLD", "H1", to_h1(m5), keep=0)
    alerts = []
    tracker = IdeaTracker(store, notifier or FakeNotifier(), lambda kind, idea, msg, expl, extra: alerts.append((kind, extra)),
                          min_score=55, notify_score=70, notify_exp_r=0.15, min_rr_confirmed=1.0)
    return tracker, store, alerts


def test_eligible_idea_notifies_each_step_up_to_the_outcome(tmp_path):
    notifier = FakeNotifier()
    tracker, store, alerts = _tracker(tmp_path, APPROACH + drift(101.2, 104.5, 24), notifier)

    assert tracker.on_setups("GOLD", "XAUUSD", "H1", [_setup()]) == {"created": 1, "attached": 0}
    tracker.evaluate_symbol("GOLD", START + timedelta(hours=3))

    assert [k for k, _, _ in notifier.sent] == ["armed", "in_zone", "confirmed", "target"]
    assert notifier.sent[2][2].endswith("/#ict/S1")
    assert [k for k, _ in alerts] == ["IDEA_ARMED", "IDEA_IN_ZONE", "IDEA_CONFIRMED", "IDEA_TARGET"]
    stored = store.get_idea("S1")
    assert stored["state"] == "alvo" and stored["tracking"] is False and stored["canonical_symbol"] == "XAUUSD"
    assert stored["notified"] == ["armada", "na_zona", "confirmada", "alvo"]
    assert tracker.active == {}


def test_uncalibrated_tier_does_not_suppress_watch_idea_notifications(tmp_path):
    notifier = FakeNotifier()
    tracker, store, alerts = _tracker(tmp_path, APPROACH + drift(101.2, 104.5, 24), notifier)
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_setup(score=60), _setup("S0", score=40, top=90.0, bottom=89.5)])
    tracker.evaluate_symbol("GOLD", START + timedelta(hours=3))

    # P1-01: score 60 < 70 without a gate-ready model -> lifecycle tracked but not notified.
    assert notifier.sent == []
    assert [k for k, _ in alerts] == ["IDEA_ARMED", "IDEA_IN_ZONE", "IDEA_CONFIRMED", "IDEA_TARGET"]
    assert store.get_idea("S0") is None                      # below the idea threshold


def test_setup_found_after_a_restart_is_not_announced_but_its_zone_is(tmp_path):
    notifier = FakeNotifier()
    tracker, _, _ = _tracker(tmp_path, APPROACH[:9], notifier)
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_setup(mss_bars_ago=10)])
    tracker.evaluate_symbol("GOLD", START + timedelta(minutes=45))
    assert [k for k, _, _ in notifier.sent] == ["in_zone"]


def test_overlapping_setup_is_a_confluence_not_a_second_idea(tmp_path):
    tracker, store, alerts = _tracker(tmp_path)
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_setup()])
    near = _setup("S2", score=75, tf="M15", top=99.6, bottom=99.3)
    assert tracker.on_setups("GOLD", "XAUUSD", "M15", [near]) == {"created": 0, "attached": 1}
    assert tracker.on_setups("GOLD", "XAUUSD", "M15", [near]) == {"created": 0, "attached": 0}
    assert [c["setup_id"] for c in store.get_idea("S1")["confluent"]] == ["S2"]
    assert len(store.list_ideas()) == 1 and [k for k, _ in alerts] == ["IDEA_ARMED"]

    reloaded = IdeaTracker(store, FakeNotifier(), lambda *a: None)
    assert {"S1", "S2"} <= reloaded.known_setups and set(reloaded.active) == {"S1"}


def test_cancellation_is_announced_only_after_the_zone_was(tmp_path):
    notifier = FakeNotifier()
    rows = APPROACH[:8] + [(99.7, 98.8, 98.9), (99.2, 98.6, 98.7)]
    tracker, store, _ = _tracker(tmp_path, rows, notifier)
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_setup(mss_bars_ago=10), _setup("W", score=60, top=100.0, bottom=99.6, direction="long")])
    tracker.evaluate_symbol("GOLD", START + timedelta(hours=1))
    assert [k for k, _, _ in notifier.sent] == ["in_zone", "cancelled"]
    assert store.get_idea("S1")["state"] == "invalidada"


def test_ranking_model_gates_notifications_by_expected_r(tmp_path, monkeypatch):
    notifier = FakeNotifier()
    tracker, store, _ = _tracker(tmp_path, APPROACH[:9], notifier)
    monkeypatch.setattr(calibration, "predict", lambda model, idea: {"source": "model", "gate_ready": True, "p": 0.18, "rr": 4.0, "exp_r": -0.1})
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_setup()])
    tracker.evaluate_symbol("GOLD", START + timedelta(minutes=45))
    assert notifier.sent == []
    assert store.get_idea("S1")["probability"]["exp_r"] == -0.1


def test_calibrated_model_that_cannot_rank_does_not_gate_by_tier(tmp_path, monkeypatch):
    notifier = FakeNotifier()
    tracker, _, _ = _tracker(tmp_path, APPROACH[:9], notifier)
    monkeypatch.setattr(calibration, "predict", lambda model, idea: {"source": "model", "gate_ready": False, "p": 0.18, "rr": 4.0, "exp_r": -0.1})
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_setup(score=60)])
    tracker.evaluate_symbol("GOLD", START + timedelta(minutes=45))
    # P1-01: below ICT_NOTIFY_MIN_SCORE (70), no notification without a model.
    assert notifier.sent == []


def test_reloaded_ideas_refresh_legacy_tier_eligibility(tmp_path):
    tracker, store, _ = _tracker(tmp_path)
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_setup(score=60)])
    idea = store.get_idea("S1")
    idea["eligible"] = True
    store.upsert_ideas([idea])
    tracker.reload()
    # P1-01: score 60 < 70 -> ineligible after reload refresh.
    assert tracker.active["S1"]["eligible"] is False
    assert store.get_idea("S1")["eligible"] is False


def test_texts_are_portuguese_and_carry_the_levels(tmp_path):
    tracker, _, _ = _tracker(tmp_path)
    tracker.server_offset = 3.0
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_setup()])
    idea = tracker.active["S1"]
    title, lines = tracker.texts(idea, "armada", idea["events"][0])
    assert title == "ICT · GOLD H1 · COMPRA armada (A+ 82)"
    assert lines[0] == "Zona OB 99.5-100.0 · stop 99.0 · alvo PDH 104.0 (4.0R)"
    assert "válida por 3 dias de pregão" in lines[1]


def test_notifier_budget_never_drops_confirmations_and_outcomes(monkeypatch):
    monkeypatch.setenv("ICT_NOTIFY_DRY_RUN", "true")
    notifier = IctNotifier(desktop=True, sound=True, per_day=2, ntfy=False)
    assert notifier.notify("armed", "t", ["a"])["sent"] is True
    assert notifier.notify("in_zone", "t", ["a"])["sent"] is True
    assert notifier.notify("armed", "t", ["a"]) == {"sent": False, "reason": "budget"}
    assert notifier.notify("confirmed", "t", ["a"])["sent"] is True
    assert notifier.notify("stop", "t", ["a"])["sent"] is True
    assert notifier.status()["dropped"] == 1


def test_toast_xml_escapes_market_text():
    xml = toast_xml('ICT · <GOLD> & "x"', ["linha 1 > 0", ""], url="http://127.0.0.1:5173/#ict/a&b", sticky=True)
    assert "&lt;GOLD&gt; &amp;" in xml and 'launch="http://127.0.0.1:5173/#ict/a&amp;b"' in xml
    assert 'scenario="reminder"' in xml and '<audio silent="true"/>' in xml
    assert xml.count("<text") == 2


def test_is_fresh_uses_the_timeframe_length():
    setup = {"created_bar_time": "2026-10-20T08:00:00", "detected_bar_time": "2026-10-20T09:00:00"}
    assert idea_tracker.is_fresh(setup, "H1") is True
    assert idea_tracker.is_fresh(setup, "M15") is False
