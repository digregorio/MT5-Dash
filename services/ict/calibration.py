"""Calibrated probability that an idea reaches its liquidity target before its stop.

Model: logistic regression in numpy (no new dependency) around a random-walk prior. A
price that wanders without edge reaches a target ``RR`` risk units away before the stop with
probability ``1 / (1 + RR)``; the model starts from that prior (as a fixed offset,
``logit p = -log RR``) and learns, with strong L2 shrinkage, how the features frozen at
detection (``setup["features"]``) move it. Measured on the replay of 24/10/2026: the prior
alone already beats the constant base rate by 6.8% of Brier score out of sample, and all the
ICT features together add less than one point on top of it.

Validation is walk-forward: ideas ordered by detection time, every fold predicted by a model
trained only on earlier ideas.

* ``ship`` - the probabilities beat the base rate out of sample (Brier skill >= ``min_skill``
  with enough data). Ideas then show the model's probability; otherwise the empirical rate of
  their group (timeframe x tier) with a Wilson interval.
* ``gate_ready`` - the model also ranks: out of sample, the top fifth by predicted expected R
  earned a positive mean R, ``min_lift`` above the average idea. Only then may the expected R
  decide notifications; until then the tier does.

Labels: ``kind="limit"`` uses the shadow limit trade at the proximal edge (measurable on the
whole replay history); ``kind="m5"`` uses the M5-confirmed trade. Timeouts are excluded from
the classification; they count in the expectancy reported next to it.
"""
from __future__ import annotations

import math
import warnings
from datetime import datetime, timezone
from typing import Any, Iterable, Optional

import numpy as np

from services.ict.ideas import TRADE_STATES, wilson
from services.ict import costs

MODEL_VERSION = 2
ECONOMIC_EVIDENCE_VERSION = 1
NUMERIC = ["score", "rr", "log_rr", "nearest_liquidity_r", "targets_before", "bars_sweep_to_mss", "sweep_wick_atr", "raid_bars",
           "disp_atr", "disp_close_frac", "volume_ratio", "zone_height_atr", "fvg_size_atr", "zone_retracement", "atr_ratio",
           "target_progress", "distance_atr", "hour_sin", "hour_cos"]
FLAGS = ["disp", "disp_fvg", "in_ote", "htf_bias", "ef_aligned", "ef_against", "killzone", "news", "confluent"]
CATEGORIES = {
    "timeframe": ["M15", "H1", "H4"],
    "direction": ["long", "short"],
    "zone_kind": ["OB", "FVG", "BREAKER"],
    "pool_class": ["htf", "session", "equal", "external"],
    "mss_type": ["BOS", "CHOCH"],
    "target_class": ["htf", "session", "equal", "external"],
}
FEATURE_NAMES = NUMERIC + FLAGS + [f"{key}={value}" for key, values in CATEGORIES.items() for value in values]
# The prior already carries the distance to the target; the learnt part sees everything else.
MODEL_FEATURES = [name for name in FEATURE_NAMES if name not in ("rr", "log_rr")]
_MODEL_INDEX = [FEATURE_NAMES.index(name) for name in MODEL_FEATURES]
LABEL_KEYS = {"limit": ("limit_outcome", "limit_r", "limit_trade"), "m5": ("outcome", "result_r", "trade")}


def _num(value: Any) -> Optional[float]:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def tier_of(score: Any) -> str:
    s = _num(score) or 0
    return "A+" if s >= 80 else "A" if s >= 70 else "watch" if s >= 55 else "low"


def rr_of(idea: dict[str, Any], kind: str = "m5") -> Optional[float]:
    """Payoff distance for this arm and stage, shared by labels, prior and E[R].

    Planned distance is only meaningful before the arm trades. Once confirmed
    or resolved, missing/invalid arm RR must not fall back to planned RR.
    """
    outcome_key, _, trade_key = LABEL_KEYS[kind]
    trade = idea.get(trade_key) or {}
    confirmation = (idea.get("confirmation") or {}) if kind == "m5" else {}
    if "rr" in trade:
        value = trade["rr"]
    elif "rr" in confirmation:
        value = confirmation["rr"]
    elif (idea.get(outcome_key) in TRADE_STATES
          or (kind == "m5" and idea.get("state") in {"confirmada", "descartada"})):
        return None
    else:
        value = (idea.get("features") or {}).get("rr")
    rr = _num(value)
    return rr if rr and rr > 0 else None


