"""Tester boundary tests; replacement/rollback belong to SQLiteStore's contract."""
from copy import deepcopy
import sqlite3

import pytest

from services.ict import tester
from services.storage.sqlite_store import SQLiteStore


def replay_row(state="confirmada"):
    return {"idea_id": "r1", "source": "replay", "symbol": "GOLD", "canonical_symbol": "GOLD",
            "timeframe": "H1", "direction": "long", "state": state,
            "detected_at": "2026-01-01T00:00:00", "outcome": None, "result_r": None}


class AtomicStore:
    """Only the explicitly authorized replacement API may change this dataset."""
    def __init__(self, failure=None):
        self.rows = [{**replay_row("alvo"), "outcome": "alvo", "result_r": 2}]
        self.values = {}
        self.failure = failure
        self.replacements = []

    def get_value(self, key, default=None):
        return self.values.get(key, default)

    def set_value(self, key, value):
        self.values[key] = value

    def upsert_ideas(self, rows):
        raise AssertionError("non-atomic upsert forbidden")

    def replace_replay_ideas(self, symbol, rows):
        self.replacements.append((symbol, deepcopy(rows)))
        if self.failure:
            raise self.failure
        self.rows = deepcopy(rows)
        return len(rows)


def test_cycle_replaces_final_replay_through_atomic_api_before_training():
    store = AtomicStore()
    trained = []
    report = tester.run_cycle(store, symbols=["GOLD"], replay=lambda s: {"ideas": [replay_row()]},
                              retrain=lambda s: trained.extend(deepcopy(s.rows)))
    assert report["error"] is None
    assert report["replayed"] == "GOLD" and report["ideas"] == 1
    assert trained == [replay_row()]
    assert store.replacements == [("GOLD", [replay_row()])]
    assert "GOLD" in store.values["ict_tester_state"]["last_runs"]


@pytest.mark.parametrize("failure", [ValueError("invalid row"), OSError("disk rollback")])
def test_replace_failure_does_not_advance_schedule_or_retrain(failure):
    store = AtomicStore(failure)
    before = deepcopy(store.rows)
    trained = []
    report = tester.run_cycle(store, symbols=["GOLD"], replay=lambda s: {"ideas": [replay_row()]},
                              retrain=lambda s: trained.append(True))
    assert report["error"] == str(failure)
    assert report["replayed"] is None and report["ideas"] == 0
    assert store.rows == before and trained == []
    assert "ict_tester_state" not in store.values


@pytest.mark.parametrize("result", [None, [], {"ideas": []}, {"ideas": [{}]}, {"ideas": "bad"},
                                     {"error": "bad replay", "ideas": [replay_row()]}])
def test_invalid_replay_preserves_previous_dataset(result):
    # Row-level validation is delegated to the atomic store, before any write.
    store = AtomicStore(ValueError("invalid row"))
    before = deepcopy(store.rows)
    trained = []
    report = tester.run_cycle(store, symbols=["GOLD"], replay=lambda s: result,
                              retrain=lambda s: trained.append(True))
    assert report["error"]
    assert store.rows == before and trained == []
    assert "ict_tester_state" not in store.values


def test_sqlite_cycle_recomputes_final_before_training_and_preserves_other_datasets(tmp_path):
    store = SQLiteStore(tmp_path / "replay.sqlite")
    old = {**replay_row("alvo"), "outcome": "alvo", "result_r": 2}
    live = {**old, "idea_id": "live", "source": "live"}
    other = {**old, "idea_id": "other", "symbol": "OTHER"}
    store.upsert_ideas([old, {**old, "idea_id": "stale"}, live, other])
    live, other = store.get_idea("live"), store.get_idea("other")
    trained = []
    report = tester.run_cycle(store, symbols=["GOLD"], replay=lambda s: {"ideas": [replay_row()]},
                              retrain=lambda s: trained.append(s.get_idea("r1")))
    assert report["error"] is None and report["ideas"] == 1
    assert len(trained) == 1
    assert {key: trained[0][key] for key in replay_row()} == replay_row()
    assert store.get_idea("stale") is None
    assert store.get_idea("live") == live and store.get_idea("other") == other
    assert "GOLD" in store.get_value("ict_tester_state")["last_runs"]


@pytest.mark.parametrize("fault", ["malformed", "duplicate", "live_collision", "disk"])
def test_sqlite_cycle_failure_preserves_dataset_and_schedule(tmp_path, fault):
    store = SQLiteStore(tmp_path / "replay.sqlite")
    old = {**replay_row("alvo"), "outcome": "alvo", "result_r": 2}
    live = {**old, "idea_id": "live", "source": "live"}
    store.upsert_ideas([old, live])
    old, live = store.get_idea("r1"), store.get_idea("live")
    schedule = {"last_runs": {"OTHER": "2026-01-01T00:00:00"}}
    store.set_value("ict_tester_state", schedule)
    rows = [{**replay_row(), "idea_id": "new1"}]
    if fault == "malformed":
        rows.append({})
    elif fault == "duplicate":
        rows.append(rows[0].copy())
    elif fault == "live_collision":
        rows.append({**replay_row(), "idea_id": "live"})
    else:
        rows.append({**replay_row(), "idea_id": "new2"})
        with sqlite3.connect(store.path) as conn:
            conn.execute("CREATE TRIGGER fail_replay BEFORE INSERT ON ict_ideas WHEN NEW.idea_id='new2' BEGIN SELECT RAISE(ABORT, 'disk rollback'); END")
    trained = []
    report = tester.run_cycle(store, symbols=["GOLD"], replay=lambda s: {"ideas": rows},
                              retrain=lambda s: trained.append(True))
    assert report["error"] and report["replayed"] is None and report["ideas"] == 0
    assert trained == []
    assert store.get_idea("r1") == old and store.get_idea("live") == live
    assert store.get_idea("new1") is None and store.get_idea("new2") is None
    assert store.get_value("ict_tester_state") == schedule
