"""Read-only value-profile diagnostic API contracts (isolated store, no bridge)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import api.main as main
import config
from services.ict import vp_metrics, vp_observations, vp_runner
from services.ict import value_profile
from services.storage.sqlite_store import SQLiteStore
from test_ict_vp_storage import _observation, _profile, _run


class _ForbiddenBridge:
    def __getattr__(self, name):
        raise AssertionError(f"tests must never reach the MT5 bridge: {name}")


@pytest.fixture()
def client(tmp_path, monkeypatch):
    store = SQLiteStore(tmp_path / "vp-api.sqlite")
    monkeypatch.setattr(main, "storage", SimpleNamespace(sql=store))
    monkeypatch.setattr(main, "bridge", _ForbiddenBridge())
    monkeypatch.setattr(main, "_worker_snapshot_resilient", _ForbiddenBridge())
    monkeypatch.setattr(main, "_command", _ForbiddenBridge())
    monkeypatch.setattr(config, "ICT_VP_SYMBOLS", '{"XAUUSD":{"price_step":0.25,"expected_m15_bars":96}}')
    return TestClient(main.app), store


def _save_observation(store, run, observation, profile=None):
    store.save_vp_observation(profile, observation, {})


def test_vp_post_only_queues_requested_run_and_returns_202(client, monkeypatch):
    api, store = client

    def forbidden(*_args, **_kwargs):
        raise AssertionError("POST must not compute or execute diagnostic work")

    monkeypatch.setattr(vp_runner, "run_chunk", forbidden)
    monkeypatch.setattr(vp_runner, "summarize_run", forbidden)
    monkeypatch.setattr(vp_observations, "build_session_profile", forbidden)

    response = api.post("/api/ict/vp/diagnostic/runs", json={"days": 90, "sources": ["live", "replay"]})

    assert response.status_code == 202
    body = response.json()
    assert body["run_id"].startswith("vp-")
    assert body["status"] == "queued"
    assert body["days"] == 90 and body["sources"] == ["live", "replay"]
    assert body["processed"] == 0 and body["summary"] is None
    assert store.get_vp_run(body["run_id"])["status"] == "queued"


def test_vp_post_rejects_empty_sources_with_422(client):
    api, store = client

    response = api.post("/api/ict/vp/diagnostic/runs", json={"days": 90, "sources": []})

    assert response.status_code == 422
    assert store.list_vp_runs() == []


def test_vp_post_rejects_unsupported_source_with_422(client):
    api, store = client

    response = api.post("/api/ict/vp/diagnostic/runs", json={"days": 90, "sources": ["live", "external"]})

    assert response.status_code == 422
    assert store.list_vp_runs() == []


def test_vp_post_rejects_empty_symbol_config_with_actionable_422(client, monkeypatch):
    api, store = client
    monkeypatch.setattr(config, "ICT_VP_SYMBOLS", "{}")

    response = api.post("/api/ict/vp/diagnostic/runs", json={"days": 90, "sources": ["live"]})

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "no_symbols_configured"
    assert "ICT_VP_SYMBOLS" in response.json()["detail"]["message"]
    assert store.list_vp_runs() == []


def test_vp_post_maps_active_run_conflict_to_409(client):
    api, store = client
    active = store.create_vp_run(_run("active", status="running"))

    response = api.post("/api/ict/vp/diagnostic/runs", json={"days": 90, "sources": ["live"]})

    assert response.status_code == 409
    assert active["run_id"] in response.json()["detail"]
    assert [run["run_id"] for run in store.list_vp_runs()] == ["active"]


def test_vp_report_uses_latest_or_selected_run_and_persisted_summary(client):
    api, store = client
    older = _run("older", created_at="2026-12-01T10:00:00")
    older["summary"] = {"partial": False, "coverage": {"total": 1}, "conclusion": "inconclusive"}
    newer = _run("newer", created_at="2026-12-02T10:00:00")
    newer["summary"] = {"partial": False, "coverage": {"total": 2}, "conclusion": "no_measured_effect"}
    store.create_vp_run(older)
    store.create_vp_run(newer)
    heartbeat = datetime.now(timezone.utc).isoformat()
    store.set_value("ict_worker_status", {"state": "MONITORING", "heartbeat_at": heartbeat})

    latest_response = api.get("/api/ict/vp/diagnostic?source=replay&kind=m5")
    selected_response = api.get("/api/ict/vp/diagnostic?run_id=older&source=live&kind=limit")

    assert latest_response.status_code == selected_response.status_code == 200
    latest = latest_response.json()
    assert latest["run"]["run_id"] == "newer"
    assert [run["run_id"] for run in latest["runs"]] == ["newer", "older"]
    assert latest["summary"] == newer["summary"]
    assert latest["effective_status"] == "completed"
    assert latest["roadmap"]["phase_a"] == {"status": "completed", "conclusion": "no_measured_effect"}
    assert latest["roadmap"]["phase_b"] == {"implemented": False, "requires_human_review": True}
    assert latest["source"] == "replay" and latest["kind"] == "m5"
    assert latest["worker_heartbeat"]["at"] == heartbeat
    assert latest["worker_heartbeat"]["status"] == "fresh"
    assert selected_response.json()["run"]["run_id"] == "older"
    assert selected_response.json()["summary"] == older["summary"]
    assert api.get("/api/ict/vp/diagnostic?run_id=missing").status_code == 404


@pytest.mark.parametrize("stored_status", ["queued", "running"])
def test_vp_stalled_is_presentation_only_for_old_run_heartbeat(client, stored_status):
    api, store = client
    run = _run("active", status=stored_status)
    run["heartbeat_at"] = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    store.create_vp_run(run)
    before = store.get_vp_run("active")

    response = api.get("/api/ict/vp/diagnostic?run_id=active")

    assert response.status_code == 200
    assert response.json()["effective_status"] == "stalled"
    assert response.json()["run"]["status"] == stored_status
    assert store.get_vp_run("active") == before


def test_vp_observations_filter_exclusions_and_groups_without_truncating_total(client):
    api, store = client
    store.create_vp_run(_run("run"))
    inside = _observation("run", "inside", detected_at="2026-12-01T12:00:00")
    outside = _observation("run", "outside", inside=False, detected_at="2026-12-01T13:00:00")
    excluded = _observation(
        "run", "excluded", status="excluded", exclusion_reason="insufficient_coverage",
        profile_id=None, detected_at="2026-12-01T14:00:00",
    )
    _save_observation(store, "run", inside, _profile())
    _save_observation(store, "run", outside, _profile())
    _save_observation(store, "run", excluded)

    excluded_body = api.get(
        "/api/ict/vp/diagnostic/observations?run_id=run&status=excluded&group=insufficient_coverage"
    ).json()
    included_body = api.get(
        "/api/ict/vp/diagnostic/observations?run_id=run&status=included&limit=1"
    ).json()
    inside_body = api.get(
        "/api/ict/vp/diagnostic/observations?run_id=run&group=inside"
    ).json()

    assert excluded_body["total"] == 1 and excluded_body["limit"] == 50
    assert [row["idea_id"] for row in excluded_body["items"]] == ["excluded"]
    assert excluded_body["items"][0]["exclusion_reason"] == "insufficient_coverage"
    assert included_body["total"] == 2 and included_body["limit"] == 1
    assert [row["idea_id"] for row in included_body["items"]] == ["outside"]
    assert [row["idea_id"] for row in inside_body["items"]] == ["inside"]


def test_vp_observation_detail_embeds_profile_and_missing_is_404(client):
    api, store = client
    store.create_vp_run(_run("run"))
    included = _observation("run", "idea-1")
    included["profile"] = _profile(poc=101.25)
    _save_observation(store, "run", included, included["profile"])

    response = api.get("/api/ict/vp/diagnostic/observations/idea-1?run_id=run")

    assert response.status_code == 200
    body = response.json()
    assert body["idea_id"] == "idea-1" and body["run_id"] == "run"
    assert body["profile"]["poc"] == 101.25
    assert body["profile"]["bins"] == included["profile"]["bins"]
    assert body["diagnostics"]["zone_in_value"] is True
    assert api.get("/api/ict/vp/diagnostic/observations/missing?run_id=run").status_code == 404


def test_vp_completed_report_get_does_not_compute_bootstrap_or_scan_ideas(client, monkeypatch):
    api, store = client
    completed = _run("completed")
    completed["summary"] = {"partial": False, "coverage": {"total": 2}, "conclusion": "inconclusive"}
    store.create_vp_run(completed)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("GET must only read bounded persisted report artifacts")

    monkeypatch.setattr(store, "list_ideas", forbidden)
    monkeypatch.setattr(store, "list_bars", forbidden)
    monkeypatch.setattr(store, "list_vp_observations", forbidden)
    monkeypatch.setattr(value_profile, "build_session_profile", forbidden)
    monkeypatch.setattr(vp_observations, "build_session_profile", forbidden)
    monkeypatch.setattr(vp_metrics, "summarize_run", forbidden)
    monkeypatch.setattr(vp_metrics, "compare_value_membership", forbidden)
    monkeypatch.setattr(vp_runner, "run_chunk", forbidden)
    monkeypatch.setattr(config, "ICT_TICK_POLL_SECONDS", 20.0)

    response = api.get("/api/ict/vp/diagnostic?run_id=completed")

    assert response.status_code == 200
    assert response.json()["summary"] == completed["summary"]
    assert response.json()["effective_status"] == "completed"