def feature_vector(idea: dict[str, Any]) -> list[Optional[float]]:
    """Fixed-order raw features (None = missing, imputed with the training mean).

    P1-10: ``confluent`` flag removed from the vector — confluences may be
    attached after detection, leaking future information into training.
    Detection-time features only.
    """
    f = dict(idea.get("features") or {})
    rr = _num(f.get("rr"))
    hour = _num(f.get("hour_ny"))
    raw: dict[str, Optional[float]] = {name: _num(f.get(name)) for name in NUMERIC}
    raw["score"] = _num(idea.get("score"))
    raw["log_rr"] = math.log(rr) if rr and rr > 0 else None
    raw["hour_sin"] = math.sin(2 * math.pi * hour / 24) if hour is not None else None
    raw["hour_cos"] = math.cos(2 * math.pi * hour / 24) if hour is not None else None
    flags = {
        "disp": bool(f.get("disp")), "disp_fvg": bool(f.get("disp_fvg")), "in_ote": bool(f.get("in_ote")),
        "htf_bias": f.get("htf_bias_source") == "htf", "ef_aligned": f.get("edgefinder") == "aligned",
        "ef_against": f.get("edgefinder") == "against", "killzone": bool(f.get("killzone_at_mss")),
        "news": f.get("news_minutes") is not None, "confluent": False,  # P1-10: detection-time only
    }
    values: list[Optional[float]] = [raw[name] for name in NUMERIC] + [1.0 if flags[name] else 0.0 for name in FLAGS]
    source = {**f, "timeframe": idea.get("timeframe") or f.get("timeframe"), "direction": idea.get("direction") or f.get("direction")}
    for key, options in CATEGORIES.items():
        current = str(source.get(key) or "")
        values.extend(1.0 if current == option else 0.0 for option in options)
    return values


def model_vector(idea: dict[str, Any]) -> list[Optional[float]]:
    full = feature_vector(idea)
    return [full[k] for k in _MODEL_INDEX]


def prior_logit(rr: Optional[float]) -> float:
    """logit(1 / (1 + RR)) = -log(RR): the random-walk chance of the target before the stop."""
    return -math.log(rr) if rr and rr > 0 else 0.0


def _time(value: Any) -> Optional[datetime]:
    """Normalize ISO times; legacy naive timestamps share the dataset's UTC basis."""
    try:
        dt = datetime.fromisoformat(str(value))
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def label_available_before(idea: dict[str, Any], kind: str, cut: Any) -> bool:
    """Fail closed unless detection AND this arm's resolution precede the cut.

    ``resolved_at`` belongs to M5, never to the shadow limit trade. Unknown
    resolution times cannot establish what a historical model knew.
    """
    limit = idea.get("limit_trade")
    resolved = limit.get("at") if kind == "limit" and isinstance(limit, dict) else None
    if kind == "m5":
        resolved = idea.get("resolved_at")
    detected_at, resolved_at, before = _time(idea.get("detected_at")), _time(resolved), _time(cut)
    return bool(detected_at is not None and resolved_at is not None and before is not None
                and detected_at <= resolved_at < before and detected_at < before)


def labelled(ideas: Iterable[dict[str, Any]], kind: str = "limit", *, purge_before: Optional[str] = None) -> list[tuple[dict[str, Any], int]]:
    """Resolved rows for training; optionally purge labels resolved after the cut.

    P1-10: walk-forward must not train on labels that resolve in the test
    window. ``purge_before`` requires a known earlier resolution from this
    arm: ``resolved_at`` for M5, ``limit_trade.at`` for limit.
    """
    outcome_key = LABEL_KEYS[kind][0]
    rows = [(i, 1 if i.get(outcome_key) == "alvo" else 0) for i in ideas if i.get(outcome_key) in {"alvo", "stop"} and rr_of(i, kind)
            and (purge_before is None or label_available_before(i, kind, purge_before))]
    rows.sort(key=lambda item: _time(item[0].get("detected_at")) or datetime.min.replace(tzinfo=timezone.utc))
    return rows


