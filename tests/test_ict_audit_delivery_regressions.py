"""Failure-injection coverage for the 2026-11-27 audit verification.

Real SQLite and lifecycle; only external delivery and disk faults are doubled.
"""
from copy import deepcopy
from datetime import timedelta
import importlib.util
from pathlib import Path
import sqlite3

import pytest

from services.ict.idea_tracker import IdeaTracker
from services.storage.sqlite_store import SQLiteStore

_spec = importlib.util.spec_from_file_location("_delivery_fixtures", Path(__file__).with_name("test_ict_idea_tracker.py"))
_fixtures = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fixtures)


def _tracker(tmp_path, *, muted=False):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    notifier = _fixtures.FakeNotifier()
    protections = type("Protections", (), {"is_muted": lambda self, *args: muted})()
    tracker = IdeaTracker(store, notifier, lambda *args: None, notify_score=70,
                          protections=protections,
                          commit_event=lambda idea, payload: store.commit_idea_event(idea, payload["alert"], payload["outbox"]))
    return tracker, store, notifier


def _bars(store):
    rows = _fixtures.m5_rows(_fixtures.APPROACH + _fixtures.drift(101.2, 104.5, 24))
    store.upsert_bars("GOLD", "M5", rows, keep=0)
    store.upsert_bars("GOLD", "H1", _fixtures.to_h1(rows), keep=0)


def test_failed_initial_commit_does_not_consume_or_persist_setup(tmp_path, monkeypatch):
    tracker, store, notifier = _tracker(tmp_path)
    monkeypatch.setattr(store, "commit_idea_event", lambda *args: False)
    assert tracker.on_setups("GOLD", "XAUUSD", "H1", [_fixtures._setup()]) == {"created": 0, "attached": 0}
    assert store.get_idea("S1") is None
    assert "S1" not in tracker.known_setups
    assert "S1" not in tracker.active
    assert notifier.sent == []


def test_failed_attachment_remains_retryable(tmp_path, monkeypatch):
    tracker, store, _ = _tracker(tmp_path)
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_fixtures._setup()])
    near = _fixtures._setup("S2", tf="M15", top=99.6, bottom=99.3)
    original = store.upsert_ideas
    with monkeypatch.context() as m:
        m.setattr(store, "upsert_ideas", lambda *args: (_ for _ in ()).throw(RuntimeError("disk")))
        with pytest.raises(RuntimeError, match="disk"):
            tracker.on_setups("GOLD", "XAUUSD", "M15", [near])
    assert store.upsert_ideas == original
    assert tracker.on_setups("GOLD", "XAUUSD", "M15", [near]) == {"created": 0, "attached": 1}
    assert [c["setup_id"] for c in store.get_idea("S1")["confluent"]] == ["S2"]


def test_batch_failure_restores_entire_in_memory_lifecycle(tmp_path, monkeypatch):
    tracker, store, _ = _tracker(tmp_path)
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_fixtures._setup()])
    before = deepcopy(tracker.active["S1"])
    _bars(store)
    with monkeypatch.context() as m:
        m.setattr(store, "commit_idea_batch", lambda *args: False)
        assert tracker.evaluate_symbol("GOLD", _fixtures.START + timedelta(hours=3)) == 0
    assert tracker.active["S1"] == before
    assert tracker.evaluate_symbol("GOLD", _fixtures.START + timedelta(hours=3)) == 3
    assert store.get_idea("S1")["state"] == "alvo"
    assert len(store.list_alerts()) == len(store.list_outbox()) == 4


def test_muted_lifecycle_still_reaches_durable_outcome(tmp_path):
    tracker, store, notifier = _tracker(tmp_path, muted=True)
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_fixtures._setup()])
    _bars(store)
    assert tracker.evaluate_symbol("GOLD", _fixtures.START + timedelta(hours=3)) == 3
    assert store.get_idea("S1")["state"] == "alvo"
    assert store.get_idea("S1")["tracking"] is False
    assert store.list_alerts() == []
    assert notifier.sent == []


