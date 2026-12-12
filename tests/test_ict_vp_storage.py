"""Versioned value-profile artifacts and transactional checkpoint tests."""
from __future__ import annotations

from contextlib import closing
import sqlite3

import pytest

from services.storage.sqlite_store import SQLiteStore


def _run(run_id: str, *, status: str = "completed", created_at: str = "2026-12-01T10:00:00") -> dict:
    return {
        "run_id": run_id,
        "status": status,
        "created_at": created_at,
        "days": 90,
        "sources": ["live", "replay"],
        "cutoff_at": "2026-12-01T09:00:00Z",
        "idea_ids": ["idea-1", "idea-2"],
        "total": 2,
        "processed": 0,
        "included": 0,
        "excluded": 0,
        "failed": 0,
        "current_idea_id": None,
        "heartbeat_at": None,
        "summary": {"partial": True},
        "error": None,
    }


def _profile(*, poc: float = 100.5) -> dict:
    return {
        "schema_version": 1,
        "algorithm_version": "range_uniform_v1",
        "session_start_utc": "2026-11-30T22:00:00Z",
        "session_end_utc": "2026-12-01T21:00:00Z",
        "valid_from_utc": "2026-12-01T21:00:00Z",
        "valid_until_utc": "2026-12-02T22:00:00Z",
        "timeframe": "M15",
        "price_step": 1.0,
        "expected_bars": 96,
        "observed_bars": 96,
        "coverage": 1.0,
        "total_volume": 960.0,
        "poc": poc,
        "vah": 102.0,
        "val": 99.0,
        "bins": [{"index": 100, "low": 100.0, "high": 101.0, "price": poc, "volume": 960.0, "in_value": True}],
    }


def _observation(
    run_id: str,
    idea_id: str,
    *,
    status: str = "included",
    inside: bool = True,
    exclusion_reason: str | None = None,
    profile_id: str | None = "profile-1",
    detected_at: str = "2026-12-01T12:00:00",
) -> dict:
    included = status == "included"
    diagnostics = {
        "zone_in_value": inside,
        "zone_poc_ahead_atr": 0.25,
        "sweep_nearest_value_atr": 0.5,
        "sweep_nearest_value_level": "poc",
        "stop_nearest_value_atr": 1.5,
        "stop_nearest_value_level": "val",
    } if included else None
    return {
        "run_id": run_id,
        "idea_id": idea_id,
        "source": "live",
        "symbol": "GOLD",
        "canonical_symbol": "XAUUSD",
        "timeframe": "M15",
        "direction": "long",
        "detected_at": detected_at,
        "status": status,
        "exclusion_reason": exclusion_reason,
        "profile_id": profile_id if included else None,
        "profile": _profile() if included else None,
        "diagnostics": diagnostics,
        "idea_hash": f"hash-{idea_id}",
        "outcomes": {
            "m5": {"outcome": "alvo", "result_r": 2.0, "trade": {"rr": 2.0}},
            "limit": {"outcome": None, "result_r": None, "trade": None},
        },
    }


def _schema16_copy(store: SQLiteStore, destination) -> None:
    """Make an independent schema-15 database image for upgrade testing."""
    with closing(sqlite3.connect(store.path)) as conn:
        conn.executescript("""
            DROP TABLE IF EXISTS ict_vp_observations;
            DROP TABLE IF EXISTS ict_vp_profiles;
            DROP TABLE IF EXISTS ict_vp_runs;
            DELETE FROM schema_migrations WHERE version=16;
        """)
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        with closing(sqlite3.connect(destination)) as target:
            conn.backup(target)