# ------------------------------------------------------------------- model
def _design(rows: list[list[Optional[float]]], mean: Optional[np.ndarray] = None, std: Optional[np.ndarray] = None):
    x = np.array([[np.nan if v is None else v for v in row] for row in rows], dtype=float)
    if mean is None:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)     # an all-missing column has no mean
            mean = np.nanmean(x, axis=0)
        mean = np.where(np.isnan(mean), 0.0, mean)
    x = np.where(np.isnan(x), mean, x)
    if std is None:
        std = x.std(axis=0)
        std = np.where(std < 1e-9, 1.0, std)
    return (x - mean) / std, mean, std


def fit_logistic(x: np.ndarray, y: np.ndarray, l2: float = 1.0, iterations: int = 60,
                 offset: Optional[np.ndarray] = None) -> tuple[np.ndarray, float]:
    """Newton-Raphson with an L2 penalty on the coefficients (not the intercept) and an optional fixed offset."""
    n, d = x.shape
    off = np.zeros(n) if offset is None else np.asarray(offset, dtype=float)
    xb = np.hstack([np.ones((n, 1)), x])
    w = np.zeros(d + 1)
    if offset is None:
        prior = min(max(y.mean(), 1e-3), 1 - 1e-3) if n else 0.5
        w[0] = math.log(prior / (1 - prior))
    penalty = np.eye(d + 1) * l2
    penalty[0, 0] = 0.0
    for _ in range(iterations):
        p = 1 / (1 + np.exp(-np.clip(xb @ w + off, -30, 30)))
        grad = xb.T @ (p - y) + penalty @ w
        hess = (xb * (p * (1 - p))[:, None]).T @ xb + penalty
        try:
            step = np.linalg.solve(hess, grad)
        except np.linalg.LinAlgError:
            step = np.linalg.lstsq(hess, grad, rcond=None)[0]
        w -= step
        if np.max(np.abs(step)) < 1e-8:
            break
    return w[1:], float(w[0])


def _predict(x: np.ndarray, coef: np.ndarray, intercept: float, offset: Optional[np.ndarray] = None) -> np.ndarray:
    off = 0.0 if offset is None else np.asarray(offset, dtype=float)
    return 1 / (1 + np.exp(-np.clip(x @ coef + intercept + off, -30, 30)))


def _brier(p: np.ndarray, y: np.ndarray) -> float:
    return float(np.mean((p - y) ** 2)) if len(y) else float("nan")


def _logloss(p: np.ndarray, y: np.ndarray) -> float:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p))) if len(y) else float("nan")


def reliability(p: np.ndarray, y: np.ndarray, bins: int = 10) -> list[dict[str, Any]]:
    out = []
    edges = np.linspace(0, 1, bins + 1)
    for b in range(bins):
        mask = (p >= edges[b]) & ((p < edges[b + 1]) if b < bins - 1 else (p <= edges[b + 1]))
        n = int(mask.sum())
        if not n:
            continue
        k = int(y[mask].sum())
        ci = wilson(k, n)
        out.append({"lo": round(float(edges[b]), 2), "hi": round(float(edges[b + 1]), 2), "n": n, "predicted": round(float(p[mask].mean()), 4),
                    "observed": round(k / n, 4), "ci95": [round(ci[0], 4), round(ci[1], 4)] if ci else None})
    return out


