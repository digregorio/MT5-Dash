"""ICT ideas API: board, detail, track record and the idea-framed chart (isolated store, no bridge)."""
from __future__ import annotations

import importlib.util
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import api.main as main
from services.ict import ideas, value_profile, vp_observations
from services.storage.sqlite_store import SQLiteStore
from test_ict_vp_storage import _observation as _vp_observation
from test_ict_vp_storage import _profile as _vp_profile
from test_ict_vp_storage import _run as _vp_run

_spec = importlib.util.spec_from_file_location("_ict_ideas_tests", Path(__file__).with_name("test_ict_ideas.py"))
_t = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_t)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    monkeypatch.setattr(main, "storage", SimpleNamespace(sql=store))
    monkeypatch.setattr(main, "_worker_snapshot_resilient", lambda: {"connected": False})

    def no_bridge(*_a, **_k):
        raise AssertionError("tests must never reach the MT5 bridge")

    monkeypatch.setattr(main, "_command", no_bridge)
    store.set_value("ict_worker_status", {"server_utc_offset_hours": 3.0, "notifications": {"sent": 2, "budget": 20}})
    return TestClient(main.app), store


def _resolved_and_active(store, *, resolved_at=None):
    m5 = _t.m5_rows(_t.APPROACH + _t.drift(101.2, 104.5, 24))
    h1 = _t.to_h1(m5)
    store.upsert_bars("GOLD", "M5", m5, keep=0)
    store.upsert_bars("GOLD", "H1", h1, keep=0)
    won = _t.make_idea()
    won["symbol"] = won["canonical_symbol"] = "GOLD"
    ideas.apply(won, ideas.evaluate(won, h1, m5))
    if resolved_at is not None:
        won["resolved_at"] = resolved_at
    waiting = _t.make_idea(direction="short", target=96.0)
    waiting.update(idea_id="S-wait", setup_id="S-wait", symbol="GOLD", canonical_symbol="GOLD", score=84, tier="A+",
                   detected_at=(datetime.now() - timedelta(hours=1)).isoformat(timespec="seconds"))
    store.upsert_ideas([won, waiting])
    store.set_value("ict_last_prices", {"updated_at": "x", "prices": {"GOLD": {"price": 99.5, "time": "t"}}})
    return won, waiting


def test_board_lists_ideas_in_progress_first_with_utc_times_and_live_distance(client):
    api, store = client
    from services.trade_enrichment import server_now as _sn
    won, waiting = _resolved_and_active(store, resolved_at=_sn(main._ict_offset()).isoformat(timespec="seconds"))
    body = api.get("/api/ict/ideas").json()
    ids = [i["idea_id"] for i in body["items"]]
    assert ids[0] == "S-wait" and won["idea_id"] in ids
    first = body["items"][0]
    assert first["state"] == "armada" and first["deadline"]["label"] == "retração até"
    assert first["deadline"]["remaining_minutes"] == 72 * 60 and first["deadline"]["remaining_label"] == "3 dias de pregão"
    # Short idea, entry 100.0, stop 101.0, price 99.5: half a risk unit past the entry on the profit side.
    assert first["live"]["price"] == 99.5 and first["live"]["from_entry_r"] == pytest.approx(0.5)
    assert first["detected_at_utc"].endswith("+00:00")
    assert body["server_utc_offset_hours"] == 3.0
    assert "targets" not in first["levels"]


def test_detail_and_history_scope(client):
    api, store = client
    won, _ = _resolved_and_active(store)
    detail = api.get(f"/api/ict/ideas/{won['idea_id']}").json()
    assert detail["state"] == "alvo" and detail["events"][-1]["at_utc"]
    assert detail["symbol_history"] == []
    assert api.get("/api/ict/ideas/nope").status_code == 404
    history = api.get("/api/ict/ideas?scope=history&state=alvo").json()["items"]
    assert [i["idea_id"] for i in history] == [won["idea_id"]]


def test_track_record_reports_both_entries_and_the_definition(client):
    api, store = client
    _resolved_and_active(store)
    body = api.get("/api/ict/track-record").json()
    live = body["live"]
    assert live["m5"]["all"]["n"] == 1 and live["m5"]["all"]["wins"] == 1
    assert live["limit"]["all"]["n"] == 1
    assert live["m5"]["by_timeframe"][0]["group"] == "H1"
    assert body["replay"]["m5"]["all"]["n"] == 0
    assert "alvo de liquidez antes do stop" in body["definition"]
    assert body["notifications"]["budget"] == 20


def test_health_exposes_persisted_outbox_counts_through_real_worker_summary(client, tmp_path, monkeypatch):
    """Catch loss/renaming of tracker outbox counts at the worker→HTTP boundary."""
    api, _ = client
    from test_ict_worker_integration_regressions import make_worker
    worker, store, _ = make_worker(tmp_path, monkeypatch)
    monkeypatch.setattr(main, "storage", SimpleNamespace(sql=store))
    monkeypatch.setattr(main, "bridge", worker.bridge)  # Synthetic snapshot; never contact MT5.
    row = {"idea_id": "outbox-health", "source": "live", "state": "confirmada",
           "symbol": "GOLD", "timeframe": "M15", "detected_at": "2026-11-27T12:00:00"}
    pairs = []
    for index, status in enumerate(["pending", "delivered", "delivery_unknown", "delivery_unknown"]):
        key = f"transition-{index}"
        pairs.append(({"alert_key": f"outbox-health:{key}", "type": "IDEA_CONFIRMED"},
                       {"id": f"outbox-health:{key}", "idea_id": row["idea_id"],
                        **({"delivery": {"channel_status": {"ntfy": {"status": "submitted"}}}} if status == "delivered" else {}),
                       "transition_key": key, "state": "confirmada", "status": status, "mode": "live"}))
    assert store.commit_idea_batch(row, pairs)
    worker.publish_status("WAITING_MT5")
    response = api.get("/api/ict/health")
    assert response.status_code == 200
    expected = {"total": 4, "by_status": {"pending": 1, "delivered": 1, "delivery_unknown": 2},
                "by_channel": {"ntfy": {"submitted": 1}, "unknown": {"unknown": 3}}, "without_channel_receipts": 3}
    assert response.json()["worker"]["ideas"]["outbox"] == expected
    assert store.health()["outbox"] == expected
    # Reading health must not claim or retry an ambiguous notification.
    assert api.get("/api/ict/health").json()["worker"]["ideas"]["outbox"] == expected