def test_migration_16_is_additive_idempotent_and_preserves_schema15_data(tmp_path):
    fresh_path = tmp_path / "fresh.sqlite"
    fresh = SQLiteStore(fresh_path)
    assert fresh.health()["schema_version"] == 18

    with closing(sqlite3.connect(fresh_path)) as conn:
        versions = [row[0] for row in conn.execute("SELECT version FROM schema_migrations ORDER BY version")]
        # 17 is the integration branch's backtest migration; this branch
        # converges both DDL sets at 18, so 17 is absent here by design.
        assert versions == [*range(1, 17), 18]
        for table in ("ict_vp_runs", "ict_vp_profiles", "ict_vp_observations"):
            assert conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
        run_pk = {row[1]: row[5] for row in conn.execute("PRAGMA table_info(ict_vp_runs)")}
        profile_pk = {row[1]: row[5] for row in conn.execute("PRAGMA table_info(ict_vp_profiles)")}
        observation_pk = {row[1]: row[5] for row in conn.execute("PRAGMA table_info(ict_vp_observations)")}
        assert run_pk["run_id"] == 1
        assert profile_pk["profile_id"] == 1
        assert observation_pk["run_id"] == 1 and observation_pk["idea_id"] == 2

    original = SQLiteStore(tmp_path / "schema15.sqlite")
    ideas = [{
        "idea_id": f"{source}-1", "source": source, "symbol": "GOLD", "canonical_symbol": "XAUUSD",
        "timeframe": "M15", "direction": "long", "state": "alvo", "tracking": False,
        "detected_at": "2026-11-01T12:00:00", "outcome": "alvo", "result_r": 2.0,
    } for source in ("live", "replay")]
    original.upsert_ideas(ideas)
    original.set_value("vp-migration-fixture", {"preserved": True})
    upgraded_path = tmp_path / "upgraded.sqlite"
    _schema16_copy(original, upgraded_path)

    upgraded = SQLiteStore(upgraded_path)
    assert upgraded.health()["schema_version"] == 18
    assert upgraded.get_value("vp-migration-fixture") == {"preserved": True}
    assert upgraded.get_idea("live-1")["outcome"] == "alvo"
    assert upgraded.get_idea("replay-1")["source"] == "replay"
    SQLiteStore(upgraded_path)
    SQLiteStore(upgraded_path)
    with closing(sqlite3.connect(upgraded_path)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM schema_migrations WHERE version=16").fetchone()[0] == 1


def test_run_crud_uses_mutable_allowlist_and_latest_ordering(tmp_path):
    store = SQLiteStore(tmp_path / "runs.sqlite")
    older = store.create_vp_run(_run("older", created_at="2026-12-01T10:00:00"))
    newer = store.create_vp_run(_run("newer", created_at="2026-12-02T10:00:00"))
    assert older["run_id"] == "older" and older["updated_at"]
    assert store.get_vp_run("missing") is None
    assert store.latest_vp_run()["run_id"] == "newer"
    assert [run["run_id"] for run in store.list_vp_runs(limit=1)] == ["newer"]

    store.update_vp_run("older", {
        "processed": 1,
        "included": 1,
        "heartbeat_at": "2026-12-02T10:01:00Z",
        "summary": {"partial": True, "included": 1},
        "error": "temporary",
    })
    patched = store.get_vp_run("older")
    assert patched["processed"] == patched["included"] == 1
    assert patched["heartbeat_at"] == "2026-12-02T10:01:00Z"
    assert patched["summary"] == {"partial": True, "included": 1}
    assert patched["error"] == "temporary"
    assert patched["created_at"] == "2026-12-01T10:00:00"
    assert patched["updated_at"] != older["updated_at"] or patched["summary"] != older["summary"]

    with pytest.raises(ValueError, match="mutable"):
        store.update_vp_run("older", {"run_id": "rewritten", "idea_ids": []})
    assert store.get_vp_run("older")["run_id"] == "older"
    assert store.get_vp_run("older")["idea_ids"] == ["idea-1", "idea-2"]


def test_one_active_run_is_checked_transactionally_and_by_partial_unique_index(tmp_path):
    store = SQLiteStore(tmp_path / "active.sqlite")
    store.create_vp_run(_run("queued", status="queued"))
    with pytest.raises(RuntimeError, match="active"):
        store.create_vp_run(_run("second", status="running"))

    # Bypass the Python conflict check: the partial unique index must still
    # reject a second active row rather than merely one row per status value.
    with closing(sqlite3.connect(store.path)) as conn:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO ict_vp_runs(run_id,status,created_at,updated_at,payload) VALUES (?,?,?,?,?)",
                ("direct", "running", "2026-12-02T10:00:00", "2026-12-02T10:00:00", "{}"),
            )

    store.update_vp_run("queued", {"status": "completed"})
    store.create_vp_run(_run("now-running", status="running"))
    with pytest.raises(RuntimeError, match="active"):
        store.update_vp_run("queued", {"status": "running"})
    assert store.get_vp_run("queued")["status"] == "completed"


def test_profile_and_observation_round_trip_upsert_and_filters(tmp_path):
    store = SQLiteStore(tmp_path / "observations.sqlite")
    store.create_vp_run(_run("run"))
    profile = _profile()
    inside = _observation("run", "inside", profile_id="shared")
    outside = _observation("run", "outside", inside=False, detected_at="2026-12-01T13:00:00")
    excluded = _observation(
        "run", "excluded", status="excluded", exclusion_reason="insufficient_coverage",
        profile_id=None, detected_at="2026-12-01T14:00:00",
    )
    store.save_vp_observation(profile, inside, {"processed": 1, "included": 1, "heartbeat_at": "2026-12-02T10:00:00Z"})
    store.save_vp_observation(profile, outside, {"processed": 2, "included": 2})
    store.save_vp_observation(None, excluded, {"processed": 3, "excluded": 1})

    assert store.find_vp_profile("shared") == profile
    assert store.find_vp_profile("missing") is None
    assert store.get_vp_observation("run", "inside") == inside
    assert store.get_vp_observation("run", "missing") is None
    assert store.count_vp_observations("run") == 3
    assert store.count_vp_observations("run", status="included") == 2
    assert store.count_vp_observations("run", group="inside") == 1
    assert store.count_vp_observations("run", group="outside") == 1
    assert store.count_vp_observations("run", group="insufficient_coverage") == 1
    assert [row["idea_id"] for row in store.list_vp_observations("run", status="included", group="inside")] == ["inside"]
    assert [row["idea_id"] for row in store.list_vp_observations("run", limit=2)] == ["excluded", "outside"]
    assert store.get_vp_run("run")["processed"] == 3
    assert store.get_vp_run("run")["heartbeat_at"] == "2026-12-02T10:00:00Z"

    replacement = {**inside, "idea_hash": "replacement-hash", "diagnostics": {**inside["diagnostics"], "zone_poc_ahead_atr": 0.75}}
    store.save_vp_observation(_profile(poc=999.0), replacement, {"processed": 3, "included": 2})
    assert store.count_vp_observations("run") == 3
    assert store.get_vp_observation("run", "inside") == replacement
    assert store.find_vp_profile("shared") == profile  # profiles are immutable


