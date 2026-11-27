"""Real fits and SQLite projections: temporal isolation of each label arm."""
from datetime import datetime, timedelta, timezone

import pytest

from services.ict import analysis, calibration, costs
from services.storage.sqlite_store import SQLiteStore


START = datetime(2026, 1, 1)


def sample(n=120):
    rows = []
    for k in range(n):
        detected = START + timedelta(days=k)
        resolved = (detected + timedelta(hours=1)).isoformat()
        win = k % 2 == 0
        rows.append({"idea_id": f"r{k}", "source": "replay", "symbol": "GOLD", "canonical_symbol": "GOLD",
                     "timeframe": "H1", "direction": "long", "state": "alvo" if win else "stop",
                     "detected_at": detected.isoformat(), "resolved_at": resolved,
                     "score": 90 if win else 55, "features": {"rr": 2},
                     "outcome": "alvo" if win else "stop", "result_r": 2 if win else -1, "trade": {"rr": 2},
                     "limit_outcome": "alvo" if win else "stop", "limit_r": 2 if win else -1,
                     "limit_trade": {"at": resolved, "rr": 2}})
    return rows


@pytest.mark.parametrize("kind", ["m5", "limit"])
def test_purge_skipped_fold_keeps_oos_rr_aligned_with_predictions(kind):
    rows = sample(90)
    for row in rows[:30]:
        row["resolved_at"] = (START + timedelta(days=40)).isoformat()
        row["limit_trade"]["at"] = row["resolved_at"]
    model = calibration.train(rows, kind=kind, folds=3, min_train=20, min_samples=60)
    assert model["validation"]["oos_n"] == 30
    assert len(model["validation"]["folds"]) == 1
    assert model["validation"]["folds"][0]["train"] == 60


@pytest.mark.parametrize("resolved", [None, "", "invalid", "2026-01-02T00:00:00", "2026-01-03T00:00:00"])
@pytest.mark.parametrize("kind", ["m5", "limit"])
def test_purge_excludes_unknown_or_not_yet_available_labels(resolved, kind):
    row = sample(1)[0]
    row["resolved_at"] = resolved
    row["limit_trade"]["at"] = resolved
    assert calibration.labelled([row], kind, purge_before="2026-01-02T00:00:00") == []


@pytest.mark.parametrize("kind", ["m5", "limit"])
def test_purge_normalizes_offsets_instead_of_comparing_iso_strings(kind):
    row = sample(1)[0]
    row["resolved_at"] = "2026-01-02T01:00:00+02:00"  # Jan 1, 23:00 UTC
    row["limit_trade"]["at"] = row["resolved_at"]
    assert len(calibration.labelled([row], kind, purge_before="2026-01-02T00:00:00Z")) == 1
    row["resolved_at"] = "2026-01-01T23:30:00-02:00"  # Jan 2, 01:30 UTC
    row["limit_trade"]["at"] = row["resolved_at"]
    assert calibration.labelled([row], kind, purge_before="2026-01-02T00:00:00Z") == []


def test_sql_limit_projection_purges_its_own_resolution_not_m5(tmp_path):
    store = SQLiteStore(tmp_path / "labels.sqlite")
    early_limit, late_limit = sample(2)
    early_limit.update(resolved_at="2028-01-01T00:00:00", limit_trade={"at": "2026-01-02T01:00:00", "rr": 2})
    late_limit.update(resolved_at="2026-01-02T01:00:00", limit_trade={"at": "2028-01-01T00:00:00", "rr": 2})
    store.upsert_ideas([early_limit, late_limit])
    projected = store.ideas_for_training()
    assert projected[0]["limit_trade"]["at"] == "2026-01-02T01:00:00"
    cut = "2026-01-03T00:00:00"
    assert [i["idea_id"] for i, _ in calibration.labelled(projected, "limit", purge_before=cut)] == ["r0"]
    assert [i["idea_id"] for i, _ in calibration.labelled(projected, "m5", purge_before=cut)] == ["r1"]


def test_limit_without_resolution_never_borrows_m5_timestamp():
    row = sample(1)[0]
    row["limit_trade"] = {"rr": 2}
    assert calibration.labelled([row], "limit", purge_before="2027-01-01T00:00:00") == []


def test_external_walk_forward_cannot_fit_or_fallback_on_future_labels():
    rows = sample(100)
    for row in rows:
        row["resolved_at"] = "2028-01-01T00:00:00"
    report = analysis.walk_forward_report(rows, kind="m5", min_train=20, step=10)
    assert report["stable"] is False
    assert report["folds"] == [] and report["oos_brier"] is None


def test_external_walk_forward_limit_uses_only_available_limit_labels():
    rows = sample(100)
    for row in rows:
        row["limit_trade"]["at"] = "2028-01-01T00:00:00"
    report = analysis.walk_forward_report(rows, kind="limit", min_train=20, step=10)
    assert report["stable"] is False and report["folds"] == []


def test_calibration_gate_uses_realized_net_r_not_small_gross_profit(monkeypatch):
    monkeypatch.setattr(costs, "cost_r", lambda *a: 0.05)
    rows = sample()
    for row in rows:
        if row["outcome"] == "alvo":
            row["result_r"] = 0.04
    model = calibration.train(rows, kind="m5", folds=3, min_train=20, min_samples=60)
    assert model["ship"] is True
    assert model["gate_ready"] is False
    assert model["validation"]["top_fifth_r"] == 0.04  # gross stays compatible
    assert model["validation"]["top_fifth_net_r"] == -0.01


def test_known_resolution_data_can_still_validate_and_rank(monkeypatch):
    monkeypatch.setattr(costs, "cost_r", lambda *a: 0.05)
    model = calibration.train(sample(), kind="limit", folds=3, min_train=20, min_samples=60)
    assert model["ship"] is True and model["gate_ready"] is True
    assert model["validation"]["oos_n"] == 80
    assert analysis.walk_forward_report(sample(), min_train=20)["stable"] is True