def group_stats(ideas: Iterable[dict[str, Any]], kind: str = "limit") -> dict[str, dict[str, Any]]:
    """Empirical target-before-stop rate per timeframe x tier, per tier, per timeframe and overall."""
    outcome_key, r_key, trade_key = LABEL_KEYS[kind]
    buckets: dict[str, list[dict[str, Any]]] = {}
    for idea in ideas:
        if idea.get(outcome_key) not in TRADE_STATES:
            continue
        tier, tf = tier_of(idea.get("score")), idea.get("timeframe") or "?"
        for key in (f"{tf}|{tier}", f"*|{tier}", f"{tf}|*", "*|*"):
            buckets.setdefault(key, []).append(idea)
    out = {}
    for key, items in buckets.items():
        decided = [i for i in items if i.get(outcome_key) in {"alvo", "stop"}]
        wins = sum(1 for i in decided if i[outcome_key] == "alvo")
        ci = wilson(wins, len(decided))
        rs = [r for i in items if (r := _num(i.get(r_key))) is not None]
        rr = [r for i in decided if (r := rr_of(i, kind)) is not None]
        out[key] = {"n": len(decided), "wins": wins, "rate": round(wins / len(decided), 4) if decided else None,
                    "ci95": [round(ci[0], 4), round(ci[1], 4)] if ci else None, "exp_r": round(sum(rs) / len(rs), 3) if rs else None,
                    "avg_rr": round(sum(rr) / len(rr), 2) if rr else None, "timeouts": sum(1 for i in items if i.get(outcome_key) == "tempo")}
    return out


