"""Offline command line for isolated Prophet H4 research runs."""

from __future__ import annotations

import argparse
import csv
import dataclasses
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from . import artifacts
from .artifacts import RunBundle
from .contracts import SeriesSpec
from .datasets import _read_json, _read_slots, cache_inventory, load_partition, load_registration
from .evaluation import Development, Evaluation, develop as run_development, evaluate as run_evaluation
from .metrics import CoverageBundle, classify, paired_metrics
from .models import make_models
from .mt5_import import prepare_mt5, prepare_mt5_observed
from .series import OriginLedger, build_origins

RESEARCH_ROOT = artifacts.RESEARCH_ROOT
_PACKAGE_ROOT = Path(__file__).parent
_LOCK_PATH = _PACKAGE_ROOT / "requirements-win-py314.lock"
_PROTOCOL_PATH = Path("docs/superpowers/specs/2026-12-05-prophet-h4-evaluation-protocol.md")
_OBSERVED_PROTOCOL_PATH = Path("docs/superpowers/specs/2026-12-05-prophet-h4-observed-feed-design.md")


def _sha_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _code_sha256() -> str:
    digest = hashlib.sha256()
    for path in sorted(_PACKAGE_ROOT.glob("*.py")):
        digest.update(path.name.encode("utf-8"))
        digest.update(path.read_bytes())
    return digest.hexdigest()


def _registration_path(path: Path) -> Path:
    if artifacts._is_link_or_junction(RESEARCH_ROOT):
        raise ValueError("research root may not be a symlink or junction")
    imports_raw = RESEARCH_ROOT / "imports"
    if artifacts._is_link_or_junction(imports_raw):
        raise ValueError("research imports directory may not be a symlink or junction")
    imports = imports_raw.resolve(strict=True)
    raw = Path(path)
    if ".." in raw.parts:
        raise ValueError("registration path may not contain parent traversal")
    resolved = raw.resolve(strict=True)
    if not resolved.is_relative_to(imports):
        raise ValueError("registration must be inside data/research/prophet_h4/imports")
    current = imports
    for part in resolved.relative_to(imports).parts:
        current = current / part
        if artifacts._is_link_or_junction(current):
            raise ValueError("registration path may not traverse symlinks or junctions")
    return resolved


def _direct_import(path: Path) -> Path:
    imports = RESEARCH_ROOT / "imports"
    if not path.is_absolute():
        path = Path.cwd() / path
    if ".." in path.parts or path.parent != imports.absolute():
        raise ValueError("snapshot and output must be direct children of research imports")
    if any(artifacts._is_link_or_junction(item) for item in (RESEARCH_ROOT, imports, path)):
        raise ValueError("snapshot and output may not traverse symlinks or junctions")
    return path


def _verify_import_metadata(registration: Path) -> bool:
    """Verify a prepared package's public metadata without opening any OHLC."""
    raw = _read_json(registration)
    if "calendar_reconciliation_sha256" not in raw:
        return False  # Other registration formats do not have this sidecar.
    for key, path in (
        ("calendar_reconciliation_sha256", registration.with_name("calendar_reconciliation.json")),
        ("calendar_evidence_sha256", registration.with_name("calendar_evidence.json")),
        ("protocol_sha256", _PROTOCOL_PATH),
    ):
        if artifacts._is_link_or_junction(path) or raw.get(key) != _sha_file(path):
            raise ValueError(f"prepared metadata digest mismatch: {path.name}")
    return True


def _status_bundle(run_name: str, registration_hash: str, mode: str,
                   statuses: dict[str, dict[str, str]]) -> RunBundle:
    overall = {asset: {"status": value["status"], "reason": value["reason"]}
               for asset, value in statuses.items()}
    report = "# Prophet H4 offline run\n\n" + "\n".join(
        f"- {asset}: **{value['status']}** — {value['reason']}" for asset, value in statuses.items()) + "\n"
    now = datetime.now(timezone.utc).isoformat()
    freeze = {"code_sha256": _code_sha256(), "lock_sha256": _sha_file(_LOCK_PATH),
              "registration_sha256": registration_hash, "protocol_version": "h4-v1",
              "created_at_utc": now, "status": "insufficient_data"}
    return RunBundle(
        manifest={"run_id": run_name, "mode": mode, "created_at_utc": now,
                  "source_registration_sha256": registration_hash},
        coverage={asset: {"status": value["status"], "reason": value["reason"]}
                  for asset, value in statuses.items()},
        development={"status": "not_fitted", "reason": "insufficient_data"},
        predictions=(), metrics=overall, report=report, freeze=freeze,
    )


