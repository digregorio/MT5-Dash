"""Development-only model selection and causal walk-forward evaluation."""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from datetime import datetime
from typing import Mapping

from .models import Predictor
from .series import Origin, OriginLedger

BASELINE_ORDER = ("last", "mean20", "median20", "ewma010", "seasonal_median")
PROPHET_ORDER = ("prophet_001_off", "prophet_005_off", "prophet_001_dw2", "prophet_005_dw2")


@dataclass(frozen=True)
class PredictionRow:
    model: str
    phase: str
    as_of: datetime
    source_open_at: datetime
    target_open_at: datetime
    target_close_at: datetime
    point: float | None
    lo: float | None
    hi: float | None
    actual: float | None
    status: str
    reason: str | None = None
    training_rows: int | None = None
    max_training_available_at: str | None = None
    training_sha256: str | None = None
    asset: str = ""
    regime: str = ""


@dataclass(frozen=True)
class Development:
    selected_prophet: str
    champion_baseline: str
    calibration_quantiles: dict[str, tuple[float, float]]
    regime_threshold: float
    ledger: OriginLedger
    rows: tuple[PredictionRow, ...]
    errors: tuple[str, ...]
    paired_count: int = 0


@dataclass(frozen=True)
class Evaluation:
    rows: tuple[PredictionRow, ...]
    exclusions: tuple[str, ...]


def empirical_residual_quantiles(residuals: list[float] | tuple[float, ...]) -> tuple[float, float]:
    """Return linear empirical 10th and 90th percentiles (NumPy method=linear)."""
    if not residuals:
        raise ValueError("at least one residual is required for calibration")
    ordered = sorted(float(value) for value in residuals)
    if not all(math.isfinite(value) for value in ordered):
        raise ValueError("calibration residuals must be finite")

    def quantile(q: float) -> float:
        position = (len(ordered) - 1) * q
        lower = math.floor(position)
        upper = math.ceil(position)
        fraction = position - lower
        return ordered[lower] * (1 - fraction) + ordered[upper] * fraction

    return quantile(0.10), quantile(0.90)


def _causal(origin: Origin) -> bool:
    return all(label.target.close_at <= origin.as_of and label.available_at <= origin.as_of
               for label in origin.training)


def _attempt(model_name: str, predictor: Predictor, origin: Origin,
             actual: float | None, quantiles: tuple[float, float] = (0.0, 0.0)) -> PredictionRow:
    point: float | None = None
    status = "ok"
    reason: str | None = None
    try:
        if not _causal(origin):
            raise ValueError("training contains a label unavailable at as_of")
        point = float(predictor.predict(origin))
        if not math.isfinite(point):
            status = "non_finite"
            reason = "predictor returned a non-finite value"
            point = None
        else:
            point = max(0.0, point)
    except TimeoutError as exc:
        status, reason = "timeout", str(exc) or "predictor timed out"
    except Exception as exc:
        status, reason = "fit_error", f"{type(exc).__name__}: {exc}"
    audit_entries = getattr(predictor, "fit_audit", ())
    fit_audit = audit_entries[-1] if audit_entries else {}
    lo = hi = None
    if status == "ok" and point is not None:
        lo = max(0.0, point + quantiles[0])
        hi = max(lo, max(0.0, point + quantiles[1]))
    return PredictionRow(
        model=model_name, phase=origin.phase, as_of=origin.as_of,
        source_open_at=origin.source.open_at, target_open_at=origin.target.open_at,
        target_close_at=origin.target.close_at, point=point, lo=lo, hi=hi,
        actual=actual, status=status, reason=reason,
        training_rows=fit_audit.get("training_rows"),
        max_training_available_at=fit_audit.get("max_available_at"),
        training_sha256=fit_audit.get("training_sha256"),
    )


def _select(rows: list[PredictionRow], candidates: tuple[str, ...]) -> str:
    losses: dict[str, float] = {}
    for name in candidates:
        valid = [row for row in rows if row.model == name and row.status == "ok" and row.actual is not None]
        if valid:
            losses[name] = statistics.fmean(abs(row.actual - row.point)  # type: ignore[operator]
                                             for row in valid if row.point is not None)
    return min(losses, key=lambda name: (losses[name], candidates.index(name))) if losses else ""


