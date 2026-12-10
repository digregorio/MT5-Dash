"""Paired holdout reporting and the strictly offline frozen-package runner."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess

import numpy as np
import pytest

from services.ict.ob_entry_experiment import evaluate_pair
from services.ict.ob_entry_report import CampaignSpec, run_campaign, summarize_pairs
import services.storage.sqlite_store as sqlite_store

UTC = timezone.utc
DETECTED = datetime(2026, 1, 5, 10, 0, tzinfo=UTC)


def make_spec(
    *,
    cost: float | None = 0.0,
    quality: bool = True,
    development: tuple[str, str] = ("2025-01-01T00:00:00+00:00", "2025-12-31T00:00:00+00:00"),
    holdout: tuple[str, str] = ("2026-01-01T00:00:00+00:00", "2026-08-01T00:00:00+00:00"),
    outcome_cutoff: str = "2026-09-01T00:00:00+00:00",
    windows: list[dict] | None = None,
) -> CampaignSpec:
    costs = {}
    if windows is not None:
        costs = {scenario: deepcopy(windows) for scenario in ("base", "stress")}
    elif cost is not None:
        costs = {
            scenario: [{"start": "2024-01-01T00:00:00+00:00", "end": "2027-01-01T00:00:00+00:00", "roundtrip_price": cost}]
            for scenario in ("base", "stress")
        }
    return CampaignSpec.from_dict({
        "series": [{"symbol": "TEST", "tick_size": 0.25, "costs": costs}],
        "development": {"start": development[0], "end": development[1]},
        "holdout": {"start": holdout[0], "end": holdout[1]},
        "embargo_minutes": 0,
        "outcome_cutoff": outcome_cutoff,
        "quality": {"clock": quality, "coverage": quality},
        "parameters": {"cap_atr": 1.0},
    })


def arm(
    status: str,
    gross: float | None,
    detected: datetime,
    *,
    entry: float = 104.0,
    fill_end: datetime | None = None,
    exit_end: datetime | None = None,
) -> dict:
    filled = status == "closed"
    fill_end = fill_end or detected + timedelta(minutes=15)
    exit_end = exit_end or detected + timedelta(minutes=30)
    return {
        "status": status,
        "entry": entry,
        "stop": 99.0,
        "target": 110.0,
        "gross_r": gross,
        "reason": "alvo" if filled else status,
        "fill_interval": {"start": detected.isoformat(), "end": fill_end.isoformat()} if filled else None,
        "exit_interval": {"start": fill_end.isoformat(), "end": exit_end.isoformat()} if filled else None,
    }


def pair(
    opportunity_id: str,
    detected: datetime = DETECTED,
    *,
    original_status: str = "closed",
    cap_status: str = "not_entered",
    original_gross: float | None = 0.60,
    cap_gross: float | None = 0.0,
    original_fill_end: datetime | None = None,
    cap_fill_end: datetime | None = None,
    original_exit_end: datetime | None = None,
    cap_exit_end: datetime | None = None,
) -> dict:
    return {
        "opportunity_id": opportunity_id,
        "symbol": "TEST",
        "detected_at": detected.isoformat(),
        "direction": "long",
        "original": arm(original_status, original_gross, detected, fill_end=original_fill_end, exit_end=original_exit_end),
        "cap_1atr": arm(cap_status, cap_gross, detected, entry=102.0, fill_end=cap_fill_end, exit_end=cap_exit_end),
    }


def test_opportunity_denominator_keeps_proven_no_fills() -> None:
    pairs = [
        pair("p1"),
        pair("p2", DETECTED + timedelta(days=1), cap_status="closed", original_gross=-1.06, cap_gross=1.0),
        pair("p3", DETECTED + timedelta(days=2), cap_status="censored", cap_gross=None),
    ]

    report = summarize_pairs(pairs, spec=make_spec())
    metrics = report["holdout"]["base"]

    assert metrics["n_total"] == 3
    assert metrics["n_complete"] == 2
    assert metrics["n_incomplete"] == 1
    assert metrics["delta_net_r"] == pytest.approx(0.73)
    assert metrics["fill_changes"]["lost"] == 1
    assert metrics["original_net_r"] == pytest.approx((0.60 - 1.06) / 2)
    assert metrics["cap_net_r"] == pytest.approx(0.50)


def test_missing_cost_does_not_pass_quality_gate() -> None:
    report = summarize_pairs([pair("p1", cap_gross=None, cap_status="censored")], spec=make_spec(cost=None))

    metrics = report["holdout"]["base"]
    assert metrics["n_complete"] == 0
    assert metrics["incomplete_reasons"]["missing_cost"] == 1
    assert metrics["original_net_r"] is None
    assert "missing_cost" in metrics["fatal_issues"]
    assert report["decision"] == "inconclusivo"


def test_cost_regime_must_cover_whole_fill_interval() -> None:
    boundary = DETECTED + timedelta(minutes=5)
    windows = [
        {"start": "2024-01-01T00:00:00+00:00", "end": boundary.isoformat(), "roundtrip_price": 0.10},
        {"start": boundary.isoformat(), "end": "2027-01-01T00:00:00+00:00", "roundtrip_price": 0.20},
    ]
    item = pair("crosses-cost-regime", cap_status="closed", cap_gross=1.0)

    report = summarize_pairs([item], spec=make_spec(windows=windows))
    metrics = report["holdout"]["base"]

    assert metrics["n_complete"] == 0
    assert metrics["incomplete_reasons"]["ambiguous_cost_regime"] == 1
    assert "ambiguous_cost_regime" in metrics["fatal_issues"]
    assert metrics["original_net_r"] is None
    assert report["decision"] == "inconclusivo"


def test_partially_overlapping_cost_regime_is_ambiguous() -> None:
    windows = [
        {"start": "2024-01-01T00:00:00+00:00", "end": "2027-01-01T00:00:00+00:00", "roundtrip_price": 0.10},
        {
            "start": "2026-01-05T10:05:00+00:00",
            "end": "2026-01-05T10:10:00+00:00",
            "roundtrip_price": 100.0,
        },
    ]
    item = pair("overlapping-cost-regimes", cap_status="closed", cap_gross=1.0)

    report = summarize_pairs([item], spec=make_spec(windows=windows))
    metrics = report["holdout"]["base"]

    assert metrics["n_complete"] == 0
    assert "ambiguous_cost_regime" in metrics["fatal_issues"]
    assert report["decision"] == "inconclusivo"


def test_cost_regime_starting_at_fill_end_is_ambiguous() -> None:
    windows = [
        {"start": "2024-01-01T00:00:00+00:00", "end": "2027-01-01T00:00:00+00:00", "roundtrip_price": 0.10},
        {"start": "2026-01-05T10:15:00+00:00", "end": "2026-02-01T00:00:00+00:00", "roundtrip_price": 100.0},
    ]
    item = pair("cost-starts-at-fill-end", cap_status="closed", cap_gross=1.0)

    report = summarize_pairs([item], spec=make_spec(windows=windows))
    metrics = report["holdout"]["base"]

    assert metrics["n_complete"] == 0
    assert "ambiguous_cost_regime" in metrics["fatal_issues"]
    assert report["decision"] == "inconclusivo"


def test_missing_cost_on_censored_filled_arm_is_fatal() -> None:
    windows = [
        {"start": "2024-01-01T00:00:00+00:00", "end": "2026-03-01T00:00:00+00:00", "roundtrip_price": 0.0},
        {"start": "2026-03-02T00:00:00+00:00", "end": "2027-01-01T00:00:00+00:00", "roundtrip_price": 0.0},
    ]
    pairs = [
        pair(
            f"complete-{i}",
            DETECTED + timedelta(weeks=i % 20, days=i // 20),
            original_gross=0.0,
            cap_status="closed",
            cap_gross=1.0,
        )
        for i in range(100)
    ]
    detected = datetime(2026, 3, 1, 10, 0, tzinfo=UTC)
    idea = {
        "idea_id": "r:filled-before-gap",
        "source": "replay",
        "symbol": "TEST",
        "canonical_symbol": "TEST",
        "timeframe": "M15",
        "direction": "long",
        "detected_at": detected.isoformat(),
        "zone": {"zone_id": "Z-gap", "kind": "OB", "top": 104.0, "bottom": 100.0},
        "levels": {"entry_ref": 104.0, "stop": 99.0, "target": 110.0, "atr": 2.0},
        "state": "armada",
    }
    rows = [
        {"time": "2026-03-01T10:00:00+00:00", "open": 104.0, "high": 105.0, "low": 101.5, "close": 104.0},
        {"time": "2026-03-01T10:30:00+00:00", "open": 104.0, "high": 105.0, "low": 103.0, "close": 104.0},
    ]
    censored = evaluate_pair(idea, rows, [], tick_size=0.25, cutoff=detected + timedelta(minutes=45))
    assert censored["original"]["reason"] == "coverage_gap"
    pairs.append(censored)

    report = summarize_pairs(pairs, spec=make_spec(windows=windows))
    metrics = report["holdout"]["base"]

    assert metrics["n_complete"] == 100
    assert metrics["incomplete_rate"] < 0.05
    assert "missing_cost" in metrics["fatal_issues"]
    assert report["decision"] == "inconclusivo"


@pytest.mark.parametrize("bad_r", [float("nan"), float("inf")])
def test_non_finite_gross_r_is_incomplete(bad_r: float) -> None:
    item = pair("non-finite", original_gross=bad_r)

    metrics = summarize_pairs([item], spec=make_spec())["holdout"]["base"]

    assert metrics["n_complete"] == 0
    assert metrics["original_net_r"] is None
    assert "invalid_risk" in metrics["fatal_issues"]


def test_temporal_boundaries_and_unique_pairs() -> None:
    spec = make_spec(
        development=("2026-01-01T00:00:00+00:00", "2026-02-01T00:00:00+00:00"),
        holdout=("2026-02-01T00:00:00+00:00", "2026-03-01T00:00:00+00:00"),
        outcome_cutoff="2026-03-15T00:00:00+00:00",
    )
    holdout_start = datetime(2026, 3, 1, tzinfo=UTC)
    inside = pair("inside", datetime(2026, 2, 1, 10, tzinfo=UTC), cap_status="closed", cap_gross=1.0)
    touching_end = pair(
        "touching-end",
        datetime(2026, 2, 20, 10, tzinfo=UTC),
        original_fill_end=holdout_start,
        cap_fill_end=holdout_start,
        cap_status="closed",
        cap_gross=1.0,
    )
    outside = pair("outside", holdout_start, cap_status="closed", cap_gross=1.0)
    development_leak = pair(
        "development-leak",
        datetime(2026, 1, 15, 10, tzinfo=UTC),
        original_exit_end=datetime(2026, 2, 1, tzinfo=UTC),
        cap_exit_end=datetime(2026, 2, 1, tzinfo=UTC),
        cap_status="closed",
        cap_gross=1.0,
    )

    report = summarize_pairs([inside, touching_end, outside, development_leak], spec=spec)

    assert report["holdout"]["base"]["n_total"] == 2
    assert report["holdout"]["base"]["n_complete"] == 1
    assert report["holdout"]["base"]["incomplete_reasons"]["fill_outside_window"] == 1
    assert report["holdout"]["base"]["week_starts"] == ["2026-01-26"]
    assert report["development"]["base"]["n_total"] == 1
    assert report["development"]["base"]["n_purged"] == 1
    assert report["development"]["base"]["n_complete"] == 0

    duplicate = pair("duplicate")
    with pytest.raises(ValueError, match="duplicate"):
        summarize_pairs([duplicate, deepcopy(duplicate)], spec=make_spec())


def test_development_no_fill_touching_holdout_is_purged() -> None:
    spec = make_spec(
        development=("2026-01-01T00:00:00+00:00", "2026-02-01T00:00:00+00:00"),
        holdout=("2026-02-01T00:00:00+00:00", "2026-03-01T00:00:00+00:00"),
        outcome_cutoff="2026-03-15T00:00:00+00:00",
    )
    detected = datetime(2026, 1, 31, 23, 30, tzinfo=UTC)
    item = pair(
        "development-no-fill",
        detected,
        original_status="not_entered",
        original_gross=0.0,
        cap_status="not_entered",
        cap_gross=0.0,
    )
    for arm_name in ("original", "cap_1atr"):
        item[arm_name]["resolution_interval"] = {
            "start": "2026-01-31T23:45:00+00:00",
            "end": "2026-02-01T00:00:00+00:00",
        }

    metrics = summarize_pairs([item], spec=spec)["development"]["base"]

    assert metrics["n_purged"] == 1
    assert metrics["n_complete"] == 0


def test_small_sample_is_inconclusive() -> None:
    pairs = [
        pair(f"p{i}", DETECTED + timedelta(days=i), original_gross=0.0, cap_status="closed", cap_gross=1.0)
        for i in range(2)
    ]

    report = summarize_pairs(pairs, spec=make_spec())

    metrics = report["holdout"]["base"]
    assert metrics["delta_net_r"] == pytest.approx(1.0)
    assert metrics["bootstrap_valid_rate"] < 0.95
    assert metrics["ci95"] is None
    assert report["decision"] == "inconclusivo"


def test_bootstrap_uses_empty_holdout_weeks() -> None:
    pairs = [
        pair(
            f"p{i}",
            DETECTED + timedelta(weeks=i % 20, days=i // 20),
            original_gross=0.0,
            cap_status="closed",
            cap_gross=1.0 + (i % 5) / 10,
        )
        for i in range(100)
    ]
    spec = make_spec()

    metrics = summarize_pairs(pairs, spec=spec)["holdout"]["base"]

    weeks = []
    week = datetime(2025, 12, 29, tzinfo=UTC)
    while week < spec.holdout_end:
        weeks.append(week)
        week += timedelta(weeks=1)
    by_week = {week: [] for week in weeks}
    for item in pairs:
        detected = datetime.fromisoformat(item["detected_at"])
        week = (detected - timedelta(days=detected.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
        by_week[week].append(item["cap_1atr"]["gross_r"] - item["original"]["gross_r"])
    rng = np.random.default_rng(20261205)
    draws = []
    for _ in range(2000):
        selected = rng.integers(0, len(weeks), size=len(weeks))
        values = [delta for index in selected for delta in by_week[weeks[int(index)]]]
        if values:
            draws.append(sum(values) / len(values))
    expected = np.percentile(draws, [2.5, 97.5])

    assert metrics["ci95"] == pytest.approx(expected)
    assert metrics["bootstrap_weeks"] == len(weeks)


def test_censoring_blocks_favorable_result() -> None:
    pairs = []
    for i in range(106):
        status = "censored" if i >= 100 else "closed"
        gross = None if status == "censored" else 1.0
        pairs.append(pair(
            f"p{i}",
            DETECTED + timedelta(weeks=i % 20, days=i // 20),
            original_gross=0.0,
            cap_status=status,
            cap_gross=gross,
        ))

    report = summarize_pairs(pairs, spec=make_spec())
    metrics = report["holdout"]["base"]

    assert metrics["n_complete"] == 100
    assert metrics["n_weeks"] == 20
    assert metrics["ci95"] == pytest.approx((1.0, 1.0))
    assert metrics["incomplete_rate"] > 0.05
    assert report["decision"] == "inconclusivo"


def _write_json(path: Path, payload: object) -> dict:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    path.write_bytes(raw)
    return {"path": path.name, "sha256": hashlib.sha256(raw).hexdigest()}


def _campaign_package(root: Path) -> Path:
    package = root / "package"
    package.mkdir()
    detected = datetime(2026, 2, 2, 10, 0, tzinfo=UTC)
    idea = {
        "idea_id": "r:OB-1",
        "setup_id": "OB-1",
        "source": "replay",
        "symbol": "TEST",
        "canonical_symbol": "TEST",
        "timeframe": "M15",
        "direction": "long",
        "detected_at": detected.isoformat(),
        "zone": {"zone_id": "Z1", "kind": "OB", "top": 104.0, "bottom": 100.0},
        "levels": {"entry_ref": 104.0, "stop": 99.0, "target": 110.0, "atr": 2.0},
        "suppressed": False,
        "state": "armada",
    }
    bars = []
    for i, (high, low) in enumerate(((105.0, 101.5), (111.0, 101.0))):
        opened = detected + timedelta(minutes=15 * i)
        bars.append({"time": opened.isoformat(), "open": 104.0, "high": high, "low": low, "close": 104.0, "volume": 1})
    ideas_file = _write_json(package / "ideas.json", [idea])
    m15_file = _write_json(package / "m15.json", bars)
    m5_file = _write_json(package / "m5.json", [])
    manifest = {
        "protocol": "ict-ob-proximal-cap-v1",
        "series": [{
            "symbol": "TEST",
            "tick_size": 0.25,
            "ideas": ideas_file,
            "bars": {"M15": m15_file, "M5": m5_file},
            "costs": {
                scenario: [{"start": "2025-01-01T00:00:00+00:00", "end": "2027-01-01T00:00:00+00:00", "roundtrip_price": 0.0}]
                for scenario in ("base", "stress")
            },
        }],
        "development": {"start": "2025-01-01T00:00:00+00:00", "end": "2025-12-31T00:00:00+00:00"},
        "holdout": {"start": "2026-01-01T00:00:00+00:00", "end": "2026-08-01T00:00:00+00:00"},
        "embargo_minutes": 0,
        "outcome_cutoff": "2026-09-01T00:00:00+00:00",
        "quality": {"clock": True, "coverage": True},
        "parameters": {"cap_atr": 1.0, "timeframe": "M15", "htf": "H4"},
    }
    path = package / "manifest.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def test_output_rejects_linked_existing_ancestor(tmp_path: Path) -> None:
    manifest_path = _campaign_package(tmp_path)
    package = manifest_path.parent
    (package / "subdir").mkdir()
    alias = tmp_path / "alias"
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(alias), str(package)], check=True, capture_output=True)
    else:
        alias.symlink_to(package, target_is_directory=True)

    with pytest.raises(ValueError, match="frozen input package|link"):
        run_campaign(manifest_path, alias / "subdir" / "out")

    assert not (package / "subdir" / "out").exists()


def test_campaign_repeatable_and_offline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    manifest_path = _campaign_package(tmp_path)

    def forbidden_store(*args, **kwargs):
        raise AssertionError("operational SQLite must not be opened")

    monkeypatch.setattr(sqlite_store, "SQLiteStore", forbidden_store)
    first = run_campaign(manifest_path, tmp_path / "out-one")
    second = run_campaign(manifest_path, tmp_path / "out-two")

    assert first == second
    for name in ("campaign.json", "pairs.jsonl", "report.json"):
        assert (tmp_path / "out-one" / name).read_bytes() == (tmp_path / "out-two" / name).read_bytes()
    assert len((tmp_path / "out-one" / "pairs.jsonl").read_text(encoding="utf-8").splitlines()) == 1
    assert not list(tmp_path.rglob("*.sqlite"))

    changed = json.loads(manifest_path.read_text(encoding="utf-8"))
    changed["series"][0]["ideas"]["sha256"] = "0" * 64
    changed_path = manifest_path.with_name("changed-manifest.json")
    changed_path.write_text(json.dumps(changed), encoding="utf-8")
    with pytest.raises(ValueError, match="hash"):
        run_campaign(changed_path, tmp_path / "bad-hash")
    assert not (tmp_path / "bad-hash").exists()

    existing = tmp_path / "existing"
    existing.mkdir()
    sentinel = existing / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")
    with pytest.raises(FileExistsError):
        run_campaign(manifest_path, existing)
    assert sentinel.read_text(encoding="utf-8") == "keep"
    assert not (existing / "report.json").exists()