def test_latest_observation_for_idea_uses_latest_run_and_optional_scope(tmp_path):
    store = SQLiteStore(tmp_path / "latest.sqlite")
    store.create_vp_run(_run("old", created_at="2026-12-01T10:00:00"))
    store.create_vp_run(_run("new", created_at="2026-12-02T10:00:00"))
    old = _observation("old", "same-idea", detected_at="2026-12-02T12:00:00")
    new = _observation("new", "same-idea", detected_at="2026-11-01T12:00:00")
    store.save_vp_observation(_profile(), old, {})
    store.save_vp_observation(_profile(), new, {})

    assert store.latest_vp_observation_for_idea("same-idea") == new
    assert store.latest_vp_observation_for_idea("same-idea", run_id="old") == old
    assert store.latest_vp_observation_for_idea("same-idea", run_id="missing") is None
    assert store.latest_vp_observation_for_idea("missing") is None


def test_transactional_save_rolls_back_profile_observation_and_progress(tmp_path, monkeypatch):
    store = SQLiteStore(tmp_path / "rollback.sqlite")
    store.create_vp_run(_run("run", status="running"))

    def fail_after_observation(*args, **kwargs):
        raise RuntimeError("injected checkpoint failure")

    monkeypatch.setattr(store, "_apply_vp_run_patch", fail_after_observation, raising=False)
    with pytest.raises(RuntimeError, match="injected checkpoint failure"):
        store.save_vp_observation(
            _profile(), _observation("run", "idea-1", profile_id="profile-1"),
            {"processed": 1, "included": 1, "heartbeat_at": "2026-12-02T10:00:00Z"},
        )

    assert store.get_vp_observation("run", "idea-1") is None
    assert store.find_vp_profile("profile-1") is None
    run = store.get_vp_run("run")
    assert run["processed"] == 0 and run["included"] == 0
    assert run["heartbeat_at"] is None
    assert run["summary"] == {"partial": True}


def test_prune_keeps_active_runs_and_only_unreferenced_profiles(tmp_path):
    store = SQLiteStore(tmp_path / "prune.sqlite")
    for index in range(4):
        run_id = f"completed-{index}"
        store.create_vp_run(_run(run_id, created_at=f"2026-12-0{index + 1}T10:00:00"))
        observation = _observation(run_id, f"idea-{index}", profile_id=f"profile-{index}")
        store.save_vp_observation(_profile(), observation, {})
    store.create_vp_run(_run("active-old", status="running", created_at="2026-11-01T10:00:00"))
    active_observation = _observation("active-old", "active-idea", profile_id="profile-active")
    store.save_vp_observation(_profile(), active_observation, {})

    # A retained observation shares completed-3's profile; completed-2's
    # profile has no other reference and must be removed with its expired run.
    shared = _observation("completed-3", "shared-idea", profile_id="profile-1")
    store.save_vp_observation(_profile(), shared, {})
    store.prune_vp_runs(keep=1)

    assert store.get_vp_run("active-old") is not None
    assert store.get_vp_observation("active-old", "active-idea") == active_observation
    assert store.find_vp_profile("profile-active") is not None
    assert store.get_vp_run("completed-3") is not None
    assert store.get_vp_run("completed-2") is None
    assert store.get_vp_run("completed-1") is None
    assert store.get_vp_run("completed-0") is None
    assert store.get_vp_observation("completed-2", "idea-2") is None
    assert store.find_vp_profile("profile-2") is None
    assert store.find_vp_profile("profile-0") is None
    assert store.find_vp_profile("profile-1") is not None  # shared by retained run


def test_group_only_observation_filter_uses_group_index(tmp_path):
    store = SQLiteStore(tmp_path / "group-index.sqlite")
    with closing(sqlite3.connect(store.path)) as conn:
        plan = conn.execute(
            "EXPLAIN QUERY PLAN SELECT payload FROM ict_vp_observations "
            "WHERE run_id=? AND group_key=? ORDER BY detected_at DESC, idea_id LIMIT 50",
            ("run", "inside"),
        ).fetchall()
    details = " ".join(str(row[-1]) for row in plan)
    assert "group_key=?" in details