def _develop(args: argparse.Namespace) -> int:
    artifacts.RESEARCH_ROOT = RESEARCH_ROOT
    run = artifacts._safe_run_path(Path(args.run_dir))
    registration_path = _registration_path(Path(args.registration))
    registration = load_registration(registration_path)
    registration_hash = _sha_file(registration_path)
    import_metadata = _verify_import_metadata(registration_path)
    timestamp_checks = (_read_json(registration_path.with_name("calendar_reconciliation.json"))["assets"]
                        if import_metadata else {})
    if registration.code_sha256 != _code_sha256():
        raise ValueError("registered code digest does not match current research code")
    if registration.lock_sha256 != _sha_file(_LOCK_PATH):
        raise ValueError("registered dependency lock digest does not match current lock")
    statuses: dict[str, dict[str, str]] = {}
    coverage: dict[str, dict[str, object]] = {}
    dev_records: dict[str, object] = {}
    prediction_rows: list[dict[str, object]] = []
    freeze_assets: dict[str, object] = {}
    for asset, spec in registration.assets.items():
        if isinstance(spec, str):
            statuses[asset] = {"status": "insufficient_data", "reason": spec}
            continue
        assert isinstance(spec, SeriesSpec)
        holdout_bound = timestamp_checks.get(asset, {}).get("candidate_calendar_by_phase", {}).get("holdout")
        if holdout_bound is not None and (holdout_bound["observed_matched"] < 250
                                          or (holdout_bound["timestamp_match_ratio"] or 0) < 0.98):
            statuses[asset] = {"status": "insufficient_data", "reason": "holdout_timestamp_minimum_not_met"}
            coverage[asset] = {"holdout_timestamp_diagnostic": holdout_bound}
            continue
        registered_phases = set(spec.partitions)
        if not {"warmup", "development", "holdout"}.issubset(registered_phases):
            statuses[asset] = {"status": "insufficient_data", "reason": "required_partition_missing"}
            continue
        try:
            warmup = load_partition(registration, asset, "warmup")
            development_part = load_partition(registration, asset, "development")
        except ValueError as exc:
            statuses[asset] = {"status": "insufficient_data", "reason": f"development_input_invalid:{exc}"}
            continue
        coverage[asset] = {
            "warmup": warmup.coverage.__dict__,
            "development": development_part.coverage.__dict__,
            "holdout": {"status": "registered_not_opened",
                        "sha256": spec.partitions["holdout"]["sha256"]},
        }
        ledger = build_origins((warmup, development_part), "development")
        max_training = max((len(origin.training) for origin in ledger.origins), default=0)
        ledger = _minimum_training(ledger)
        eligible = (warmup.coverage.ratio >= 0.98 and development_part.coverage.ratio >= 0.98
                    and max_training >= 500 and len(ledger.origins) >= 200)
        if not eligible:
            statuses[asset] = {"status": "insufficient_data",
                               "reason": "warmup_or_development_minimum_not_met",
                               "warmup_valid_bars": str(warmup.coverage.valid_bars),
                               "development_origins": str(len(ledger.origins)),
                               "max_causal_training_rows": str(max_training)}
            continue
        try:
            developed = run_development(ledger, make_models())
        except Exception as exc:
            statuses[asset] = {"status": "insufficient_data", "reason": f"development_fit_unavailable:{type(exc).__name__}"}
            continue
        coverage[asset]["development_paired_count"] = developed.paired_count
        if developed.errors:
            statuses[asset] = {"status": "invalid_run", "reason": "required_development_fit_failed"}
            continue
        if developed.paired_count < 200 or not developed.selected_prophet or not developed.champion_baseline:
            statuses[asset] = {"status": "insufficient_data", "reason": "development_paired_minimum_not_met"}
            continue
        statuses[asset] = {"status": "frozen", "reason": "development_selection_and_calibration_complete"}
        dev_records[asset] = {
            "selected_prophet": developed.selected_prophet,
            "champion_baseline": developed.champion_baseline,
            "calibration_quantiles": developed.calibration_quantiles,
            "regime_threshold": developed.regime_threshold,
            "origin_count": len(ledger.origins),
            "paired_count": developed.paired_count,
            "training_rows_max": max_training,
            "errors": developed.errors,
            "exclusions": ledger.exclusions,
        }
        for row in developed.rows:
            prediction_rows.append({**row.__dict__, "asset": asset, "feed": spec.key.source_uid,
                                    "regime": "development"})
        freeze_assets[asset] = {
            **dev_records[asset],
            "availability_mode": spec.availability_mode,
            "dataset_sha256": {phase: metadata["sha256"] for phase, metadata in spec.partitions.items()},
            "slots_sha256": spec.slots_sha256,
        }
    base_bundle = _status_bundle(run.name, registration_hash, registration.mode, statuses)
    frozen_any = any(value["status"] == "frozen" for value in statuses.values())
    development_document: dict[str, object] = {
        "status": "frozen" if frozen_any else "insufficient_data",
        "assets": dev_records,
        "reason": None if frozen_any else "no_asset_met_development_minima",
    }
    freeze = {**base_bundle.freeze, "status": "frozen" if frozen_any else "insufficient_data",
              "assets": freeze_assets}
    bundle = RunBundle(
        manifest={**base_bundle.manifest,
                  **({"source_registration_path": registration_path.relative_to(RESEARCH_ROOT.resolve()).as_posix()}
                     if import_metadata else {}),
                  "protocol_version": registration.protocol_version,
                  "code_matches_registration": registration.code_sha256 == _code_sha256(),
                  "lock_matches_registration": registration.lock_sha256 == _sha_file(_LOCK_PATH),
                  "audit_context": {"mode": "development_freeze" if frozen_any else "insufficient_data_only",
                                    "expected": {asset: ("diagnostic_only" if value["status"] == "frozen"
                                                         else value["status"])
                                                 for asset, value in statuses.items()}},
        },
        coverage={**base_bundle.coverage, **coverage},
        development=development_document,
        predictions=tuple(prediction_rows),
        metrics={asset: {"status": "diagnostic_only" if value["status"] == "frozen" else value["status"],
                         "reasons": [value["reason"]]}
                 for asset, value in statuses.items()},
        report=base_bundle.report,
        freeze=freeze,
    )
    artifacts.publish_run(run, bundle)
    return 0


