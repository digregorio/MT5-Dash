from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from services.research.prophet_h4.contracts import Slot
from services.research.prophet_h4.series import Label, Origin, OriginLedger
from services.research.prophet_h4.evaluation import develop, evaluate, empirical_residual_quantiles
from services.research.prophet_h4.models import (
    BaselinePredictor,
    ProphetPredictor,
    make_models,
)


UTC = timezone.utc
BASE = datetime(2025, 1, 1, tzinfo=UTC)


def _ledger(count: int = 24, *, phase: str = "development") -> OriginLedger:
    origins = []
    outcomes = {}
    history = []
    for index in range(count + 20):
        source = Slot(BASE + timedelta(hours=4 * index), BASE + timedelta(hours=4 * (index + 1)))
        target = Slot(source.close_at, source.close_at + timedelta(hours=4))
        label = Label(target, target.close_at, 8.0)
        outcomes[target.open_at] = label
        if index >= 20:
            known = tuple(item for item in history
                          if item.target.close_at <= source.close_at and item.available_at <= source.close_at)
            origin = Origin(source, target, source.close_at, phase, known, known[-20:])
            origins.append(origin)
        history.append(label)
    return OriginLedger(tuple(origins), outcomes, ())


def test_all_baselines_and_seasonal_fallback() -> None:
    origin = _ledger(1).origins[0]
    values = tuple(Label(item.target, item.available_at, float(i + 1))
                   for i, item in enumerate(origin.recent_segment))
    origin = Origin(origin.source, origin.target, origin.as_of, origin.phase, values, values)
    assert BaselinePredictor("last").predict(origin) == 20
    assert BaselinePredictor("mean20").predict(origin) == 10.5
    assert BaselinePredictor("median20").predict(origin) == 10.5
    assert BaselinePredictor("seasonal_median").predict(origin) == 10.5
    assert BaselinePredictor("ewma010").predict(origin) == pytest.approx(12.2157665459)
    assert set(make_models()) == {
        "last", "mean20", "median20", "ewma010", "seasonal_median",
        "prophet_001_off", "prophet_005_off", "prophet_001_dw2", "prophet_005_dw2",
    }


def test_ewma_retains_contiguous_history_older_than_20_labels() -> None:
    origin = _ledger(2).origins[-1]
    segment = tuple(replace(label, value=10.0 if i == 0 else 0.0)
                    for i, label in enumerate(origin.training))
    assert len(segment) == 21
    assert BaselinePredictor("ewma010").predict(replace(origin, recent_segment=segment)) == pytest.approx(10 * 0.9**20)


class ConstantPredictor:
    def __init__(self, value: float):
        self.value = value

    def predict(self, origin: Origin) -> float:
        return self.value


def test_development_calibrates_all_models_on_the_common_scored_origins() -> None:
    ledger = _ledger(2)
    opened = ledger.origins[0].target.open_at

    class FailOnFirst:
        def predict(self, origin):
            if origin.target.open_at == opened:
                raise TimeoutError
            return 7.0

    outcomes = {**ledger.outcomes, opened: replace(ledger.outcomes[opened], value=100.0)}
    result = develop(replace(ledger, outcomes=outcomes), {"last": ConstantPredictor(5), "prophet_001_off": FailOnFirst()})

    assert result.paired_count == 1
    assert result.calibration_quantiles["last"] == (3.0, 3.0)
    assert len(result.rows) == 4