@pytest.mark.parametrize("method", ["upsert", "event", "batch"])
def test_stale_writes_preserve_final_payload_and_indexed_state(tmp_path, method):
    tracker, store, _ = _tracker(tmp_path)
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_fixtures._setup()])
    old = deepcopy(store.get_idea("S1"))
    _bars(store)
    tracker.evaluate_symbol("GOLD", _fixtures.START + timedelta(hours=3))
    final = store.get_idea("S1")
    if method == "upsert":
        store.upsert_ideas([old])
    elif method == "event":
        store.commit_idea_event(old)
    else:
        store.commit_idea_batch(old, [])
    saved = store.get_idea("S1")
    for key in ("state", "events", "tracking", "trade", "confirmation", "outcome", "result_r", "resolved_at"):
        assert saved[key] == final[key], key
    assert store.list_ideas(states=["alvo"], tracking=False)[0]["state"] == "alvo"


def _pair(key="t1", outbox_id="S1:t1"):
    return ({"alert_key": key, "type": "IDEA_CONFIRMED", "symbol": "GOLD"},
            {"id": outbox_id, "idea_id": "S1", "transition_key": key, "state": "confirmada", "status": "pending"})


def test_outbox_primary_key_conflict_cannot_leave_orphan_alert(tmp_path):
    tracker, store, _ = _tracker(tmp_path)
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_fixtures._setup()])
    idea = store.get_idea("S1")
    assert store.commit_idea_batch(idea, [_pair()]) is True
    assert store.commit_idea_batch(idea, [_pair("t2")]) is False
    assert len(store.list_alerts()) == len(store.list_outbox()) == 2


def test_failure_on_second_outbox_rolls_back_whole_batch(tmp_path):
    tracker, store, _ = _tracker(tmp_path)
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_fixtures._setup()])
    with sqlite3.connect(store.path) as conn:
        conn.execute("CREATE TRIGGER fail_second BEFORE INSERT ON ict_outbox WHEN NEW.transition_key='t2' BEGIN SELECT RAISE(ABORT, 'injected'); END")
    idea = deepcopy(store.get_idea("S1"))
    idea["state"] = "confirmada"
    with pytest.raises(sqlite3.IntegrityError, match="injected"):
        store.commit_idea_batch(idea, [_pair(), _pair("t2", "S1:t2")])
    assert store.get_idea("S1")["state"] == "armada"
    assert len(store.list_alerts()) == len(store.list_outbox()) == 1


def test_outbox_delivered_is_monotonic(tmp_path):
    tracker, store, _ = _tracker(tmp_path)
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_fixtures._setup()])
    key = store.list_outbox()[0]["transition_key"]
    store.update_outbox("S1", key, "recorded", False)
    row = store.list_outbox()[0]
    assert row["status"] == "delivered"
    assert row["pushed"] is True


def test_transient_delivery_failure_is_retried_after_reload(tmp_path):
    tracker, store, notifier = _tracker(tmp_path)
    notifier.ok = False
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_fixtures._setup()])
    assert store.list_outbox()[0]["status"] == "pending"
    reloaded = IdeaTracker(store, _fixtures.FakeNotifier(), lambda *a: None,
                           commit_event=lambda idea, payload: store.commit_idea_event(idea, payload["alert"], payload["outbox"]))
    reloaded.retry_pending(now=_fixtures.START)
    reloaded.retry_pending(now=_fixtures.START)
    assert store.list_outbox()[0]["status"] == "delivered"
    assert store.get_idea("S1")["notified"] == ["armada"]
    assert len(store.list_alerts()) == 1


def test_outbox_claim_excludes_second_store_until_lease_expires(tmp_path):
    tracker, store, notifier = _tracker(tmp_path)
    notifier.ok = False
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_fixtures._setup()])
    key = store.list_outbox()[0]["transition_key"]
    other = SQLiteStore(store.path)
    assert store.claim_outbox("S1", key, now=100.0, lease_seconds=30) is not None
    assert other.claim_outbox("S1", key, now=101.0, lease_seconds=30) is None
    assert other.claim_outbox("S1", key, now=131.0, lease_seconds=30) is not None