def train(ideas: list[dict[str, Any]], *, kind: str = "limit", l2: float = 300.0, folds: int = 5, min_train: int = 150,
          min_samples: int = 300, min_skill: float = 0.02, min_lift: float = 0.15) -> dict[str, Any]:
    """Walk-forward validated model plus group statistics. Never raises on small data."""
    rows = labelled(ideas, kind)
    groups = group_stats(ideas, kind)
    model: dict[str, Any] = {"model_version": MODEL_VERSION, "kind": kind, "trained_at": datetime.now().isoformat(timespec="seconds"),
                             "features": MODEL_FEATURES, "prior": "1/(1+RR)", "n": len(rows), "groups": groups, "ship": False,
                             "gate_ready": False, "validation": None, "reason": None}
    if len(rows) < max(min_train + 20, 60):
        model["reason"] = f"poucos dados: {len(rows)} ideias resolvidas (mínimo {min_samples})"
        return model
    raw = [model_vector(i) for i, _ in rows]
    y = np.array([label for _, label in rows], dtype=float)
    rr = np.array([rr_of(i, kind) for i, _ in rows], dtype=float)
    offset = -np.log(rr)
    # Classification labels may exist without an observed payoff. Never turn
    # those labels into synthetic economic evidence (nor borrow the other arm).
    r_key = LABEL_KEYS[kind][1]
    realized_vals = []
    for (idea, label) in rows:
        realized_r = _num(idea.get(r_key))
        realized_vals.append(realized_r if realized_r is not None else np.nan)
    realized = np.array(realized_vals, dtype=float)
    n = len(rows)
    bounds = [int(n * k / folds) for k in range(folds + 1)]
    preds, truth, base_preds, prior_preds, gains, oos_rr, fold_report = [], [], [], [], [], [], []
    for k in range(1, folds):
        train_end, test_end = bounds[k], bounds[k + 1]
        if train_end < min_train or test_end <= train_end:
            continue
        # P1-10: purge train labels resolved inside the test window.
        test_start_at = rows[train_end][0].get("detected_at")
        keep_train = [j for j in range(train_end) if label_available_before(rows[j][0], kind, test_start_at)]
        if len(keep_train) < min_train:
            continue
        raw_train = [raw[j] for j in keep_train]
        y_train = y[keep_train]
        offset_train = offset[keep_train]
        x_train, mean, std = _design(raw_train)
        x_test, _, _ = _design(raw[train_end:test_end], mean, std)
        coef, intercept = fit_logistic(x_train, y_train, l2, offset=offset_train)
        p = _predict(x_test, coef, intercept, offset[train_end:test_end])
        base = np.full(len(p), y_train.mean())
        yt = y[train_end:test_end]
        preds.append(p); truth.append(yt); base_preds.append(base); prior_preds.append(1 / (1 + rr[train_end:test_end]))
        gains.append(realized[train_end:test_end])
        oos_rr.append(rr[train_end:test_end])
        fold_report.append({"train": len(keep_train), "test": len(yt), "brier": round(_brier(p, yt), 4), "brier_base": round(_brier(base, yt), 4),
                            "from": str(rows[train_end][0].get("detected_at")), "to": str(rows[test_end - 1][0].get("detected_at"))})
    if not preds:
        model["reason"] = "dados insuficientes para validação walk-forward"
        return model
    p_all, y_all, b_all, q_all, g_all = (np.concatenate(v) for v in (preds, truth, base_preds, prior_preds, gains))
    rr_all = np.concatenate(oos_rr)
    brier, brier_base, brier_prior = _brier(p_all, y_all), _brier(b_all, y_all), _brier(q_all, y_all)
    skill = 1 - brier / brier_base if brier_base > 0 else 0.0
    exp_r = p_all * rr_all - (1 - p_all)
    top = exp_r >= np.quantile(exp_r, 0.8)
    observed = np.isfinite(g_all)
    top_observed = top & observed
    observed_n, top_observed_n = int(observed.sum()), int(top_observed.sum())
    top_r = float(g_all[top_observed].mean()) if top_observed_n else None
    mean_r = float(g_all[observed].mean()) if observed_n else None
    cost = costs.cost_r()
    top_net_r = top_r - cost if top_r is not None else None
    mean_net_r = mean_r - cost if mean_r is not None else None
    economic_sample_ready = observed_n >= min_samples and top_observed_n >= math.ceil(min_samples / 5)
    x_full, mean, std = _design(raw)
    coef, intercept = fit_logistic(x_full, y, l2, offset=offset)
    contributions = sorted(zip(MODEL_FEATURES, coef.tolist()), key=lambda item: abs(item[1]), reverse=True)
    model.update({
        "mean": mean.tolist(), "std": std.tolist(), "coef": coef.tolist(), "intercept": intercept, "l2": l2,
        "base_rate": round(float(y.mean()), 4),
        "validation": {"oos_n": int(len(y_all)), "brier": round(brier, 4), "brier_base": round(brier_base, 4), "brier_prior": round(brier_prior, 4),
                       "skill": round(skill, 4), "skill_prior_only": round(1 - brier_prior / brier_base, 4) if brier_base > 0 else None,
                       "logloss": round(_logloss(p_all, y_all), 4), "logloss_base": round(_logloss(b_all, y_all), 4),
                       "economic_evidence_version": ECONOMIC_EVIDENCE_VERSION,
                       "observed_r_n": observed_n, "top_fifth_observed_r_n": top_observed_n,
                       "min_observed_r": min_samples, "min_top_fifth_observed_r": math.ceil(min_samples / 5),
                       "mean_r": round(mean_r, 3) if mean_r is not None else None,
                       "top_fifth_r": round(top_r, 3) if top_r is not None else None, "top_fifth_n": int(top.sum()),
                       "cost_r": cost, "mean_net_r": round(mean_net_r, 3) if mean_net_r is not None else None,
                       "top_fifth_net_r": round(top_net_r, 3) if top_net_r is not None else None,
                       "folds": fold_report, "reliability": reliability(p_all, y_all)},
        "top_features": [{"feature": name, "weight": round(w, 3)} for name, w in contributions[:12]],
    })
    model["ship"] = bool(n >= min_samples and skill >= min_skill)
    model["gate_ready"] = bool(model["ship"] and economic_sample_ready
                               and top_net_r is not None and mean_net_r is not None
                               and top_net_r > 0 and top_net_r - mean_net_r >= min_lift)
    if not model["ship"]:
        model["reason"] = (f"sem vantagem fora da amostra (skill de Brier {skill:+.3f}, mínimo {min_skill:+.2f})" if n >= min_samples
                           else f"poucos dados: {n} ideias resolvidas (mínimo {min_samples})")
    elif not economic_sample_ready:
        model["reason"] = (f"probabilidade calibrada, mas poucos R observados fora da amostra: {observed_n}/{min_samples} "
                           f"(melhor quinto {top_observed_n}/{math.ceil(min_samples / 5)}); a notificação segue o tier")
    elif not model["gate_ready"]:
        model["reason"] = (f"probabilidade calibrada, mas o melhor quinto por E[R] líquido ainda rende {top_net_r:+.2f}R fora da amostra "
                           f"(média líquida {mean_net_r:+.2f}R); a notificação segue o tier")
    return model


