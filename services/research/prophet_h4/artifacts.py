"""Atomic, non-overwriting publication and integrity checks for research runs."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import shutil
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

RESEARCH_ROOT = Path("data/research/prophet_h4")


def _is_link_or_junction(path: Path) -> bool:
    junction = getattr(path, "is_junction", None)
    return path.is_symlink() or bool(junction and junction())


@dataclass(frozen=True)
class RunBundle:
    manifest: dict[str, Any]
    coverage: dict[str, Any]
    development: dict[str, Any]
    predictions: tuple[dict[str, Any], ...]
    metrics: dict[str, Any]
    report: str
    freeze: dict[str, Any]


@dataclass(frozen=True)
class FreezeReceipt:
    code_sha256: str
    lock_sha256: str
    registration_sha256: str
    protocol_version: str = ""
    created_at_utc: str = ""


@dataclass(frozen=True)
class AuditResult:
    ok: bool
    reasons: tuple[str, ...]


def _safe_run_path(path: Path, *, must_exist: bool = False) -> Path:
    raw = Path(path)
    if ".." in raw.parts:
        raise ValueError("run directory may not contain parent traversal")
    if _is_link_or_junction(RESEARCH_ROOT):
        raise ValueError("research root may not be a symlink")
    root = RESEARCH_ROOT.resolve(strict=True)
    candidate = raw.resolve(strict=must_exist)
    if candidate == root or not candidate.is_relative_to(root):
        raise ValueError("run directory must be a child of data/research/prophet_h4")
    current = root
    for part in candidate.relative_to(root).parts:
        current = current / part
        if _is_link_or_junction(current):
            raise ValueError("run directory may not traverse symlinks or junctions")
    return candidate


def _json_default(value: object) -> object:
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if hasattr(value, "__dict__"):
        return value.__dict__
    if isinstance(value, tuple):
        return list(value)
    raise TypeError(f"cannot serialize {type(value).__name__}")


def _canonical_bytes(value: object) -> bytes:
    return json.dumps(value, default=_json_default, sort_keys=True,
                      separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _write_json(path: Path, value: object) -> None:
    path.write_bytes(_canonical_bytes(value) + b"\n")


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_freeze(run: Path) -> FreezeReceipt:
    run = _safe_run_path(run, must_exist=True)
    freeze_path = run / "freeze.json"
    if _is_link_or_junction(freeze_path):
        raise ValueError("freeze receipt may not be a symlink or junction")
    try:
        raw = json.loads(freeze_path.read_text(encoding="utf-8"))
        receipt = FreezeReceipt(**{key: raw[key] for key in
                                   ("code_sha256", "lock_sha256", "registration_sha256")},
                                protocol_version=str(raw.get("protocol_version", "")),
                                created_at_utc=str(raw.get("created_at_utc", "")))
    except (OSError, UnicodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise ValueError("freeze receipt is missing or invalid") from exc
    for name in ("code_sha256", "lock_sha256", "registration_sha256"):
        value = getattr(receipt, name)
        if len(value) != 64 or any(character not in "0123456789abcdef" for character in value):
            raise ValueError(f"freeze receipt has invalid {name}")
    return receipt


def reserve_target(run: Path, asset: str, target_open_at: str) -> Path:
    run = _safe_run_path(run)
    if not asset or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for char in asset):
        raise ValueError("asset identifier contains unsafe characters")
    try:
        datetime.fromisoformat(target_open_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("target open must be an ISO timestamp") from exc
    run.mkdir(parents=True, exist_ok=True)
    reservations = run / ".reservations"
    if _is_link_or_junction(reservations):
        raise ValueError("reservation directory may not be a symlink or junction")
    reservations.mkdir(exist_ok=True)
    identity = hashlib.sha256(f"{asset}\0{target_open_at}".encode()).hexdigest()
    reservation = reservations / f"{identity}.json"
    with reservation.open("x", encoding="utf-8") as stream:
        json.dump({"asset": asset, "target_open_at": target_open_at}, stream, sort_keys=True)
        stream.write("\n")
    return reservation


def publish_run(run: Path, bundle: RunBundle) -> None:
    run = _safe_run_path(run)
    if run.exists():
        raise FileExistsError("run directory already exists; publication never overwrites")
    run.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".prophet-h4-staging-", dir=run.parent))
    try:
        files: dict[str, bytes] = {
            "coverage.json": _canonical_bytes(bundle.coverage) + b"\n",
            "development.json": _canonical_bytes(bundle.development) + b"\n",
            "metrics.json": _canonical_bytes(bundle.metrics) + b"\n",
            "report.md": bundle.report.encode("utf-8"),
            "freeze.json": _canonical_bytes(bundle.freeze) + b"\n",
        }
        prediction_path = staging / "predictions.csv"
        fieldnames = sorted({str(key) for row in bundle.predictions for key in row})
        if not fieldnames:
            from .evaluation import PredictionRow

            fieldnames = sorted(PredictionRow.__dataclass_fields__)
        with prediction_path.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()
            for row in bundle.predictions:
                writer.writerow({key: _json_default(value) if not isinstance(value, (str, int, float, bool))
                                 and value is not None else value for key, value in row.items()})
        files["predictions.csv"] = prediction_path.read_bytes()
        for name, content in files.items():
            if name != "predictions.csv":
                (staging / name).write_bytes(content)
        hashes = {name: hashlib.sha256(content).hexdigest() for name, content in files.items()}
        manifest = {**bundle.manifest, "artifact_sha256": hashes}
        _write_json(staging / "manifest.json", manifest)
        # A directory rename is atomic on the same filesystem and refuses a destination.
        os.rename(staging, run)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def audit_run(run: Path) -> AuditResult:
    try:
        run = _safe_run_path(run, must_exist=True)
    except (OSError, ValueError) as exc:
        return AuditResult(False, (str(exc),))
    reasons: list[str] = []
    try:
        manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
        expected = manifest["artifact_sha256"]
        if not isinstance(expected, dict):
            raise ValueError("artifact hash inventory is invalid")
    except (OSError, UnicodeError, json.JSONDecodeError, KeyError, ValueError, TypeError) as exc:
        return AuditResult(False, (f"manifest_invalid:{type(exc).__name__}",))
    required = {"coverage.json", "development.json", "metrics.json", "report.md", "freeze.json", "predictions.csv"}
    if set(expected) != required:
        reasons.append("artifact_inventory_mismatch")
    for name in sorted(required):
        path = run / name
        if _is_link_or_junction(path):
            reasons.append(f"artifact_is_link:{name}")
            continue
        try:
            actual = _hash_file(path)
        except OSError:
            reasons.append(f"artifact_missing:{name}")
            continue
        if expected.get(name) != actual:
            reasons.append(f"artifact_hash_mismatch:{name}")
    if not any(reason.startswith("artifact_is_link:") or reason == "artifact_hash_mismatch:freeze.json"
               for reason in reasons):
        try:
            read_freeze(run)
        except ValueError as exc:
            reasons.append(f"freeze_invalid:{exc}")
    context = manifest.get("audit_context")
    if reasons:
        return AuditResult(False, tuple(reasons))
    if context is None:
        reasons.append("metric_recalculation_failed:audit_context_missing")
    else:
        try:
            _audit_recomputed_verdict(run, context)
        except (OSError, ValueError, KeyError, TypeError, csv.Error, json.JSONDecodeError) as exc:
            reasons.append(f"metric_recalculation_failed:{type(exc).__name__}:{exc}")
        except Exception as exc:
            reasons.append(f"metric_recalculation_failed:{type(exc).__name__}:{exc}")
    return AuditResult(not reasons, tuple(reasons))


def _audit_recomputed_verdict(run: Path, context: dict[str, Any]) -> None:
    """Rebuild holdout metrics/verdict from the public prediction ledger, without fits."""
    from .evaluation import Evaluation, PredictionRow
    from .metrics import CoverageBundle, classify, paired_metrics

    if not isinstance(context, dict):
        raise ValueError("audit_context must be an object")
    if context.get("mode") in {"insufficient_data_only", "development_freeze"}:
        stored = json.loads((run / "metrics.json").read_text(encoding="utf-8"))
        expected = context.get("expected")
        if not isinstance(expected, dict) or set(stored) != set(expected):
            raise ValueError("development-only asset inventory differs")
        for asset, status in expected.items():
            if not isinstance(stored.get(asset), dict) or stored[asset].get("status") != status:
                raise ValueError(f"development-only status mismatch for {asset}")
        return
    if "assets" in context:
        if not isinstance(context["assets"], dict):
            raise ValueError("audit_context.assets must be an object")
        asset_contexts = context["assets"]
    else:
        required = {"mode", "selected_prophet", "champion_baseline", "regime_threshold", "coverage"}
        if not required.issubset(context):
            raise ValueError("audit_context is missing frozen metric inputs")
        asset_contexts = None
    rows: list[PredictionRow] = []
    with (run / "predictions.csv").open("r", newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        required_columns = {"asset", "model", "phase", "as_of", "source_open_at",
                            "target_open_at", "target_close_at", "point", "lo", "hi",
                            "actual", "status", "regime"}
        if not reader.fieldnames or not required_columns.issubset(reader.fieldnames):
            raise ValueError("predictions.csv lacks fields required for independent metric reconstruction")
        for raw in reader:
            if raw["phase"] != "holdout":
                continue

            def timestamp(name: str) -> datetime:
                value = raw[name]
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
                if parsed.tzinfo is None or parsed.utcoffset() is None:
                    raise ValueError(f"{name} must contain a UTC offset")
                return parsed

            def number(name: str) -> float | None:
                value = raw[name]
                return None if value == "" else float(value)

            rows.append(PredictionRow(
                model=raw["model"], phase=raw["phase"], as_of=timestamp("as_of"),
                source_open_at=timestamp("source_open_at"),
                target_open_at=timestamp("target_open_at"),
                target_close_at=timestamp("target_close_at"), point=number("point"),
                lo=number("lo"), hi=number("hi"), actual=number("actual"),
                status=raw["status"], reason=raw.get("reason") or None,
                training_rows=int(raw["training_rows"]) if raw.get("training_rows") else None,
                max_training_available_at=raw.get("max_training_available_at") or None,
                training_sha256=raw.get("training_sha256") or None,
                asset=raw["asset"], regime=raw["regime"],
            ))
    if asset_contexts is None:
        asset_contexts = {asset: context for asset in {row.asset for row in rows}}
    reconstructed: dict[str, tuple[Any, Any]] = {}
    for asset, asset_context in asset_contexts.items():
        asset_rows = tuple(row for row in rows if row.asset == asset)
        frozen = SimpleNamespace(
            selected_prophet=str(asset_context["selected_prophet"]),
            champion_baseline=str(asset_context["champion_baseline"]),
        )
        asset_metrics = paired_metrics(Evaluation(asset_rows, ()), frozen)
        coverage = CoverageBundle(
            by_asset={asset: asset_context.get("coverage", {})},
            counts_by_asset={asset: asset_context.get("counts", {})},
            availability_by_asset={asset: asset_context.get("availability_mode", "")},
        )
        asset_verdict = classify(str(asset_context.get("mode", context.get("mode", "confirmatory"))),
                                 coverage, asset_metrics)
        reconstructed[asset] = (asset_metrics.assets.get(asset), asset_verdict.assets.get(asset))
    stored = json.loads((run / "metrics.json").read_text(encoding="utf-8"))
    if not isinstance(stored, dict):
        raise ValueError("metrics.json must be an object indexed by asset")
    not_scored = context.get("not_scored", {})
    if not isinstance(not_scored, dict) or set(not_scored) & set(reconstructed):
        raise ValueError("unscored assets overlap the scored inventory")
    if {row.asset for row in rows} & set(not_scored):
        raise ValueError("unscored asset has holdout prediction rows")
    for asset, status in not_scored.items():
        if not isinstance(status, dict) or status.get("status") not in {"insufficient_data", "invalid_run"} or stored.get(asset) != status:
            raise ValueError(f"unscored status mismatch for {asset}")
    if set(stored) != set(reconstructed) | set(not_scored):
        raise ValueError("stored and recalculated asset inventories differ")
    for asset, (computed, expected) in reconstructed.items():
        record = stored[asset]
        if computed is None or expected is None:
            raise ValueError(f"ledger has no reconstructable prediction rows for {asset}")
        if not isinstance(record, dict) or record.get("status") != expected.status:
            raise ValueError(f"stored verdict differs from reconstructed verdict for {asset}")
        required_metrics = {
            "asset": computed.asset,
            "champion_baseline": computed.champion_baseline,
            "paired_count": computed.paired_count,
            "required_failures": computed.required_failures,
            "mae": computed.mae,
            "bias": computed.bias,
            "skill": computed.skill,
            "bootstrap_lower": computed.bootstrap_lower,
            "bootstrap_upper": computed.bootstrap_upper,
            "bootstrap_sensitivity": computed.bootstrap_sensitivity,
            "interval_coverage": computed.interval_coverage,
            "mean_interval_score": computed.mean_interval_score,
            "reference_interval_score": computed.reference_interval_score,
            "weekly_skill": computed.weekly_skill,
            "weeks_present": computed.weeks_present,
            "regime_skill": computed.regime_skill,
            "regime_counts": computed.regime_counts,
            "half_skill": computed.half_skill,
            "baseline_mae": computed.baseline_mae,
            "denominator_zero": computed.denominator_zero,
            "reasons": computed.reasons,
            "verdict_reasons": expected.reasons,
        }
        for field_name, expected_value in required_metrics.items():
            normalized_expected = json.loads(_canonical_bytes(expected_value))
            if field_name in record and record[field_name] != normalized_expected:
                raise ValueError(f"stored {field_name} differs for {asset}")
        if asset_context.get("mode", context.get("mode")) == "confirmatory":
            absent = set(required_metrics) - set(record)
            if absent:
                raise ValueError(f"confirmatory metrics omit reconstructed fields for {asset}")
