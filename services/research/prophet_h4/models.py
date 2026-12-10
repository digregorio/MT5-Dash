"""Baseline and isolated Prophet predictors for research-only data."""

from __future__ import annotations

import hashlib
import json
import math
import statistics
import subprocess
import sys
from datetime import timezone
from typing import Protocol

from .series import Origin


class Predictor(Protocol):
    def predict(self, origin: Origin) -> float: ...


class BaselinePredictor:
    def __init__(self, name: str):
        self.name = name

    def predict(self, origin: Origin) -> float:
        values = [label.value for label in origin.recent_segment[-20:]]
        if len(values) < 20:
            raise ValueError("baseline requires 20 contiguous known labels")
        if self.name == "last":
            return values[-1]
        if self.name == "mean20":
            return statistics.fmean(values)
        if self.name == "median20":
            return statistics.median(values)
        if self.name == "ewma010":
            value = origin.recent_segment[0].value
            for label in origin.recent_segment[1:]:
                value = 0.10 * label.value + 0.90 * value
            return value
        if self.name == "seasonal_median":
            weekday = origin.target.open_at.astimezone(timezone.utc).weekday()
            time_slot = (origin.target.open_at.hour, origin.target.open_at.minute)
            lower = origin.as_of.timestamp() - 84 * 24 * 60 * 60
            seasonal = [label.value for label in origin.training
                        if label.target.open_at.timestamp() >= lower
                        and label.target.open_at.astimezone(timezone.utc).weekday() == weekday
                        and (label.target.open_at.hour, label.target.open_at.minute) == time_slot]
            return statistics.median(seasonal) if len(seasonal) >= 4 else statistics.median(values)
        raise ValueError(f"unknown baseline: {self.name}")

    @staticmethod
    def interval(point: float, quantiles: tuple[float, float]) -> tuple[float, float]:
        lo = max(0.0, point + quantiles[0])
        hi = max(0.0, point + quantiles[1])
        return lo, max(lo, hi)


_WORKER = r"""
import json, sys
request = json.load(sys.stdin)
try:
    import socket
    def _deny_network(*args, **kwargs):
        raise RuntimeError('network access disabled in research fit')
    socket.create_connection = _deny_network
    socket.socket.connect = _deny_network
    socket.socket.connect_ex = _deny_network
    import numpy as np
    import pandas as pd
    from prophet import Prophet
    np.random.seed(int(request['seed']))
    model = Prophet(growth='linear', n_changepoints=15, changepoint_range=0.8,
                    changepoint_prior_scale=float(request['changepoint_prior_scale']),
                    mcmc_samples=0, uncertainty_samples=0,
                    yearly_seasonality=False, weekly_seasonality=False,
                    daily_seasonality=False)
    if request['daily_weekly']:
        model.add_seasonality(name='daily_explicit', period=1, fourier_order=2)
        model.add_seasonality(name='weekly_explicit', period=7, fourier_order=2)
    model.fit(pd.DataFrame(request['train']))
    forecast = model.predict(pd.DataFrame({'ds': [request['target_ds']]}))
    point = float(forecast['yhat'].iloc[0])
    print(json.dumps({'point': point}))
except Exception as exc:
    print(json.dumps({'error': type(exc).__name__ + ': ' + str(exc)}))
    sys.exit(3)
"""


class ProphetPredictor:
    def __init__(self, *, changepoint_prior_scale: float, daily_weekly: bool):
        self.changepoint_prior_scale = changepoint_prior_scale
        self.daily_weekly = daily_weekly
        self.fit_audit: list[dict[str, object]] = []

    def predict(self, origin: Origin) -> float:
        training = [{"ds": label.target.close_at.astimezone(timezone.utc).replace(tzinfo=None).isoformat(),
                     "y": label.value}
                    for label in origin.training]
        encoded = json.dumps(training, sort_keys=True, separators=(",", ":")).encode("utf-8")
        request = {
            "train": training,
            "target_ds": origin.target.close_at.astimezone(timezone.utc).replace(tzinfo=None).isoformat(),
            "changepoint_prior_scale": self.changepoint_prior_scale,
            "daily_weekly": self.daily_weekly,
            "seed": 20261205,
        }
        self.fit_audit.append({"as_of": origin.as_of.isoformat(), "training_rows": len(training),
                               "max_available_at": max((label.available_at for label in origin.training),
                                                       default=None).isoformat() if origin.training else None,
                               "training_sha256": hashlib.sha256(encoded).hexdigest()})
        completed = subprocess.run(
            [sys.executable, "-c", _WORKER], input=json.dumps(request),
            capture_output=True, text=True, timeout=60, check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError(completed.stderr.strip() or completed.stdout.strip() or "Prophet fit failed")
        try:
            result = json.loads(completed.stdout)
            point = float(result["point"])
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            raise RuntimeError("Prophet subprocess returned an invalid forecast") from exc
        if not math.isfinite(point):
            raise ValueError("Prophet returned a non-finite forecast")
        return max(0.0, point)


def make_models() -> dict[str, Predictor]:
    models: dict[str, Predictor] = {
        name: BaselinePredictor(name)
        for name in ("last", "mean20", "median20", "ewma010", "seasonal_median")
    }
    for prior, prior_name in ((0.01, "001"), (0.05, "005")):
        models[f"prophet_{prior_name}_off"] = ProphetPredictor(
            changepoint_prior_scale=prior, daily_weekly=False)
        models[f"prophet_{prior_name}_dw2"] = ProphetPredictor(
            changepoint_prior_scale=prior, daily_weekly=True)
    return models