def test_chart_frames_a_past_idea_from_cached_bars_without_the_bridge(client):
    api, store = client
    won, _ = _resolved_and_active(store)
    body = api.get(f"/api/ict/chart?symbol=GOLD&timeframe=M5&idea_id={won['idea_id']}").json()
    assert body["source"] == "sqlite_last_good" and body["timeframe"] == "M5"
    assert body["idea"]["levels"]["target"] == 104.0 and body["idea"]["confirmation"]["price"] == pytest.approx(100.85)
    assert body["bars"][0]["time"] <= won["detected_at"] and body["server_utc_offset_hours"] == 3.0
    assert isinstance(body["killzones"], list) and isinstance(body["intact_liquidity"], list)
    assert body["value_profile"] is None
    assert api.get("/api/ict/chart?symbol=GOLD&timeframe=H1&idea_id=missing").status_code == 404


def test_chart_value_profile_uses_selected_or_latest_included_observation(client):
    api, store = client
    won, _ = _resolved_and_active(store)
    chart_url = f"/api/ict/chart?symbol=GOLD&timeframe=M5&idea_id={won['idea_id']}"
    baseline = api.get(chart_url).json()
    assert baseline["value_profile"] is None

    old_run = _vp_run("vp-old", created_at="2026-12-01T10:00:00")
    old_run["summary"] = {"partial": False}
    latest_run = _vp_run("vp-latest", status="running", created_at="2026-12-02T10:00:00")
    latest_run["summary"] = {"partial": True}
    store.create_vp_run(old_run)
    store.create_vp_run(latest_run)
    old_observation = _vp_observation("vp-old", won["idea_id"], profile_id="vp-old-profile")
    latest_observation = _vp_observation("vp-latest", won["idea_id"], profile_id="vp-latest-profile")
    old_observation["profile"] = _vp_profile(poc=100.75)
    latest_observation["profile"] = _vp_profile(poc=102.25)
    store.save_vp_observation(old_observation["profile"], old_observation, {})
    store.save_vp_observation(latest_observation["profile"], latest_observation, {})

    latest = api.get(chart_url).json()
    selected = api.get(chart_url + "&vp_run_id=vp-old").json()

    assert latest["value_profile"]["run_id"] == "vp-latest"
    assert latest["value_profile"]["run_status"] == "running"
    assert latest["value_profile"]["partial"] is True
    assert latest["value_profile"]["poc"] == 102.25
    selected_profile = selected["value_profile"]
    assert selected_profile["run_id"] == "vp-old"
    assert selected_profile["run_status"] == "completed"
    assert selected_profile["partial"] is False
    assert selected_profile["poc"] == 100.75 and selected_profile["vah"] == 102.0 and selected_profile["val"] == 99.0
    assert selected_profile["session_start_utc"] == "2026-11-30T22:00:00Z"
    assert selected_profile["session_end_utc"] == "2026-12-01T21:00:00Z"
    assert selected_profile["valid_from_utc"] == "2026-12-01T21:00:00Z"
    assert selected_profile["valid_until_utc"] == "2026-12-02T22:00:00Z"
    assert selected_profile["diagnostics"] == old_observation["diagnostics"]
    assert selected_profile["bins"] == old_observation["profile"]["bins"]
    assert set(baseline).issubset(selected)
    for key in ("bars", "idea", "zones", "structure", "swings", "liquidity", "source"):
        assert selected[key] == baseline[key]


def test_chart_value_profile_is_null_for_excluded_or_missing_observation(client, monkeypatch):
    api, store = client
    won, _ = _resolved_and_active(store)
    excluded_run = _vp_run("vp-excluded")
    store.create_vp_run(excluded_run)
    excluded = _vp_observation(
        "vp-excluded", won["idea_id"], status="excluded",
        exclusion_reason="insufficient_coverage", profile_id=None,
    )
    store.save_vp_observation(None, excluded, {})

    def forbidden(*_args, **_kwargs):
        raise AssertionError("chart must not approximate a value profile from current bars")

    monkeypatch.setattr(value_profile, "build_session_profile", forbidden)
    monkeypatch.setattr(vp_observations, "build_session_profile", forbidden)
    chart_url = f"/api/ict/chart?symbol=GOLD&timeframe=M5&idea_id={won['idea_id']}"

    excluded_body = api.get(chart_url + "&vp_run_id=vp-excluded").json()
    missing_body = api.get(chart_url + "&vp_run_id=missing").json()
    latest_body = api.get(chart_url).json()

    assert excluded_body["bars"] and excluded_body["value_profile"] is None
    assert missing_body["bars"] and missing_body["value_profile"] is None
    assert latest_body["bars"] and latest_body["value_profile"] is None
