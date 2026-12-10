"""Paired interval/point metrics and per-asset promotion gates."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Mapping

import numpy as np

from .contracts import Coverage
from .evaluation import BASELINE_ORDER, Evaluation, Development, PredictionRow

_REPLICATES = 10_000
_SEED = 20261205
_MIN_TEST_PAIRS = 250
_MIN_WEEKS = 16
_MIN_REGIME = 50
_MIN_COVERAGE = 0.98


@dataclass(frozen=True)
class AssetMetrics:
    asset: str
    champion_baseline: str
    paired_count: int
    required_failures: int
    mae: float | None
    bias: float | None
    skill: dict[str, float]
    bootstrap_lower: dict[str, float]
    bootstrap_upper: dict[str, float]
    bootstrap_sensitivity: dict[str, dict[int, tuple[float, float]]]
    interval_coverage: float | None
    mean_interval_score: float | None
    reference_interval_score: float | None
    weekly_skill: dict[str, tuple[float, ...]]
    half_skill: dict[str, tuple[float | None, float | None]]
    regime_skill: dict[str, dict[str, float | None]]
    weeks_present: int
    regime_counts: dict[str, int]
    baseline_mae: dict[str, float | None]
    denominator_zero: tuple[str, ...]
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class Metrics:
    assets: dict[str, AssetMetrics]


@dataclass(frozen=True)
class CoverageBundle:
    by_asset: dict[str, object]
    counts_by_asset: dict[str, dict[str, int]] = field(default_factory=dict)
    availability_by_asset: dict[str, str] = field(default_factory=dict)

    def ratio(self, asset: str) -> float:
        item = self.by_asset.get(asset)
        if isinstance(item, (int, float)):
            return float(item)
        if isinstance(item, Mapping):
            ratios = []
            for value in item.values():
                if isinstance(value, Coverage):
                    ratios.append(float(value.ratio))
                elif isinstance(value, Mapping) and "ratio" in value:
                    ratios.append(float(value["ratio"]))
                else:
                    ratios.append(float(value))
            return min(ratios) if ratios else 0.0
        if isinstance(item, Coverage):
            return item.ratio
        return 0.0


@dataclass(frozen=True)
class AssetVerdict:
    status: str
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class Verdict:
    assets: dict[str, AssetVerdict]


def interval_score(actual: float, lo: float, hi: float) -> float:
    if not all(math.isfinite(float(value)) for value in (actual, lo, hi)) or lo > hi:
        raise ValueError("interval score requires finite values and lo <= hi")
    return hi - lo + 10.0 * max(lo - actual, 0.0) + 10.0 * max(actual - hi, 0.0)


def _ok(row: PredictionRow) -> bool:
    return (row.status == "ok" and row.point is not None and row.actual is not None
            and math.isfinite(row.point) and math.isfinite(row.actual))


def _origin_key(row: PredictionRow) -> tuple[datetime, datetime]:
    return row.as_of, row.target_open_at


def _block_bootstrap(rows_by_week: dict[datetime, list[tuple[float, float]]],
                     block_weeks: int = 2) -> tuple[float, float] | None:
    weeks = sorted(rows_by_week)
    if len(weeks) != _MIN_WEEKS:
        return None
    if any((weeks[index + 1] - weeks[index]).days != 7 for index in range(len(weeks) - 1)):
        return None
    weekly_prophet = np.asarray([sum(pair[0] for pair in rows_by_week[week]) for week in weeks])
    weekly_baseline = np.asarray([sum(pair[1] for pair in rows_by_week[week]) for week in weeks])
    rng = np.random.Generator(np.random.PCG64(_SEED))
    block_count = math.ceil(_MIN_WEEKS / block_weeks)
    starts = rng.integers(0, _MIN_WEEKS - block_weeks + 1,
                          size=(_REPLICATES, block_count))
    sampled_blocks = starts[..., None] + np.arange(block_weeks)
    sampled = sampled_blocks.reshape(_REPLICATES, -1)[:, :_MIN_WEEKS]
    prophet_sums = weekly_prophet[sampled].sum(axis=1)
    baseline_sums = weekly_baseline[sampled].sum(axis=1)
    if np.any(baseline_sums <= 0):
        return None
    skills = 1.0 - prophet_sums / baseline_sums
    return (float(np.quantile(skills, 0.025, method="linear")),
            float(np.quantile(skills, 0.975, method="linear")))


def _compute_asset(asset: str, rows: tuple[PredictionRow, ...], frozen: Development) -> AssetMetrics:
    prophet_name = frozen.selected_prophet
    by_model: dict[str, dict[tuple[datetime, datetime], PredictionRow]] = {}
    duplicates = 0
    for row in rows:
        if row.asset == asset:
            model_rows = by_model.setdefault(row.model, {})
            key = _origin_key(row)
            duplicates += int(key in model_rows)
            model_rows[key] = row
    prophet_rows = by_model.get(prophet_name, {})
    ref_names = [name for name in BASELINE_ORDER if name in by_model]
    reference_rows = {name: by_model[name] for name in ref_names}
    required_failures = duplicates + sum(
        1 for row in rows if row.asset == asset
        and row.model in {prophet_name, *BASELINE_ORDER}
        and (row.status != "ok" or row.point is None
             or row.lo is None or row.hi is None)
    )
    for key in prophet_rows:
        if any(key not in reference_rows[name] for name in ref_names):
            required_failures += 1
    shared_keys = set(prophet_rows)
    for model_rows in reference_rows.values():
        shared_keys &= set(model_rows)
    paired: list[tuple[PredictionRow, dict[str, PredictionRow]]] = []
    for key in sorted(shared_keys):
        p_row = prophet_rows[key]
        refs = {name: reference_rows[name][key] for name in ref_names}
        if _ok(p_row) and all(_ok(row) for row in refs.values()):
            paired.append((p_row, refs))

    errors_p: dict[tuple[datetime, datetime], float] = {}
    errors_b: dict[str, dict[tuple[datetime, datetime], float]] = {name: {} for name in ref_names}
    week_pairs: dict[datetime, dict[str, list[tuple[float, float]]]] = {}
    interval_scores_p: list[float] = []
    interval_scores_refs_by_model: dict[str, list[float]] = {name: [] for name in ref_names}
    covered = 0
    regimes: dict[str, dict[str, list[float]]] = {}
    halves: dict[str, dict[int, list[tuple[float, float]]]] = {}
    for p_row, refs in paired:
        key = _origin_key(p_row)
        actual = float(p_row.actual)
        p_error = abs(float(p_row.point) - actual)
        errors_p[key] = p_error
        week = datetime.fromisocalendar(p_row.target_open_at.isocalendar().year,
                                        p_row.target_open_at.isocalendar().week, 1).replace(tzinfo=timezone.utc)
        week_pairs.setdefault(week, {})
        week_pairs[week].setdefault("prophet", []).append((p_error, p_error))
        for name, row in refs.items():
            b_error = abs(float(row.point) - actual)
            errors_b[name][key] = b_error
            week_pairs[week].setdefault(name, []).append((p_error, b_error))
        if p_row.lo is not None and p_row.hi is not None:
            interval_scores_p.append(interval_score(actual, p_row.lo, p_row.hi))
            covered += int(p_row.lo <= actual <= p_row.hi)
        for name, row in refs.items():
            if row.lo is not None and row.hi is not None:
                interval_scores_refs_by_model[name].append(interval_score(actual, row.lo, row.hi))
        regime = p_row.regime or "unknown"
        regime_map = regimes.setdefault(regime, {"p": [], **{name: [] for name in ref_names}})
        regime_map["p"].append(p_error)
        for name, row in refs.items():
            regime_map[name].append(abs(float(row.point) - actual))

    mae = (sum(errors_p.values()) / len(errors_p)) if errors_p else None
    baseline_mae: dict[str, float | None] = {}
    skill: dict[str, float] = {}
    lower: dict[str, float] = {}
    upper: dict[str, float] = {}
    bootstrap_sensitivity: dict[str, dict[int, tuple[float, float]]] = {}
    zero: list[str] = []
    weekly_skill: dict[str, tuple[float, ...]] = {}
    half_skill: dict[str, tuple[float | None, float | None]] = {}
    for name in ref_names:
        losses = list(errors_b[name].values())
        b_mae = sum(losses) / len(losses) if losses else None
        baseline_mae[name] = b_mae
        if b_mae is None or b_mae == 0:
            zero.append(name)
            continue
        skill[name] = 1.0 - float(mae) / b_mae if mae is not None else 0.0
        paired_weeks = {
            week: pairs[name] for week, pairs in week_pairs.items() if name in pairs
        }
        boot = _block_bootstrap(paired_weeks)
        if boot is not None:
            lower[name], upper[name] = boot
        bootstrap_sensitivity[name] = {
            block: result for block in (1, 3)
            if (result := _block_bootstrap(paired_weeks, block)) is not None
        }
        weekly_skill[name] = tuple(
            1.0 - sum(p for p, b in week_pairs[week][name]) / sum(b for p, b in week_pairs[week][name])
            if sum(b for p, b in week_pairs[week][name]) else math.nan
            for week in sorted(week_pairs) if name in week_pairs[week]
        )
        halves[name] = {}
        for i, week in enumerate(sorted(week_pairs)):
            for p_err, b_err in week_pairs[week].get(name, []):
                half = 0 if i < 8 else 1
                halves[name].setdefault(half, []).append((p_err, b_err))
        half_values: list[float | None] = []
        for half in (0, 1):
            values = halves[name].get(half, [])
            den = sum(b for _, b in values)
            half_values.append(1.0 - sum(p for p, _ in values) / den if den else None)
        half_skill[name] = (half_values[0], half_values[1])

    regime_skill: dict[str, dict[str, float | None]] = {}
    regime_counts: dict[str, int] = {}
    for regime, values in regimes.items():
        regime_counts[regime] = len(values["p"])
        regime_skill[regime] = {}
        for name in ref_names:
            den = sum(values[name])
            regime_skill[regime][name] = (1.0 - sum(values["p"]) / den) if den else None
    reasons: list[str] = []
    if required_failures:
        reasons.append("required_model_fit_failed")
    if any(value is None for value in baseline_mae.values()) or zero:
        reasons.append("zero_or_missing_baseline_denominator")
    return AssetMetrics(
        asset=asset, champion_baseline=frozen.champion_baseline,
        paired_count=len(paired), required_failures=required_failures,
        mae=mae, bias=(sum(float(p.point) - float(p.actual) for p, _ in paired) / len(paired)) if paired else None,
        skill=skill, bootstrap_lower=lower, bootstrap_upper=upper,
        bootstrap_sensitivity=bootstrap_sensitivity,
        interval_coverage=(covered / len(interval_scores_p)) if interval_scores_p else None,
        mean_interval_score=(sum(interval_scores_p) / len(interval_scores_p)) if interval_scores_p else None,
        reference_interval_score=(min(sum(values) / len(values) for values in interval_scores_refs_by_model.values()
                                      if values) if any(interval_scores_refs_by_model.values()) else None),
        weekly_skill=weekly_skill, half_skill=half_skill, regime_skill=regime_skill,
        weeks_present=len(week_pairs), regime_counts=regime_counts,
        baseline_mae=baseline_mae, denominator_zero=tuple(zero), reasons=tuple(reasons),
    )


def paired_metrics(evaluation: Evaluation, frozen: Development) -> Metrics:
    assets = sorted({row.asset for row in evaluation.rows if row.asset})
    return Metrics({asset: _compute_asset(asset, evaluation.rows, frozen) for asset in assets})


def classify(mode: str, coverage: CoverageBundle, metrics: Metrics) -> Verdict:
    verdicts: dict[str, AssetVerdict] = {}
    for asset, result in metrics.assets.items():
        reasons: list[str] = []
        if mode == "observational":
            verdicts[asset] = AssetVerdict(
                "insufficient_evidence", ("observed_sequence_not_confirmatory",)
            )
            continue
        if mode != "confirmatory":
            verdicts[asset] = AssetVerdict("diagnostic_only", ("non_confirmatory_mode",))
            continue
        partition_coverages = coverage.by_asset.get(asset)
        phase_counts = coverage.counts_by_asset.get(asset, {})
        count_minima_met = (phase_counts.get("warmup", 0) >= 500
                            and phase_counts.get("development", 0) >= 200
                            and phase_counts.get("holdout", 0) >= _MIN_TEST_PAIRS)
        if (not isinstance(partition_coverages, Mapping)
                or not {"warmup", "development", "holdout"}.issubset(partition_coverages)
                or coverage.ratio(asset) < _MIN_COVERAGE
                or not count_minima_met
                or coverage.availability_by_asset.get(asset) not in {"observed", "reconstructed_as_of"}
                or result.paired_count < _MIN_TEST_PAIRS or result.weeks_present < _MIN_WEEKS):
            verdicts[asset] = AssetVerdict("insufficient_data", ("coverage_or_sample_minimum_not_met",))
            continue
        if result.required_failures:
            verdicts[asset] = AssetVerdict("invalid_run", ("required_model_fit_failed",))
            continue
        if result.denominator_zero:
            verdicts[asset] = AssetVerdict("insufficient_evidence", ("zero_baseline_denominator",))
            continue
        if any(result.regime_counts.get(regime, 0) < _MIN_REGIME for regime in ("low", "high")):
            verdicts[asset] = AssetVerdict("insufficient_data", ("regime_sample_minimum_not_met",))
            continue
        no_gain = False
        evidence_missing = False
        for name in BASELINE_ORDER:
            observed = result.skill.get(name)
            bound = result.bootstrap_lower.get(name)
            if observed is None or bound is None:
                evidence_missing = True
                continue
            if observed < 0.05 or bound <= 0:
                no_gain = True
        champion = result.champion_baseline
        if any(value is None or value <= 0
               for value in result.half_skill.get(champion, (None, None))):
            no_gain = True
        if any((value := by_baseline.get(champion)) is not None and value < -0.05
               for by_baseline in result.regime_skill.values()):
            no_gain = True
        if result.interval_coverage is None or not 0.72 <= result.interval_coverage <= 0.88:
            no_gain = True
        if (result.mean_interval_score is None or result.reference_interval_score is None
                or result.mean_interval_score > result.reference_interval_score):
            no_gain = True
        if no_gain:
            status = "no_gain"
            reasons.append("predictive_or_interval_gate_failed")
        elif evidence_missing:
            status = "insufficient_evidence"
            reasons.append("missing_comparison_evidence")
        else:
            status = "eligible_for_shadow"
            reasons.append("all_pre_registered_gates_passed")
        verdicts[asset] = AssetVerdict(status, tuple(reasons))
    return Verdict(verdicts)