def _group_for(model: dict[str, Any], idea: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    groups = model.get("groups") or {}
    tier, tf = tier_of(idea.get("score")), idea.get("timeframe") or "?"
    for key in (f"{tf}|{tier}", f"*|{tier}", "*|*"):
        stats = groups.get(key)
        if stats and stats.get("n", 0) >= 30:
            return key, stats
    return "*|*", groups.get("*|*") or {}


def _economic_evidence_ready(model: dict[str, Any]) -> bool:
    """Fail closed on legacy/incomplete checkpoints, without hiding probabilities.

    A persisted gate flag predating observed-R validation is not evidence. The
    version attests the training contract; counts must still satisfy its saved
    minima and the stored economic measurements must be finite.
    """
    validation = model.get("validation")
    if not isinstance(validation, dict) or validation.get("economic_evidence_version") != ECONOMIC_EVIDENCE_VERSION:
        return False
    counts = [validation.get(key) for key in ("oos_n", "observed_r_n", "top_fifth_n",
              "top_fifth_observed_r_n", "min_observed_r", "min_top_fifth_observed_r")]
    if any(type(value) is not int or value <= 0 for value in counts):
        return False
    oos_n, observed_n, top_n, top_observed_n, minimum, top_minimum = counts
    if not (minimum <= observed_n <= oos_n and math.ceil(minimum / 5) <= top_minimum <= top_observed_n
            and top_observed_n <= min(top_n, observed_n) and top_n <= oos_n):
        return False
    values = [_num(validation.get(key)) for key in ("mean_r", "top_fifth_r", "cost_r", "mean_net_r", "top_fifth_net_r")]
    if any(value is None for value in values):
        return False
    _, _, cost, mean_net, top_net = values
    return bool(cost >= 0 and top_net > 0 and top_net >= mean_net)


def predict(model: Optional[dict[str, Any]], idea: dict[str, Any]) -> Optional[dict[str, Any]]:
    """Probability of target before stop, with what it rests on. None without any history."""
    if not model:
        return None
    rr = rr_of(idea, model.get("kind") or "m5")
    key, stats = _group_for(model, idea)
    out: dict[str, Any] = {"kind": model.get("kind"), "trained_at": model.get("trained_at"), "group": key,
                           "group_rate": stats.get("rate"), "group_n": stats.get("n"), "group_ci95": stats.get("ci95"),
                           "group_exp_r": stats.get("exp_r"),
                           "gate_ready": bool(model.get("gate_ready") and rr and _economic_evidence_ready(model))}
    if model.get("ship") and model.get("coef") and len(model["coef"]) == len(MODEL_FEATURES) and rr:
        x, _, _ = _design([model_vector(idea)], np.array(model["mean"]), np.array(model["std"]))
        p = float(_predict(x, np.array(model["coef"]), float(model["intercept"]), np.array([prior_logit(rr)]))[0])
        bins = (model.get("validation") or {}).get("reliability") or []
        bin_ = next((b for b in bins if b["lo"] <= p <= b["hi"]), None)
        # R-4 FIX: source "model" only when gate_ready; otherwise "model_unranked"
        # so the UI shows calibrated probability but doesn't imply ranking eligibility.
        source = "model" if out["gate_ready"] else "model_unranked"
        out.update({"p": round(p, 4), "source": source, "prior": round(1 / (1 + rr), 4), "bin_observed": bin_ and bin_["observed"],
                    "bin_n": bin_ and bin_["n"], "bin_ci95": bin_ and bin_["ci95"], "skill": (model.get("validation") or {}).get("skill")})
    elif stats.get("rate") is not None:
        out.update({"p": stats["rate"], "source": "group", "ci95": stats.get("ci95"), "n": stats.get("n")})
    else:
        return None
    if rr:
        out["rr"] = round(rr, 2)
        out["exp_r"] = round(out["p"] * rr - (1 - out["p"]), 3)
        out["cost_r"] = costs.cost_r()
        out["exp_r_net"] = round(out["exp_r"] - out["cost_r"], 3)
    return out


def best_model(models: dict[str, Optional[dict[str, Any]]]) -> Optional[dict[str, Any]]:
    """Prefer the M5-confirmed model once it ships; otherwise the limit-entry model."""
    m5, limit = models.get("m5"), models.get("limit")
    if m5 and m5.get("ship"):
        return m5
    return limit or m5