def develop(ledger: OriginLedger, models: Mapping[str, Predictor]) -> Development:
    """Select the variants and calibrate only from development outcomes."""
    rows: list[PredictionRow] = []
    paired_rows: list[PredictionRow] = []
    paired_count = 0
    errors: list[str] = []
    residuals: dict[str, list[float]] = {name: [] for name in models}
    for origin in ledger.origins:
        attempts = [_attempt(name, predictor, origin, None) for name, predictor in models.items()]
        outcome = ledger.outcomes.get(origin.target.open_at)
        actual = outcome.value if outcome is not None else None
        common_origin = actual is not None and bool(attempts) and all(
            row.status == "ok" and row.point is not None for row in attempts)
        paired_count += int(common_origin)
        for attempt in attempts:
            row = PredictionRow(
                model=attempt.model, phase=attempt.phase, as_of=attempt.as_of,
                source_open_at=attempt.source_open_at, target_open_at=attempt.target_open_at,
                target_close_at=attempt.target_close_at, point=attempt.point,
                lo=attempt.lo, hi=attempt.hi, actual=actual, status=attempt.status,
                reason=attempt.reason, training_rows=attempt.training_rows,
                max_training_available_at=attempt.max_training_available_at,
                training_sha256=attempt.training_sha256,
            )
            rows.append(row)
            if row.status != "ok":
                errors.append(f"{row.model}:{origin.target.open_at.isoformat()}:{row.status}:{row.reason}")
            if common_origin and row.point is not None and actual is not None:
                residuals[row.model].append(actual - row.point)
                paired_rows.append(row)
    selected_prophet = _select(paired_rows, PROPHET_ORDER)
    champion_baseline = _select(paired_rows, BASELINE_ORDER)
    quantiles = {name: empirical_residual_quantiles(values) for name, values in residuals.items() if values}
    level_values = [statistics.median(label.value for label in origin.recent_segment[-20:])
                    for origin in ledger.origins if origin.recent_segment]
    regime_threshold = statistics.median(level_values) if level_values else 0.0
    return Development(selected_prophet, champion_baseline, quantiles, regime_threshold,
                       ledger, tuple(rows), tuple(errors), paired_count)


def evaluate(ledger: OriginLedger, frozen: Development,
             models: Mapping[str, Predictor]) -> Evaluation:
    """Evaluate frozen models; append each target truth only after prediction attempts."""
    rows: list[PredictionRow] = []
    exclusions = list(ledger.exclusions)
    for origin in ledger.origins:
        # Read truth after every model has received only the origin and causal history.
        attempts = [_attempt(name, predictor, origin, None,
                             frozen.calibration_quantiles.get(name, (0.0, 0.0)))
                    for name, predictor in models.items()]
        outcome = ledger.outcomes.get(origin.target.open_at)
        actual = outcome.value if outcome is not None else None
        if actual is None:
            exclusions.append(f"unscored_missing_truth:{origin.target.open_at.isoformat()}")
        origin_level = statistics.median(label.value for label in origin.recent_segment[-20:])
        regime = "high" if origin_level > frozen.regime_threshold else "low"
        rows.extend(PredictionRow(
            model=row.model, phase=row.phase, as_of=row.as_of,
            source_open_at=row.source_open_at, target_open_at=row.target_open_at,
            target_close_at=row.target_close_at, point=row.point, lo=row.lo, hi=row.hi,
            actual=actual, status=row.status, reason=row.reason,
            training_rows=row.training_rows,
            max_training_available_at=row.max_training_available_at,
            training_sha256=row.training_sha256,
            asset=row.asset, regime=regime,
        ) for row in attempts)
        exclusions.extend(f"{row.model}:{origin.target.open_at.isoformat()}:{row.status}:{row.reason}"
                          for row in attempts if row.status != "ok")
    return Evaluation(tuple(rows), tuple(exclusions))
