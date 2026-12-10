from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from dataclasses import replace

from services.research.prophet_h4.contracts import Coverage
from services.research.prophet_h4.evaluation import Evaluation, PredictionRow
from services.research.prophet_h4.metrics import (
    CoverageBundle,
    classify,
    interval_score,
    paired_metrics,
)


UTC = timezone.utc
BASE = datetime(2025, 1, 6, tzinfo=UTC)


def _row(model: str, index: int, *, point: float | None, actual: float | None = 10.0,
         status: str = "ok", asset: str = "XAUUSD", regime: str = "low") -> PredictionRow:
    target_open = BASE + timedelta(days=7 * (index // 16), hours=4 * (index % 16))
    target_close = target_open + timedelta(hours=4)
    return PredictionRow(
        model=model, phase="holdout", as_of=target_open - timedelta(minutes=1),
        source_open_at=target_open - timedelta(hours=4), target_open_at=target_open,
        target_close_at=target_close, point=point, lo=8.0 if point is not None else None,
        hi=12.0 if point is not None else None, actual=actual, status=status,
        asset=asset, regime=regime,
    )


def _evaluation(prophet_error: float = 0.5, baseline_error: float = 1.0,
                *, prophet_status: str = "ok", prophet_regime: str = "low") -> Evaluation:
    rows: list[PredictionRow] = []
    for index in range(256):
        regime = "high" if (prophet_regime == "high" or index >= 128) else "low"
        lo = 10.1 if index < 51 else 8.0
        hi = 12.0
        for name, point, status in (
            ("prophet_001_off", 10.0 + prophet_error, prophet_status if index == 0 else "ok"),
            ("last", 10.0 + baseline_error, "ok"),
            ("mean20", 10.0 + baseline_error + 1.0, "ok"),
            ("median20", 10.0 + baseline_error + 1.0, "ok"),
            ("ewma010", 10.0 + baseline_error + 1.0, "ok"),
            ("seasonal_median", 10.0 + baseline_error + 1.0, "ok"),
        ):
            rows.append(replace(_row(name, index, point=point, status=status, regime=regime),
                                lo=lo, hi=hi))
    return Evaluation(tuple(rows), ())


def _frozen(champion: str = "last") -> SimpleNamespace:
    return SimpleNamespace(selected_prophet="prophet_001_off", champion_baseline=champion)


def _coverage(*assets: str) -> CoverageBundle:
    partitions = {asset: {
        name: Coverage(1000, 1000, 1000, 1.0) for name in ("warmup", "development", "holdout")
    } for asset in assets}
    counts = {asset: {"warmup": 600, "development": 220, "holdout": 256} for asset in assets}
    return CoverageBundle(partitions, counts, {asset: "reconstructed_as_of" for asset in assets})


def test_interval_score_penalizes_miss() -> None:
    assert interval_score(1.5, 1.0, 2.0) == 1.0
    assert interval_score(0.5, 1.0, 2.0) == 6.0
    assert interval_score(2.5, 1.0, 2.0) == 6.0


def test_bootstrap_is_paired_and_deterministic() -> None:
    identical = paired_metrics(_evaluation(1.0, 1.0), _frozen())
    skill_a = identical.assets["XAUUSD"].skill["last"]
    lower_a = identical.assets["XAUUSD"].bootstrap_lower["last"]
    repeated = paired_metrics(_evaluation(1.0, 1.0), _frozen())
    assert skill_a == pytest.approx(0.0)
    assert lower_a == pytest.approx(0.0)
    assert repeated.assets["XAUUSD"].bootstrap_lower == identical.assets["XAUUSD"].bootstrap_lower

    half_error = paired_metrics(_evaluation(0.5, 1.0), _frozen())
    assert half_error.assets["XAUUSD"].skill["last"] == pytest.approx(0.5)
    assert half_error.assets["XAUUSD"].bootstrap_lower["last"] == pytest.approx(0.5)


def test_strongest_reference_or_zero_blocks_eligibility() -> None:
    tied = paired_metrics(_evaluation(1.0, 1.0), _frozen())
    tied_verdict = classify("confirmatory", _coverage("XAUUSD"), tied)
    assert tied_verdict.assets["XAUUSD"].status == "no_gain"

    zero_denominator = paired_metrics(_evaluation(0.5, 0.0), _frozen())
    zero_verdict = classify("confirmatory", _coverage("XAUUSD"), zero_denominator)
    assert zero_verdict.assets["XAUUSD"].status == "insufficient_evidence"


def test_per_asset_gate_and_exact_guard_bounds() -> None:
    passing = paired_metrics(_evaluation(0.5, 1.0), _frozen())
    passing_verdict = classify("confirmatory", _coverage("XAUUSD"), passing)
    assert passing_verdict.assets["XAUUSD"].status == "eligible_for_shadow"

    for boundary in (0.72, 0.88):
        bounded = replace(passing.assets["XAUUSD"], interval_coverage=boundary)
        assert classify("confirmatory", _coverage("XAUUSD"),
                        type(passing)({"XAUUSD": bounded})).assets["XAUUSD"].status == "eligible_for_shadow"

    xau_rows = _evaluation(0.5, 1.0).rows
    nas_rows = tuple(replace(row, asset="NAS100", point=(12.0 if row.model == "prophet_001_off" else row.point))
                     for row in xau_rows)
    per_asset = paired_metrics(Evaluation(xau_rows + nas_rows, ()), _frozen())
    independent = classify("confirmatory", _coverage("XAUUSD", "NAS100"), per_asset)
    assert independent.assets["XAUUSD"].status == "eligible_for_shadow"
    assert independent.assets["NAS100"].status == "no_gain"

    failing_eval = _evaluation(0.5, 1.0, prophet_regime="high_bad")
    failing_rows = tuple(replace(row, point=11.5)
                         if row.model == "prophet_001_off" and row.regime == "high" else row
                         for row in failing_eval.rows)
    failing = paired_metrics(Evaluation(failing_rows, ()), _frozen())
    failing_verdict = classify("confirmatory", _coverage("XAUUSD"), failing)
    assert failing_verdict.assets["XAUUSD"].status == "no_gain"


def test_missing_required_fit_never_drops_row() -> None:
    metrics = paired_metrics(_evaluation(0.5, 1.0, prophet_status="fit_error"), _frozen())
    assert metrics.assets["XAUUSD"].paired_count == 255
    assert metrics.assets["XAUUSD"].required_failures == 1
    verdict = classify("confirmatory", _coverage("XAUUSD"), metrics)
    assert verdict.assets["XAUUSD"].status == "invalid_run"


def test_missing_truth_is_unscored_not_a_model_failure() -> None:
    evaluation = _evaluation()
    opening = evaluation.rows[0].target_open_at
    rows = tuple(replace(row, actual=None) if row.target_open_at == opening else row for row in evaluation.rows)
    metrics = paired_metrics(replace(evaluation, rows=rows), _frozen())
    assert metrics.assets["XAUUSD"].paired_count == 255
    assert metrics.assets["XAUUSD"].required_failures == 0


def test_observational_mode_reports_metrics_without_shadow_eligibility() -> None:
    metrics = paired_metrics(_evaluation(0.5, 1.0), _frozen())

    verdict = classify("observational", CoverageBundle({}, {"XAUUSD": {
        "warmup": 600, "development": 220, "holdout": 256,
    }}), metrics)

    assert verdict.assets["XAUUSD"].status == "insufficient_evidence"
    assert "observed_sequence_not_confirmatory" in verdict.assets["XAUUSD"].reasons