def test_generic_alert_key_can_recur_after_cooldown(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    alert = {"alert_key": "GOLD|H1|zone|PRICE_IN_ZONE", "type": "PRICE_IN_ZONE", "created_at": "2020-01-01T00:00:00"}
    assert store.append_alert(alert, cooldown_seconds=10) is True
    assert store.append_alert({**alert, "created_at": "2020-01-02T00:00:00"}, cooldown_seconds=10) is True
    assert len(store.list_alerts()) == 2


def test_existing_v9_database_gets_lifecycle_alert_dedup_migration(tmp_path, monkeypatch):
    import services.storage.sqlite_store as storage_module
    with monkeypatch.context() as legacy:
        legacy.setattr(storage_module, "_MIGRATIONS", {v: sql for v, sql in storage_module._MIGRATIONS.items() if v <= 9})
        store = SQLiteStore(tmp_path / "ops.sqlite")
    reopened = SQLiteStore(store.path)
    alert = {"alert_key": "same-transition", "type": "IDEA_TARGET"}
    assert reopened.append_alert(alert) is True
    assert reopened.append_alert(alert) is False
    assert len(reopened.list_alerts()) == 1


def test_postcommit_claim_failure_does_not_undo_durable_lifecycle(tmp_path, monkeypatch):
    tracker, store, _ = _tracker(tmp_path)
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_fixtures._setup()])
    _bars(store)
    monkeypatch.setattr(store, "claim_outbox", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("disk")))
    assert tracker.evaluate_symbol("GOLD", _fixtures.START + timedelta(hours=3)) == 3
    assert store.get_idea("S1")["state"] == "alvo"
    assert "S1" not in tracker.active
    assert len(store.pending_outbox()) == 3


def test_failed_progress_write_restores_memory_for_next_evaluation(tmp_path, monkeypatch):
    tracker, store, _ = _tracker(tmp_path)
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_fixtures._setup()])
    before = deepcopy(tracker.active["S1"])
    # A window-only change has no transition/outbox but is still durable state.
    monkeypatch.setattr("services.ict.idea_tracker.ideas.evaluate", lambda *a, **kw: {**deepcopy(before), "window": {"remaining_minutes": 123}})
    monkeypatch.setattr(store, "upsert_ideas", lambda *a: (_ for _ in ()).throw(RuntimeError("disk")))
    with pytest.raises(RuntimeError, match="disk"):
        tracker.evaluate_symbol("GOLD", _fixtures.START)
    assert tracker.active["S1"] == before


def _replay(sid="replay1", state="alvo"):
    return {"idea_id": sid, "source": "replay", "symbol": "GOLD", "canonical_symbol": "GOLD",
            "timeframe": "H1", "direction": "long", "detected_at": "2026-01-01T00:00:00",
            "state": state, "outcome": "alvo" if state == "alvo" else None,
            "result_r": 2 if state == "alvo" else None, "tracking": state == "confirmada"}