def test_selects_only_in_development_and_freezes() -> None:
    ledger = _ledger()
    models = {name: ConstantPredictor(value) for name, value in {
        "last": 5, "mean20": 4, "median20": 3, "ewma010": 2,
        "seasonal_median": 1, "prophet_001_off": 8, "prophet_005_off": 8,
        "prophet_001_dw2": 9, "prophet_005_dw2": 10,
    }.items()}
    frozen = develop(ledger, models)
    assert frozen.selected_prophet == "prophet_001_off"
    assert frozen.champion_baseline == "last"
    assert frozen.calibration_quantiles["last"] == (3.0, 3.0)
    before = evaluate(_ledger(4, phase="holdout"), frozen, models)
    changed = _ledger(4, phase="holdout")
    changed_outcomes = dict(changed.outcomes)
    changed_outcomes[changed.origins[-1].target.open_at] = Label(
        changed.origins[-1].target, changed.origins[-1].target.close_at, 99999.0)
    after = evaluate(OriginLedger(changed.origins, changed_outcomes, ()), frozen, models)
    assert frozen.selected_prophet == "prophet_001_off"
    assert frozen.calibration_quantiles == develop(ledger, models).calibration_quantiles
    assert [(row.model, row.point) for row in before.rows] == [(row.model, row.point) for row in after.rows]


def test_failure_and_missing_truth_are_retained() -> None:
    class TimeoutPredictor:
        def predict(self, origin: Origin) -> float:
            raise TimeoutError("fit timed out")

    ledger = _ledger(2)
    outcomes = dict(ledger.outcomes)
    outcomes[ledger.origins[-1].target.open_at] = None
    frozen = develop(ledger, {"prophet_001_off": ConstantPredictor(1), "last": ConstantPredictor(1)})
    result = evaluate(OriginLedger(ledger.origins, outcomes, ()), frozen,
                      {"prophet_001_off": TimeoutPredictor(), "last": ConstantPredictor(1)})
    failures = [row for row in result.rows if row.model == "prophet_001_off"]
    assert len(failures) == 2
    assert failures[0].status == "timeout"
    assert failures[-1].actual is None


def test_calibration_residuals_and_floor() -> None:
    assert empirical_residual_quantiles([-2.0, 0.0, 2.0]) == (-1.6, 1.6)
    model = BaselinePredictor("last")
    assert model.interval(1.0, (-1.6, 1.6)) == (0.0, 2.6)


def test_truth_is_read_only_after_prediction_attempts() -> None:
    attempted: list[str] = []

    class GuardedOutcomes(dict):
        def get(self, key, default=None):
            assert attempted, "outcome was accessed before the prediction"
            return super().get(key, default)

    class TrackingPredictor:
        def predict(self, origin: Origin) -> float:
            attempted.append(origin.target.open_at.isoformat())
            return 8.0

    source = _ledger(1)
    guarded = OriginLedger(source.origins, GuardedOutcomes(source.outcomes), ())
    develop(guarded, {"prophet_001_off": TrackingPredictor(), "last": TrackingPredictor()})


def test_future_frame_contains_only_one_utc_target(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    class Completed:
        returncode = 0
        stdout = '{"point": 2.5}'
        stderr = ""

    def fake_run(args, *, input, capture_output, text, timeout, check):
        captured["request"] = json.loads(input)
        captured["args"] = args
        captured["timeout"] = timeout
        return Completed()

    monkeypatch.setattr("services.research.prophet_h4.models.subprocess.run", fake_run)
    origin = _ledger(1).origins[0]
    predictor = ProphetPredictor(changepoint_prior_scale=0.01, daily_weekly=False)
    assert predictor.predict(origin) == 2.5
    request = captured["request"]
    assert set(request) == {"train", "target_ds", "changepoint_prior_scale", "daily_weekly", "seed"}
    assert set(request["train"][0]) == {"ds", "y"}
    assert request["target_ds"] == origin.target.close_at.astimezone(UTC).replace(tzinfo=None).isoformat()
    assert captured["timeout"] == 60
    assert predictor.fit_audit[-1]["training_rows"] == len(origin.training)
    assert predictor.fit_audit[-1]["max_available_at"] == max(
        label.available_at for label in origin.training).isoformat()
    assert len(predictor.fit_audit[-1]["training_sha256"]) == 64


def test_real_prophet_smoke() -> None:
    pytest.importorskip("prophet")
    origin = _ledger(1).origins[0]
    prediction = ProphetPredictor(changepoint_prior_scale=0.01, daily_weekly=False).predict(origin)
    assert prediction >= 0.0