def _minimum_training(ledger: OriginLedger) -> OriginLedger:
    short = tuple(origin for origin in ledger.origins if len(origin.training) < 500)
    return dataclasses.replace(ledger, origins=tuple(origin for origin in ledger.origins if len(origin.training) >= 500),
                               exclusions=ledger.exclusions + tuple(
                                   f"training_minimum_not_met:{origin.source.open_at.isoformat()}" for origin in short))


def _evaluate(args: argparse.Namespace) -> int:
    artifacts.RESEARCH_ROOT = RESEARCH_ROOT
    try:
        run = artifacts._safe_run_path(Path(args.run_dir), must_exist=True)
        receipt = artifacts.read_freeze(run)
        registration_path = _registration_path(Path(args.registration))
        if receipt.registration_sha256 != _sha_file(registration_path):
            raise ValueError("registration digest does not match frozen receipt")
        registration = load_registration(registration_path)
        import_metadata = _verify_import_metadata(registration_path)
        if receipt.code_sha256 != _code_sha256() or registration.code_sha256 != receipt.code_sha256:
            raise ValueError("code digest does not match frozen receipt")
        if receipt.lock_sha256 != _sha_file(_LOCK_PATH) or registration.lock_sha256 != receipt.lock_sha256:
            raise ValueError("lock digest does not match frozen receipt")
        if not (run / "development.json").is_file():
            raise ValueError("frozen development artifact is missing")
    except (OSError, ValueError) as exc:
        print(f"evaluate: {exc}", file=sys.stderr)
        return 2
    # A status-only/insufficient freeze must never open any final partition or fit a model.
    try:
        development = json.loads((run / "development.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        print("evaluate: development artifact is invalid", file=sys.stderr)
        return 2
    if development.get("status") != "frozen":
        print("evaluate: frozen development is not eligible; insufficient_data", file=sys.stderr)
        return 0
    if not isinstance(development.get("assets"), dict):
        print("evaluate: frozen development has no per-asset selections", file=sys.stderr)
        return 2
    frozen_assets = receipt_payload = json.loads((run / "freeze.json").read_text(encoding="utf-8"))
    frozen_assets = frozen_assets.get("assets", {})
    eligible = [asset for asset, record in development["assets"].items()
                if record.get("selected_prophet") and record.get("champion_baseline")
                and asset in frozen_assets]
    if not eligible:
        print("evaluate: insufficient_data; no asset has a frozen eligible development set")
        return 0

    attempt_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    attempt = run / f"evaluation-{attempt_id}"
    try:
        integrity = artifacts.audit_run(run)
        if not integrity.ok:
            raise ValueError("development freeze failed audit: " + "; ".join(integrity.reasons))
        if receipt_payload.get("status") != "frozen" or set(eligible) != set(frozen_assets):
            raise ValueError("development and freeze inventories disagree")
        for asset in eligible:
            if any(frozen_assets[asset].get(key) != value for key, value in development["assets"][asset].items()):
                raise ValueError(f"{asset} development selection differs from the frozen receipt")
        if registration.mode == "confirmatory":
            # Claim the registration, not this run directory. A failed attempt
            # retains its claim and cannot silently reopen the same holdout.
            claim = artifacts._safe_run_path(RESEARCH_ROOT / ".holdout-attempts" / receipt.registration_sha256)
            if artifacts._is_link_or_junction(claim.parent):
                raise ValueError("holdout attempts directory may not be a link")
            claim.parent.mkdir(exist_ok=True)
            claim.mkdir(exist_ok=False)
        previous = _read_json(run / "metrics.json")
        not_scored = {asset: previous[asset] for asset in registration.assets if asset not in eligible}
        reserved = []
        # Reserve every scheduled target before opening any holdout OHLC.
        for asset in eligible:
            spec = registration.assets.get(asset)
            if not isinstance(spec, SeriesSpec):
                raise ValueError(f"{asset} frozen without a registered series")
            try:
                holdout_meta = spec.partitions["holdout"]
                slots_path = Path(registration.path).parent / asset / "slots.csv"
                if artifacts._is_link_or_junction(slots_path.parent) or artifacts._is_link_or_junction(slots_path):
                    raise ValueError("calendar may not traverse a symlink or junction")
                slots = _read_slots(slots_path, spec.slots_sha256)
            except (OSError, ValueError) as exc:
                not_scored[asset] = {"status": "invalid_run", "reasons": [f"calendar_invalid:{exc}"]}
                continue
            holdout_slots = [slot for slot in slots
                             if holdout_meta["start_at"] <= slot.open_at < holdout_meta["end_at"]
                             and slot.close_at <= holdout_meta["end_at"]]
            for target in holdout_slots:
                artifacts.reserve_target(run, asset, target.open_at.isoformat())
            if not holdout_slots:
                not_scored[asset] = {"status": "insufficient_data", "reasons": ["no_holdout_slots"]}
                continue
            reserved.append(asset)

        with (run / "predictions.csv").open("r", newline="", encoding="utf-8-sig") as stream:
            per_asset_rows = [dict(row) for row in csv.DictReader(stream)
                              if row.get("phase") == "development"]
        per_asset_coverage = _read_json(run / "coverage.json")
        per_asset_counts = {}
        per_asset_availability = {}
        coverage_objects = {}
        metrics_objects = {}
        verdicts = {}
        audit_assets = {}
        for asset in reserved:
            spec = registration.assets.get(asset)
            if not isinstance(spec, SeriesSpec):
                continue
            frozen = frozen_assets[asset]
            for phase in ("warmup", "development", "holdout"):
                declared = spec.partitions[phase]["sha256"]
                if frozen.get("dataset_sha256", {}).get(phase) != declared:
                    raise ValueError(f"{asset}/{phase} dataset digest differs from freeze")
            # load_partition checks the holdout digest and safe path before parsing prices.
            try:
                warmup = load_partition(registration, asset, "warmup")
                development_part = load_partition(registration, asset, "development")
                holdout = load_partition(registration, asset, "holdout")
            except (OSError, ValueError) as exc:
                not_scored[asset] = {"status": "invalid_run", "reasons": [f"partition_invalid:{exc}"]}
                continue
            ledger = _minimum_training(build_origins((warmup, development_part, holdout), "holdout"))
            frozen_development = Development(
                selected_prophet=frozen["selected_prophet"],
                champion_baseline=frozen["champion_baseline"],
                calibration_quantiles={name: tuple(values) for name, values
                                       in frozen["calibration_quantiles"].items()},
                regime_threshold=float(frozen["regime_threshold"]),
                ledger=ledger, rows=(), errors=(),
            )
            models = make_models()
            evaluated = run_evaluation(ledger, frozen_development, models)
            rows = tuple(dataclasses.replace(row, asset=asset) for row in evaluated.rows)
            per_asset_rows.extend({**row.__dict__, "feed": spec.key.source_uid} for row in rows)
            one_metrics = paired_metrics(Evaluation(rows, evaluated.exclusions), frozen_development)
            coverage_objects[asset] = {
                "warmup": warmup.coverage, "development": development_part.coverage,
                "holdout": holdout.coverage,
            }
            per_asset_coverage[asset] = {
                **{name: dataclasses.asdict(value) for name, value in coverage_objects[asset].items()},
                "exclusions": evaluated.exclusions,
            }
            if not rows:
                not_scored[asset] = {"status": "insufficient_data", "reasons": ["no_causal_holdout_origins"]}
                continue
            per_asset_counts[asset] = {
                "warmup": warmup.coverage.valid_bars,
                "development": int(frozen["paired_count"]),
                "holdout": len(ledger.origins),
            }
            per_asset_availability[asset] = spec.availability_mode
            metrics_objects[asset] = one_metrics.assets.get(asset)
            coverage_bundle = CoverageBundle(
                by_asset={asset: coverage_objects[asset]},
                counts_by_asset={asset: per_asset_counts[asset]},
                availability_by_asset={asset: spec.availability_mode},
            )
            one_verdict = classify(registration.mode, coverage_bundle, one_metrics)
            verdicts[asset] = one_verdict.assets[asset]
            audit_assets[asset] = {
                "mode": registration.mode,
                "selected_prophet": frozen["selected_prophet"],
                "champion_baseline": frozen["champion_baseline"],
                "coverage": {name: dataclasses.asdict(value)
                             for name, value in coverage_objects[asset].items()},
                "counts": per_asset_counts[asset],
                "availability_mode": spec.availability_mode,
            }

        metrics_doc = {}
        for asset, value in metrics_objects.items():
            metrics_doc[asset] = {
                **dataclasses.asdict(value),
                "status": verdicts[asset].status,
                "verdict_reasons": verdicts[asset].reasons,
            }
        statuses_report = "\n".join(f"- {asset}: **{verdict.status}** — {', '.join(verdict.reasons)}"
                                     for asset, verdict in verdicts.items())
        statuses_report += "\n" + "\n".join(
            f"- {asset}: **{record['status']}** — {', '.join(record['reasons'])}"
            for asset, record in not_scored.items())
        bundle = RunBundle(
            manifest={"run_id": attempt.name, "mode": registration.mode,
                      "parent_run_id": run.name, "created_at_utc": datetime.now(timezone.utc).isoformat(),
                      **({"source_registration_path": registration_path.relative_to(RESEARCH_ROOT.resolve()).as_posix(),
                          "source_registration_sha256": receipt.registration_sha256} if import_metadata else {}),
                      "audit_context": {"mode": registration.mode, "assets": audit_assets, "not_scored": not_scored}},
            coverage=per_asset_coverage,
            development=development,
            predictions=tuple(per_asset_rows),
            metrics={**not_scored, **metrics_doc},
            report="# Prophet H4 confirmatory evaluation\n\n" + statuses_report + "\n",
            freeze=receipt_payload,
        )
        artifacts.publish_run(attempt, bundle)
    except Exception as exc:
        failure = run / f"evaluation-failure-{attempt_id}.json"
        try:
            with failure.open("x", encoding="utf-8") as stream:
                json.dump({"attempt_id": attempt_id, "error_type": type(exc).__name__,
                           "reason": str(exc), "created_at_utc": datetime.now(timezone.utc).isoformat()},
                          stream, sort_keys=True)
                stream.write("\n")
        except OSError:
            pass
        print(f"evaluate: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m services.research.prophet_h4")
    commands = parser.add_subparsers(dest="command", required=True)
    diagnose = commands.add_parser("diagnose", help="inventory an independent read-only cache copy")
    diagnose.add_argument("--cache-copy", type=Path, required=True)
    prepare = commands.add_parser("prepare-mt5", help="reconcile a frozen Pepperstone H4 snapshot offline")
    prepare.add_argument("--snapshot", type=Path, required=True)
    prepare.add_argument("--calendar", type=Path, required=True)
    prepare.add_argument("--output", type=Path, required=True)
    prepare_observed = commands.add_parser(
        "prepare-mt5-observed", help="prepare an observational dataset from MT5 bars only"
    )
    prepare_observed.add_argument("--snapshot", type=Path, required=True)
    prepare_observed.add_argument("--output", type=Path, required=True)
    develop = commands.add_parser("develop", help="freeze development-only research artifacts")
    develop.add_argument("--registration", type=Path, required=True)
    develop.add_argument("--run-dir", type=Path, required=True)
    evaluate = commands.add_parser("evaluate", help="evaluate a matching frozen run")
    evaluate.add_argument("--registration", type=Path, required=True)
    evaluate.add_argument("--run-dir", type=Path, required=True)
    audit = commands.add_parser("audit", help="verify published artifact hashes")
    audit.add_argument("--run-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "prepare-mt5":
        try:
            output = _direct_import(args.output)
            result = prepare_mt5(_direct_import(args.snapshot), args.calendar, output,
                                 code_sha256=_code_sha256(), lock_sha256=_sha_file(_LOCK_PATH),
                                 protocol_sha256=_sha_file(_PROTOCOL_PATH))
        except (OSError, ValueError) as exc:
            print(f"prepare-mt5: {exc}", file=sys.stderr)
            return 2
        print(json.dumps({asset: entry["status"] for asset, entry in result["assets"].items()}, sort_keys=True))
        return 0
    if args.command == "prepare-mt5-observed":
        try:
            output = _direct_import(args.output)
            result = prepare_mt5_observed(
                _direct_import(args.snapshot), output, code_sha256=_code_sha256(),
                lock_sha256=_sha_file(_LOCK_PATH), protocol_sha256=_sha_file(_OBSERVED_PROTOCOL_PATH),
            )
        except (OSError, ValueError) as exc:
            print(f"prepare-mt5-observed: {exc}", file=sys.stderr)
            return 2
        print(json.dumps({asset: entry["status"] for asset, entry in result["assets"].items()}, sort_keys=True))
        return 0
    if args.command == "diagnose":
        try:
            inventory = cache_inventory(args.cache_copy)
        except (OSError, ValueError) as exc:
            print(f"diagnose: {exc}", file=sys.stderr)
            return 2
        print(json.dumps([item.__dict__ for item in inventory], sort_keys=True))
        return 0
    if args.command == "develop":
        try:
            return _develop(args)
        except (OSError, ValueError, FileExistsError) as exc:
            print(f"develop: {exc}", file=sys.stderr)
            return 2
    if args.command == "evaluate":
        return _evaluate(args)
    if args.command == "audit":
        artifacts.RESEARCH_ROOT = RESEARCH_ROOT
        audit_target = args.run_dir
        if audit_target.is_dir():
            attempts = sorted((path for path in audit_target.glob("evaluation-*") if path.is_dir()),
                              key=lambda path: path.name)
            if attempts:
                audit_target = attempts[-1]
        result = artifacts.audit_run(audit_target)
        if not result.ok:
            print("audit: " + "; ".join(result.reasons), file=sys.stderr)
            return 2
        try:
            manifest = _read_json(audit_target / "manifest.json")
            if (source := manifest.get("source_registration_path")) is not None:
                registration_path = _registration_path(RESEARCH_ROOT / source)
                digest = _sha_file(registration_path)
                if (digest != manifest.get("source_registration_sha256")
                        or digest != artifacts.read_freeze(audit_target).registration_sha256
                        or not _verify_import_metadata(registration_path)):
                    raise ValueError("prepared registration does not match audited run")
        except (OSError, TypeError, ValueError) as exc:
            print(f"audit: {exc}", file=sys.stderr)
            return 2
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