def test_replace_replay_accepts_recomputed_final_and_preserves_live(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.upsert_ideas([_replay(), _replay("stale"), {**_replay("live1"), "source": "live"}])
    assert store.replace_replay_ideas("GOLD", [_replay(state="confirmada")]) == 1
    assert store.get_idea("replay1")["state"] == "confirmada"
    assert store.get_idea("replay1")["result_r"] is None
    assert store.get_idea("stale") is None
    assert store.get_idea("live1")["source"] == "live"


@pytest.mark.parametrize("rows", [[], [{}], [_replay(), _replay()], [{**_replay(), "source": "live"}],
                                  [{**_replay(), "symbol": "OTHER"}], [{**_replay(), "detected_at": "bad"}]])
def test_replace_replay_invalid_rows_preserve_old_dataset(tmp_path, rows):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.upsert_ideas([_replay("old")])
    with pytest.raises(ValueError):
        store.replace_replay_ideas("GOLD", rows)
    assert [i["idea_id"] for i in store.list_ideas(source="replay")] == ["old"]


def test_replace_replay_disk_failure_rolls_back_delete_and_insert(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.upsert_ideas([_replay("old")])
    with sqlite3.connect(store.path) as conn:
        conn.execute("CREATE TRIGGER fail_replay BEFORE INSERT ON ict_ideas WHEN NEW.idea_id='new2' BEGIN SELECT RAISE(ABORT, 'disk'); END")
    with pytest.raises(sqlite3.IntegrityError, match="disk"):
        store.replace_replay_ideas("GOLD", [_replay("new1"), _replay("new2")])
    assert [i["idea_id"] for i in store.list_ideas(source="replay")] == ["old"]


def test_replace_replay_rejects_live_id_collision(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.upsert_ideas([{**_replay("live1"), "source": "live"}, _replay("old")])
    with pytest.raises(ValueError):
        store.replace_replay_ideas("GOLD", [_replay("live1")])
    assert store.get_idea("live1")["source"] == "live"
    assert store.get_idea("old") is not None


def test_board_priority_is_applied_before_sql_limit(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    rows = [{**_replay(f"new{i}", "armada"), "source": "live", "detected_at": "2026-11-01T00:00:00"} for i in range(202)]
    rows.append({**_replay("old-confirmed", "confirmada"), "source": "live", "detected_at": "2026-01-01T00:00:00"})
    store.upsert_ideas(rows)
    assert store.list_ideas(limit=1, board_order="active")[0]["idea_id"] == "old-confirmed"


def test_board_priority_uses_eligibility_score_and_zero_expected_r(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    base = {**_replay(state="confirmada"), "source": "live", "score": 80, "eligible": True}
    store.upsert_ideas([{**base, "idea_id": "missing"},
                        {**base, "idea_id": "zero", "probability": {"exp_r": 0}},
                        {**base, "idea_id": "negative", "probability": {"exp_r": -1}},
                        {**base, "idea_id": "ineligible", "eligible": False, "score": 100}])
    assert [i["idea_id"] for i in store.list_ideas(limit=4, board_order="active")] == ["zero", "negative", "missing", "ineligible"]


def test_board_resolved_order_uses_resolution_not_detection(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.upsert_ideas([{**_replay("new-detection"), "source": "live", "detected_at": "2026-11-01T00:00:00", "resolved_at": "2026-11-01T01:00:00"},
                        {**_replay("new-resolution"), "source": "live", "resolved_at": "2026-11-02T00:00:00"}])
    assert store.list_ideas(limit=1, board_order="resolved")[0]["idea_id"] == "new-resolution"


def test_delivery_receipts_are_persisted_per_channel(tmp_path, monkeypatch):
    tracker, store, notifier = _tracker(tmp_path)
    receipt = {"sent": True, "receipt": "channel_accepted", "channels": {"toast": False, "ntfy": True, "sound": True},
               "channel_receipts": {"toast": "failed", "ntfy": "accepted", "sound": "queued"}}
    monkeypatch.setattr(notifier, "notify", lambda *a, **kw: receipt)
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_fixtures._setup()])
    outbox = store.list_outbox()[0]
    assert outbox["status"] == "delivered"
    assert outbox["delivery"] == receipt


def test_dry_run_is_not_a_durable_delivery_receipt(tmp_path, monkeypatch):
    tracker, store, notifier = _tracker(tmp_path)
    monkeypatch.setattr(notifier, "notify", lambda *a, **kw: {"sent": True, "receipt": "dry_run", "reason": "dry_run"})
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_fixtures._setup()])
    outbox = store.list_outbox()[0]
    assert outbox["status"] == "recorded"
    assert outbox["pushed"] is False
    assert store.get_idea("S1")["notified"] == []


def test_retry_after_reload_includes_resolved_ideas(tmp_path):
    tracker, store, notifier = _tracker(tmp_path)
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_fixtures._setup()])
    notifier.ok = False
    _bars(store)
    now = _fixtures.START + timedelta(hours=3)
    tracker.evaluate_symbol("GOLD", now)
    assert tracker.active == {}
    recovered = IdeaTracker(store, _fixtures.FakeNotifier(), lambda *a: None,
                            commit_event=lambda idea, payload: store.commit_idea_event(idea, payload["alert"], payload["outbox"]))
    recovered.retry_pending(now=now)
    assert store.pending_outbox() == []
    assert set(store.get_idea("S1")["notified"]) == {"armada", "na_zona", "confirmada", "alvo"}


