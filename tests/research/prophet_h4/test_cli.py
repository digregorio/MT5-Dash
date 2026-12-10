from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from services.research.prophet_h4 import artifacts
from services.research.prophet_h4 import __main__ as cli
from services.research.prophet_h4.__main__ import main
from services.research.prophet_h4.contracts import (
    Coverage, Partition, Registration, SeriesKey, SeriesSpec, Split,
)
from tests.research.prophet_h4.test_metrics import _evaluation


def _bundle() -> artifacts.RunBundle:
    return artifacts.RunBundle(
        manifest={"run_id": "fixture-run", "mode": "diagnostic", "audit_context": {
            "mode": "diagnostic", "selected_prophet": "prophet_001_off",
            "champion_baseline": "last", "regime_threshold": 0.0,
            "coverage": {},
        }},
        coverage={"XAUUSD": {"status": "insufficient_data"},
                  "NAS100": {"status": "insufficient_data"}},
        development={"selected": {}},
        predictions=tuple({"asset": asset, "model": "last", "phase": "holdout",
                           "as_of": "2024-12-31T23:59:00Z", "source_open_at": "2024-12-31T20:00:00Z",
                           "target_open_at": "2025-01-01T00:00:00Z", "target_close_at": "2025-01-01T04:00:00Z",
                           "status": "ok", "actual": 1.0, "point": 1.0, "lo": 0.0,
                           "hi": 2.0, "regime": "low"}
                         for asset in ("XAUUSD", "NAS100")),
        metrics={"XAUUSD": {"status": "diagnostic_only"},
                 "NAS100": {"status": "diagnostic_only"}},
        report="# Offline Prophet H4\n\nXAUUSD: diagnostic_only\nNAS100: insufficient_data\n",
        freeze={"code_sha256": "a" * 64, "lock_sha256": "b" * 64,
                "registration_sha256": "c" * 64},
    )