def test_uncertain_channel_result_is_visible_but_not_blindly_retried(tmp_path, monkeypatch):
    tracker, store, notifier = _tracker(tmp_path)
    calls = []
    def uncertain(*args, **kwargs):
        calls.append(args)
        return {"sent": False, "receipt": "unconfirmed", "reason": "receipt_pending"}
    monkeypatch.setattr(notifier, "notify", uncertain)
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_fixtures._setup()])
    tracker.retry_pending(now=_fixtures.START)
    assert len(calls) == 1
    assert store.list_outbox()[0]["status"] == "delivery_unknown"
    assert store.list_outbox()[0]["pushed"] is False


@pytest.mark.parametrize("method", ["upsert", "event", "batch"])
def test_stale_armed_snapshot_cannot_erase_pending_confirmation(tmp_path, method):
    tracker, store, notifier = _tracker(tmp_path)
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_fixtures._setup()])
    armed = deepcopy(store.get_idea("S1"))
    confirmed = deepcopy(armed)
    confirmed.update(state="confirmada", confirmation={"price": 100}, events=[*armed["events"], {"state": "confirmada", "at": _fixtures.START.isoformat()}])
    notifier.ok = False
    assert tracker._commit_batch(confirmed, confirmed["events"][-1:])
    if method == "upsert":
        store.upsert_ideas([armed])
    elif method == "event":
        store.commit_idea_event(armed)
    else:
        # Repeat the original transition, not just a bare snapshot write.
        alert = store.list_alerts()[-1]
        outbox = next(o for o in store.list_outbox() if o["state"] == "armada")
        store.commit_idea_batch(armed, [(alert, outbox)])
    assert store.get_idea("S1")["state"] == "confirmada"
    assert store.get_idea("S1")["confirmation"] == {"price": 100}
    notifier.ok = True
    tracker.retry_pending(now=_fixtures.START)
    assert store.pending_outbox() == []


def test_outcome_from_later_batch_waits_for_pending_confirmation(tmp_path):
    tracker, store, notifier = _tracker(tmp_path)
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_fixtures._setup()])
    idea = tracker.active["S1"]
    confirmation = {"state": "confirmada", "at": _fixtures.START.isoformat()}
    idea.update(state="confirmada", events=[*idea["events"], confirmation])
    notifier.ok = False
    assert tracker._commit_batch(idea, [confirmation], now=_fixtures.START)
    outcome = {"state": "alvo", "at": (_fixtures.START + timedelta(minutes=5)).isoformat()}
    idea.update(state="alvo", outcome="alvo", result_r=2, tracking=False, events=[*idea["events"], outcome])
    assert tracker._commit_batch(idea, [outcome], now=_fixtures.START + timedelta(minutes=5))
    assert next(o for o in store.list_outbox() if o["state"] == "alvo")["status"] == "pending"
    recovered = IdeaTracker(store, _fixtures.FakeNotifier(), lambda *a: None,
                            commit_event=lambda idea, payload: store.commit_idea_event(idea, payload["alert"], payload["outbox"]))
    recovered.retry_pending(now=_fixtures.START + timedelta(minutes=5))
    assert store.pending_outbox() == []
    assert set(store.get_idea("S1")["notified"]) == {"armada", "confirmada", "alvo"}