def test_evaluate_requires_matching_frozen_receipt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "research"
    imports = root / "imports"
    imports.mkdir(parents=True)
    monkeypatch.setattr("services.research.prophet_h4.__main__.RESEARCH_ROOT", root)
    monkeypatch.setattr(artifacts, "RESEARCH_ROOT", root)
    registration = imports / "preregistration.json"
    registration.write_text("{}", encoding="utf-8")
    run = root / "attempt"
    run.mkdir()
    (run / "freeze.json").write_text(json.dumps({
        "code_sha256": "a" * 64, "lock_sha256": "b" * 64,
        "registration_sha256": "c" * 64,
    }), encoding="utf-8")
    (run / "development.json").write_text(json.dumps({"status": "frozen"}), encoding="utf-8")
    called = False

    def forbidden(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("model must not run without a matching freeze receipt")

    monkeypatch.setattr("services.research.prophet_h4.__main__.make_models", forbidden)
    monkeypatch.setattr("services.research.prophet_h4.__main__._registration_path", lambda path: registration)
    code = main(["evaluate", "--registration", str(registration), "--run-dir", str(run)])
    assert code == 2
    assert not called


def test_evaluate_valid_insufficient_freeze_stops_before_models(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "research"
    imports = root / "imports"
    imports.mkdir(parents=True)
    monkeypatch.setattr(cli, "RESEARCH_ROOT", root)
    monkeypatch.setattr(artifacts, "RESEARCH_ROOT", root)
    registration_path = imports / "preregistration.json"
    registration_path.write_text("{}", encoding="utf-8")
    run = root / "frozen-insufficient"
    run.mkdir()
    code_hash = cli._code_sha256()
    lock_hash = cli._sha_file(cli._LOCK_PATH)
    registration_hash = cli._sha_file(registration_path)
    (run / "freeze.json").write_text(json.dumps({
        "code_sha256": code_hash, "lock_sha256": lock_hash,
        "registration_sha256": registration_hash, "assets": {},
        "status": "insufficient_data",
    }), encoding="utf-8")
    (run / "development.json").write_text(json.dumps({
        "status": "insufficient_data", "assets": {},
    }), encoding="utf-8")
    registration = SimpleNamespace(
        code_sha256=code_hash, lock_sha256=lock_hash, assets={},
        mode="confirmatory", path=str(registration_path),
    )
    monkeypatch.setattr(cli, "_registration_path", lambda path: registration_path)
    monkeypatch.setattr(cli, "load_registration", lambda path: registration)
    monkeypatch.setattr(cli, "make_models", lambda: pytest.fail("models must not be initialized"))

    assert main(["evaluate", "--registration", str(registration_path), "--run-dir", str(run)]) == 0
    assert not list(run.glob("evaluation-*"))


def test_duplicate_final_open_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "research"
    root.mkdir()
    monkeypatch.setattr(artifacts, "RESEARCH_ROOT", root)
    run = root / "attempt"
    artifacts.reserve_target(run, "XAUUSD", "2025-01-01T00:00:00Z")
    with pytest.raises(FileExistsError):
        artifacts.reserve_target(run, "XAUUSD", "2025-01-01T00:00:00Z")


@pytest.mark.parametrize("tamper", [True, False])
def test_confirmatory_attempt_requires_intact_freeze_and_is_once_per_registration(tmp_path, monkeypatch, tamper):
    root = tmp_path / "research"
    registration_path = root / "imports" / "preregistration.json"
    registration_path.parent.mkdir(parents=True)
    registration_path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(cli, "RESEARCH_ROOT", root)
    monkeypatch.setattr(artifacts, "RESEARCH_ROOT", root)
    code, lock, registration_hash = cli._code_sha256(), cli._sha_file(cli._LOCK_PATH), cli._sha_file(registration_path)
    spec = SeriesSpec(SeriesKey("fixture", "XAUUSD", "H4"), "reconstructed_as_of", "fixture", "UTC", "Bid",
                      "fixture", "a" * 64, {"holdout": {}}, "XAUUSD")
    monkeypatch.setattr(cli, "load_registration", lambda path: SimpleNamespace(
        code_sha256=code, lock_sha256=lock, assets={"XAUUSD": spec}, path=str(path), mode="confirmatory",
    ))
    selections = {"XAUUSD": {"selected_prophet": "prophet_001_off", "champion_baseline": "last"}}
    bundle = artifacts.RunBundle(
        manifest={"audit_context": {"mode": "development_freeze", "expected": {"XAUUSD": "diagnostic_only"}}},
        coverage={}, development={"status": "frozen", "assets": selections}, predictions=(),
        metrics={"XAUUSD": {"status": "diagnostic_only"}}, report="fixture",
        freeze={"status": "frozen", "assets": selections, "code_sha256": code,
                "lock_sha256": lock, "registration_sha256": registration_hash},
    )
    touched = []

    def calendar_access(*args):
        touched.append(True)
        raise ValueError("stop before any price reads")

    monkeypatch.setattr(cli, "_read_slots", calendar_access)
    for identifier in ("first", "second"):
        run = root / "runs" / identifier
        artifacts.publish_run(run, bundle)
        if tamper:
            (run / "freeze.json").write_text(json.dumps({**bundle.freeze, "extra": "changed"}), encoding="utf-8")
        expected = 2 if tamper or identifier == "second" else 0
        assert main(["evaluate", "--registration", str(registration_path), "--run-dir", str(run)]) == expected
        if expected == 0:
            assert main(["audit", "--run-dir", str(run)]) == 0

    assert len(touched) == (0 if tamper else 1)


def test_synthetic_success_remains_diagnostic_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "research"
    root.mkdir()
    monkeypatch.setattr(artifacts, "RESEARCH_ROOT", root)
    run = root / "synthetic"
    bundle = _bundle()
    artifacts.publish_run(run, bundle)
    result = artifacts.audit_run(run)
    assert result.ok
    report = json.loads((run / "metrics.json").read_text(encoding="utf-8"))
    assert report["XAUUSD"]["status"] == "diagnostic_only"


def test_tampered_ledger_or_report_fails_audit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "research"
    root.mkdir()
    monkeypatch.setattr(artifacts, "RESEARCH_ROOT", root)
    run = root / "attempt"
    artifacts.publish_run(run, _bundle())
    (run / "predictions.csv").write_text("tampered\n", encoding="utf-8")
    assert not artifacts.audit_run(run).ok

    second = root / "second"
    artifacts.publish_run(second, _bundle())
    (second / "report.md").write_text("tampered", encoding="utf-8")
    assert not artifacts.audit_run(second).ok


def test_paths_cannot_write_operational_or_escape_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "research"
    root.mkdir()
    monkeypatch.setattr(artifacts, "RESEARCH_ROOT", root)
    with pytest.raises(ValueError):
        artifacts.publish_run(tmp_path / "outside", _bundle())
    with pytest.raises(ValueError):
        artifacts.publish_run(root / ".." / "outside", _bundle())


def test_missing_nas100_report_keeps_xauusd_result(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "research"
    root.mkdir()
    monkeypatch.setattr(artifacts, "RESEARCH_ROOT", root)
    run = root / "partial"
    bundle = _bundle()
    bundle = artifacts.RunBundle(**{
        **bundle.__dict__,
        "metrics": {"XAUUSD": {"status": "eligible_for_shadow"},
                    "NAS100": {"status": "insufficient_data"}},
    })
    artifacts.publish_run(run, bundle)
    metrics = json.loads((run / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["XAUUSD"]["status"] == "eligible_for_shadow"
    assert metrics["NAS100"]["status"] == "insufficient_data"


def test_final_audit_preserves_status_of_asset_that_was_not_scored(tmp_path, monkeypatch):
    root = tmp_path / "research"
    root.mkdir()
    monkeypatch.setattr(artifacts, "RESEARCH_ROOT", root)
    run = root / "partial-final"
    blocked = {"status": "insufficient_data", "reasons": ["calendar_missing"]}
    context = {"mode": "diagnostic", "assets": {
        "XAUUSD": {"selected_prophet": "prophet_001_off", "champion_baseline": "last", "coverage": {}},
    }, "not_scored": {"NAS100": blocked}}
    bundle = _bundle()
    artifacts.publish_run(run, artifacts.RunBundle(**{
        **bundle.__dict__, "manifest": {"audit_context": context},
        "predictions": tuple(row for row in bundle.predictions if row["asset"] == "XAUUSD"),
        "metrics": {"XAUUSD": {"status": "diagnostic_only"}, "NAS100": blocked},
    }))
    assert artifacts.audit_run(run).ok


def test_audit_recalculates_metrics_even_when_artifact_hashes_match(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "research"
    root.mkdir()
    monkeypatch.setattr(artifacts, "RESEARCH_ROOT", root)
    run = root / "recalculable"
    evaluation = _evaluation(0.5, 1.0)
    rows = tuple({**row.__dict__} for row in evaluation.rows)
    context = {
        "mode": "diagnostic",
        "selected_prophet": "prophet_001_off",
        "champion_baseline": "last",
        "regime_threshold": 0.0,
        "coverage": {},
    }
    bundle = _bundle()
    bundle = artifacts.RunBundle(
        manifest={**bundle.manifest, "audit_context": context},
        coverage=bundle.coverage,
        development={"selected_prophet": "prophet_001_off", "champion_baseline": "last",
                     "regime_threshold": 0.0},
        predictions=rows,
        metrics={"XAUUSD": {"status": "eligible_for_shadow"}},
        report=bundle.report,
        freeze=bundle.freeze,
    )
    artifacts.publish_run(run, bundle)
    assert not artifacts.audit_run(run).ok


def test_develop_never_opens_holdout_when_development_is_too_small(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "research"
    imports = root / "imports"
    imports.mkdir(parents=True)
    registration_path = imports / "preregistration.json"
    registration_path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr("services.research.prophet_h4.__main__.RESEARCH_ROOT", root)
    monkeypatch.setattr(artifacts, "RESEARCH_ROOT", root)
    package = __import__("services.research.prophet_h4.__main__", fromlist=["_code_sha256"])
    package_root = Path(package.__file__).parent
    lock_hash = __import__("hashlib").sha256(
        (package_root / "requirements-win-py314.lock").read_bytes()).hexdigest()
    base = __import__("datetime").datetime(2025, 1, 1, tzinfo=__import__("datetime").timezone.utc)
    spec = SeriesSpec(
        key=SeriesKey("feed-a", "XAUUSD", "H4"), availability_mode="reconstructed_as_of",
        identity_evidence="fixture", clock_evidence="UTC", price_basis="spot",
        calendar_version="fixture", slots_sha256="a" * 64,
        partitions={phase: {"path": f"{phase}/bars.csv", "sha256": str(index) * 64,
                            "start_at": base, "end_at": base.replace(day=2)}
                    for index, phase in enumerate(("warmup", "development", "holdout"), 1)},
        root="XAUUSD",
    )
    registration = Registration(
        path=str(registration_path), mode="confirmatory", protocol_version="fixture-v1",
        assets={"XAUUSD": spec},
        splits=tuple(Split(name, base, base.replace(day=2))
                     for name in ("warmup", "development", "holdout")),
        code_sha256=package._code_sha256(), lock_sha256=lock_hash,
    )
    monkeypatch.setattr(package, "load_registration", lambda path: registration)
    opened: list[str] = []

    def partition_loader(reg, asset, phase):
        opened.append(phase)
        return Partition(
            spec.key, Split(phase, base, base.replace(day=2)), (), (),
            Coverage(0, 0, 0, 1.0),
        )

    monkeypatch.setattr(package, "load_partition", partition_loader)
    code = main(["develop", "--registration", str(registration_path),
                 "--run-dir", str(root / "runs" / "too-small")])
    assert code == 0
    assert opened == ["warmup", "development"]
    assert artifacts.audit_run(root / "runs" / "too-small").ok