def test_late_claimant_cannot_release_new_owners_lease(tmp_path):
    tracker, store, notifier = _tracker(tmp_path)
    notifier.ok = False
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_fixtures._setup()])
    key = store.list_outbox()[0]["transition_key"]
    first = store.claim_outbox("S1", key, now=100, lease_seconds=30)
    second = store.claim_outbox("S1", key, now=131, lease_seconds=30)
    store.update_outbox("S1", key, "pending", False, claim_token=first["claim_token"])
    assert store.claim_outbox("S1", key, now=132) is None
    store.update_outbox("S1", key, "delivered", True, claim_token=second["claim_token"])
    assert store.list_outbox()[0]["status"] == "delivered"


def test_initial_commit_is_not_followed_by_redundant_fallible_upsert(tmp_path, monkeypatch):
    tracker, store, _ = _tracker(tmp_path)
    monkeypatch.setattr(store, "upsert_ideas", lambda *a: (_ for _ in ()).throw(RuntimeError("redundant disk write")))
    assert tracker.on_setups("GOLD", "XAUUSD", "H1", [_fixtures._setup()])["created"] == 1
    assert store.get_idea("S1") is not None
    assert "S1" in tracker.active
    assert "S1" in tracker.known_setups


def test_completed_limit_arm_does_not_reopen_while_m5_is_confirmed(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    snapshot = {**_replay(state="confirmada"), "source": "live", "limit_trade": {"status": "open"}}
    store.upsert_ideas([{**snapshot, "limit_trade": {"status": "closed"}, "limit_outcome": "stop", "limit_r": -1}])
    store.upsert_ideas([snapshot])
    row = store.get_idea("replay1")
    assert row["state"] == "confirmada"
    assert row["limit_trade"]["status"] == "closed"
    assert row["limit_outcome"] == "stop"
    assert row["limit_r"] == -1


def test_v9_upgrade_deduplicates_only_idea_alerts_and_preserves_structural_history(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    with sqlite3.connect(store.path) as conn:
        conn.execute("DROP INDEX idx_alerts_key_unique")
        conn.execute("DELETE FROM schema_migrations WHERE version=10")
        for kind in ["IDEA_ARMED", "SWEEP_DETECTED"]:
            for _ in range(2):
                conn.execute("INSERT INTO alerts(alert_key, type, severity, symbol, timeframe, created_at, payload) VALUES (?, ?, 'info', 'GOLD', 'H1', '2026-01-01', '{}')", (kind, kind))
    reopened = SQLiteStore(store.path)
    with sqlite3.connect(reopened.path) as conn:
        counts = dict(conn.execute("SELECT type, COUNT(*) FROM alerts GROUP BY type").fetchall())
        index = conn.execute("SELECT sql FROM sqlite_master WHERE name='idx_alerts_key_unique'").fetchone()[0]
    assert counts == {"IDEA_ARMED": 1, "SWEEP_DETECTED": 2}
    assert "WHERE type GLOB 'IDEA_*'" in index


def test_precommit_intention_read_failure_restores_full_snapshot(tmp_path, monkeypatch):
    tracker, store, _ = _tracker(tmp_path)
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_fixtures._setup()])
    before = deepcopy(tracker.active["S1"])
    _bars(store)
    original = store.pending_notification_states
    monkeypatch.setattr(store, "pending_notification_states", lambda *a: (_ for _ in ()).throw(RuntimeError("read failure")))
    with pytest.raises(RuntimeError, match="read failure"):
        tracker.evaluate_symbol("GOLD", _fixtures.START + timedelta(hours=3))
    assert tracker.active["S1"] == before
    assert store.get_idea("S1")["state"] == "armada"
    monkeypatch.setattr(store, "pending_notification_states", original)
    assert tracker.evaluate_symbol("GOLD", _fixtures.START + timedelta(hours=3)) == 3
    assert len(store.list_outbox()) == 4


def test_remote_confirmation_ack_allows_outcome_without_local_reload(tmp_path):
    tracker, store, notifier = _tracker(tmp_path)
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_fixtures._setup()])
    idea = tracker.active["S1"]
    confirmation = {"state": "confirmada", "at": _fixtures.START.isoformat()}
    idea.update(state="confirmada", events=[*idea["events"], confirmation])
    notifier.ok = False
    tracker._commit_batch(idea, [confirmation], now=_fixtures.START)
    other = IdeaTracker(store, _fixtures.FakeNotifier(), lambda *a: None)
    other.retry_pending(now=_fixtures.START)
    assert "confirmada" in store.get_idea("S1")["notified"]
    assert "confirmada" not in idea["notified"]  # A deliberately retains its old snapshot
    outcome = {"state": "alvo", "at": (_fixtures.START + timedelta(minutes=5)).isoformat()}
    idea.update(state="alvo", outcome="alvo", result_r=2, tracking=False, events=[*idea["events"], outcome])
    notifier.ok = True
    tracker._commit_batch(idea, [outcome], now=_fixtures.START + timedelta(minutes=5))
    assert next(o for o in store.list_outbox() if o["state"] == "alvo")["status"] == "delivered"
    assert store.pending_outbox() == []


def test_tracker_status_exposes_uncertain_and_pending_delivery_counts(tmp_path, monkeypatch):
    tracker, store, notifier = _tracker(tmp_path)
    monkeypatch.setattr(notifier, "notify", lambda *a, **kw: {"sent": False, "receipt": "unconfirmed"})
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_fixtures._setup()])
    summary = tracker.summary()["outbox"]
    assert summary["by_status"]["delivery_unknown"] == 1
    assert summary["total"] == 1
    assert store.health()["outbox"] == summary


@pytest.mark.parametrize("score,expected", [(54, False), (55, False), (69, False), (70, True), (79, True), (80, True)])
@pytest.mark.parametrize("probability", [None, {"source": "model", "gate_ready": False, "exp_r": 5}])
def test_notify_policy_boundaries_without_validated_model(tmp_path, score, expected, probability):
    tracker, _, _ = _tracker(tmp_path)
    tracker.notify_score = 70
    assert tracker.eligible({"score": score, "probability": probability}) is expected


@pytest.mark.parametrize("score", [54, 55, 69, 70, 79, 80])
@pytest.mark.parametrize("exp_r,expected", [(-0.1, False), (0.19, False), (0.2, True), (0.4, True)])
def test_validated_model_uses_expected_r_instead_of_score(tmp_path, score, exp_r, expected):
    tracker, _, _ = _tracker(tmp_path)
    tracker.notify_exp_r = 0.2
    assert tracker.eligible({"score": score, "probability": {"source": "model", "gate_ready": True, "exp_r": exp_r}}) is expected


def test_validated_model_policy_uses_net_expectancy_when_available(tmp_path):
    tracker, _, _ = _tracker(tmp_path)
    tracker.notify_exp_r = 0.2
    probability = {"source": "model", "gate_ready": True, "exp_r": 0.24, "exp_r_net": 0.19, "cost_r": 0.05}
    assert tracker.eligible({"score": 80, "probability": probability}) is False
    probability.update(exp_r=0.25, exp_r_net=0.2)
    assert tracker.eligible({"score": 55, "probability": probability}) is True


def test_real_notifier_timeout_is_persisted_unknown_and_not_retried(tmp_path, monkeypatch):
    from services.ict import notifier as module
    import test_ict_notifier_receipts as channel_fixtures

    tracker, store, _ = _tracker(tmp_path)
    process = channel_fixtures.PowerShell(timeout=True)
    launches = []
    def launch(*args, **kwargs):
        launches.append(1)
        return process
    monkeypatch.setattr(module.subprocess, "Popen", launch)
    monkeypatch.setattr(module.IctNotifier, "_live_sound", lambda self: False)
    tracker.notifier = channel_fixtures.notifier()
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_fixtures._setup()])
    row = store.list_outbox()[0]
    assert row["status"] == "delivery_unknown"
    assert row["delivery"]["receipt"] == "unconfirmed"
    tracker.retry_pending(now=_fixtures.START)
    assert launches == [1]
    assert process.killed and process.reaped
