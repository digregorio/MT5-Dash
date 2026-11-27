"""Kalman SuperTrend Sentinel — Python port of the Pine v5.3.2 indicator.

Pure functions only (no MT5, no I/O). Bars are dicts with at least
``time``/``open``/``high``/``low``/``close`` (same convention as
``services.dema_supertrend_indicators``). Every output array is aligned
with the input bars, so the API can serve any window and tests can
assert on synthetic bars.

Fidelity notes (Pine -> Python):
* ``source`` defaults to ``close``; ``hl2`` / ``ohlc4`` supported.
* Bar variance: robust EMAs of squared one-bar changes, clipped at
  ``outlier_sigma**2 * fast_var``, seeded by median/0.455 of the first
  10 squared changes (CHI2_MEDIAN). Same order as Pine: variance update
  happens before the Kalman update on the same bar.
* Kalman state ``[level, slope]`` with symmetric 2x2 covariance ``P``;
  ``Q/R = alpha**4/4`` where ``alpha = 2/(smooth_len+1)`` (EMA-equivalent
  steady-state gain). Spike down-weighting ``sigma/|z|`` and level-shift
  state machine (retrace 0.5, slope-reset share 0.25) match Pine exactly.
* SuperTrend: ratcheting bands around the Kalman level, ``band * sigma``
  wide, flip on a close beyond the active band (optionally held on spike
  bars). The inactive band always tracks the raw band.
* Volatility / market regimes with Pine hysteresis constants, score
  (Eff 0-40 + Vol 0-30 + Thrust 0-30), SL/TP1-3 trade engine with
  BE-after-TP1, optional SuperTrend trailing stop, reversal exits and
  TP-priority on intrabar conflicts.
* Visual-only Pine features (dashboard table, forecast cone drawing,
  line/label objects, alerts) are intentionally not ported; only their
  numeric outputs (forecast centre/sigma, edge deviation) are exposed.

Conventions match the DEMA module: ``ready`` is False during warmup and
``signal_series`` returns one dict per bar plus a ``latest_signal``
convenience wrapper.
"""
from __future__ import annotations

import math
import statistics as _statistics
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Union

# --- Pine constants (fixed by the script, not inputs) ---
CHI2_MEDIAN = 0.455
SLOPE_RESET_SHARE = 0.25
SHIFT_RETRACE = 0.5
VOL_HYST = 0.5
WICK_BUFFER_ATR = 0.25
WICK_MIN_ATR = 0.5
SCORE_EFF_MAX = 40.0
SCORE_VOL_MAX = 30.0
SCORE_VOL_NORMAL = 20.0
SCORE_VOL_EXP = 5.0
SCORE_THRUST_MAX = 30.0
ER_FULL = 0.6
THRUST_FULL = 1.5
TREND_VR_ENTER = 1.2
TREND_VR_EXIT = 1.1
CHOP_VR_EXIT_GAP = 0.1
CONE_CALIB = 1.3
PB_EXTENSION = 1.0
MIN_WARMUP_BARS = 50
SEED_BARS = 10

PRESETS: Dict[str, tuple] = {
    "Conservative": (30, 4.0),
    "Default": (20, 3.0),
    "Aggressive": (14, 2.5),
    "Scalping": (10, 2.0),
}

RISK_PRESETS: Dict[str, tuple] = {
    "Conservative": (2.5, 1.0, 2.0, 4.0),
    "Balanced": (1.5, 1.0, 2.0, 3.0),
    "Aggressive": (1.0, 1.5, 2.5, 4.0),
    "Scalping": (0.8, 0.8, 1.5, 2.0),
}


def _safe_div(num, den, fallback=0.0):
    try:
        if den == 0 or num is None or den is None:
            return fallback
        if isinstance(num, float) and math.isnan(num):
            return fallback
        if isinstance(den, float) and math.isnan(den):
            return fallback
        return num / den
    except (TypeError, ZeroDivisionError):
        return fallback


def _median(values: List[float]) -> Optional[float]:
    if not values:
        return None
    return _statistics.median(values)


def _wilder_atr(bars: List[Dict[str, Any]], length: int) -> List[Optional[float]]:
    """Wilder ATR (RMA of TR), same as ``services.dema_supertrend_indicators``."""
    from services.dema_supertrend_indicators import wilder_atr  # keep parity

    return wilder_atr(bars, length)


def _source(bars: List[Dict[str, Any]], source: str = "close") -> List[Optional[float]]:
    out: List[Optional[float]] = []
    for b in bars:
        try:
            o = float(b.get("open") or 0.0)
            h = float(b.get("high") or 0.0)
            low = float(b.get("low") or 0.0)
            c = float(b.get("close") or 0.0)
        except (TypeError, ValueError):
            out.append(None)
            continue
        if source == "hl2":
            out.append((h + low) / 2.0 if h and low else None)
        elif source == "ohlc4":
            out.append((o + h + low + c) / 4.0 if o and h and low and c else None)
        else:
            out.append(c or None)
    return out


def _resolve_preset(preset: str, smooth_len: int, band_factor: float) -> tuple:
    if preset == "Custom":
        return smooth_len, band_factor
    return PRESETS.get(preset, (20, 3.0))


def _resolve_risk(risk_preset: str, sl_mult: float, tp1: float, tp2: float, tp3: float) -> tuple:
    if risk_preset == "Custom":
        return sl_mult, tp1, tp2, tp3
    return RISK_PRESETS.get(risk_preset, (1.5, 1.0, 2.0, 3.0))


@dataclass
class KalmanPoint:
    ready: bool = False
    time: str = ""
    close: Optional[float] = None
    source: Optional[float] = None
    k_level: Optional[float] = None
    k_slope: float = 0.0
    bar_sigma: Optional[float] = None
    bar_var_fast: Optional[float] = None
    bar_var_base: Optional[float] = None
    vol_ratio: Optional[float] = None
    vol_regime: int = 0  # 1 expansion, -1 compression, 0 normal
    st_lower: Optional[float] = None
    st_upper: Optional[float] = None
    st_trail: Optional[float] = None
    trend: int = 0  # 1 / -1 / 0 (warming up)
    flipped: bool = False
    bull_flip: bool = False
    bear_flip: bool = False
    trend_score: float = 0.0
    signal_score: int = 0
    eff_pts: float = 0.0
    vol_pts: float = 0.0
    thrust_pts: float = 0.0
    var_ratio: float = 1.0
    market_regime: int = 0  # 1 trend, -1 chop, 0 mixed
    is_spike: bool = False
    is_outlier: bool = False
    is_shift: bool = False
    is_pullback_up: bool = False
    is_pullback_down: bool = False
    edge_dev: Optional[float] = None
    ev_edge_break: bool = False
    ev_exhaustion: bool = False
    forecast_center: Optional[float] = None
    forecast_sigma: Optional[float] = None
    risk_atr: Optional[float] = None


def kalman_series(
    bars: List[Dict[str, Any]],
    *,
    source: str = "close",
    preset: str = "Default",
    smooth_len: int = 21,
    band_factor: float = 2.0,
    spike_proof: bool = True,
    vol_len: int = 20,
    base_len: int = 100,
    outlier_sigma: float = 4.0,
    regime_len: int = 100,
    edge_horizon: int = 5,
    break_edge: float = 0.75,
    exh_edge: float = 1.5,
    shift_run: int = 3,
    atr_len: int = 13,
    chop_threshold: float = 0.8,
    vol_high: float = 1.3,
    vol_low: float = 0.8,
    cone_bars: int = 20,
    cone_sigma: float = 1.0,
    mintick: float = 0.0,
) -> List[KalmanPoint]:
    """Per-bar Kalman + SuperTrend state (core Pine calculation)."""
    eff_smooth, eff_band = _resolve_preset(preset, smooth_len, band_factor)
    if base_len <= vol_len:
        raise ValueError("Baseline Volatility Window must be longer than Volatility Window")
    n = len(bars)
    src = _source(bars, source)
    atr_full = _wilder_atr(bars, atr_len) if bars else []
    closes = [float(b.get("close") or 0.0) for b in bars]

    warmup = max(MIN_WARMUP_BARS, max(eff_smooth, vol_len) * 2, base_len + SEED_BARS)
    min_var = (mintick * mintick) if mintick else 1e-12
    smooth_alpha = 2.0 / (eff_smooth + 1.0)
    process_ratio = (smooth_alpha ** 4) / 4.0
    fast_alpha = 2.0 / (vol_len + 1.0)
    base_alpha = 2.0 / (base_len + 1.0)
    clip_sq = outlier_sigma * outlier_sigma
    vr_lag = max(2, int(eff_smooth / 2))
    vr_alpha = 2.0 / (regime_len + 1.0)
    vol_high_exit = 1.0 + (vol_high - 1.0) * VOL_HYST
    vol_low_exit = 1.0 - (1.0 - vol_low) * VOL_HYST
    chop_exit = chop_threshold + CHOP_VR_EXIT_GAP

    seed_sq: List[float] = []
    bar_var_fast: Optional[float] = None
    bar_var_base: Optional[float] = None
    k_level: Optional[float] = None
    k_slope = 0.0
    k_p00: Optional[float] = None
    k_p01 = 0.0
    k_p11: Optional[float] = None
    shift_side = 0
    shift_ref: Optional[float] = None
    shift_jump: Optional[float] = None
    shift_age = 0
    st_lower: Optional[float] = None
    st_upper: Optional[float] = None
    st_dir = 0
    vol_regime = 0
    vr_one: Optional[float] = None
    vr_lag_bar: Optional[float] = None
    market_regime = 0
    pb_armed = 0
    pb_extended = False
    inside_break = True
    inside_exh = True

    # History buffers for score / edge / pullback lookups.
    hist_level: List[Optional[float]] = []
    hist_slope: List[float] = []
    hist_p00: List[Optional[float]] = []
    hist_p01: List[float] = []
    hist_p11: List[Optional[float]] = []
    hist_var: List[Optional[float]] = []
    hist_trend: List[int] = []
    hist_high: List[float] = []
    hist_low: List[float] = []

    out: List[KalmanPoint] = []
    for i in range(n):
        src_i = src[i]
        prev_src = src[i - 1] if i >= 1 else None
        bar_change = (src_i - prev_src) if (src_i is not None and prev_src is not None) else None
        bar_z = 0.0
        is_spike = False
        is_outlier = False
        is_shift = False
        innovation = None
        obs_weight = 1.0

        # --- bar volatility (seeded, clipped) ---
        if bar_change is not None:
            if bar_var_fast is None:
                seed_sq.append(bar_change * bar_change)
                if len(seed_sq) >= SEED_BARS:
                    seed_var = max((_median(seed_sq[:SEED_BARS]) or 0.0) / CHI2_MEDIAN, min_var)
                    bar_var_fast = seed_var
                    bar_var_base = seed_var
            else:
                bar_z = bar_change / math.sqrt(bar_var_fast)
                is_spike = abs(bar_z) > outlier_sigma
                clipped = min(bar_change * bar_change, clip_sq * bar_var_fast)
                bar_var_fast = max((1 - fast_alpha) * bar_var_fast + fast_alpha * clipped, min_var)
                bar_var_base = max((1 - base_alpha) * bar_var_base + base_alpha * clipped, min_var) if bar_var_base is not None else bar_var_fast

        # --- Kalman predict / update ---
        if k_level is None or bar_var_fast is None:
            if src_i is not None:
                k_level = src_i
        else:
            meas_var = bar_var_fast
            if k_p00 is None:
                k_p00 = meas_var
                k_p11 = meas_var
            proc_var = meas_var * process_ratio
            pred_level = k_level + k_slope
            pred_p00 = k_p00 + 2 * k_p01 + k_p11 + proc_var / 3.0
            pred_p01 = k_p01 + k_p11 + proc_var / 2.0
            pred_p11 = k_p11 + proc_var
            if src_i is None:
                k_level, k_p00, k_p01, k_p11 = pred_level, pred_p00, pred_p01, pred_p11
            else:
                innovation = src_i - pred_level
                bar_side = 1 if (bar_change or 0) > 0 else -1
                is_reversion = (
                    is_spike and shift_side != 0 and bar_side != shift_side
                    and shift_ref is not None and shift_jump is not None
                    and abs(src_i - shift_ref) < SHIFT_RETRACE * abs(shift_jump)
                )
                if is_reversion:
                    shift_side = 0
                elif is_spike:
                    is_outlier = True
                    if shift_side != bar_side:
                        shift_side = bar_side
                        shift_ref = src_i - (bar_change or 0.0)
                    shift_jump = src_i - (shift_ref or src_i)
                    shift_age = 0
                    obs_weight = outlier_sigma / abs(bar_z) if bar_z else 1.0
                elif shift_side != 0:
                    shift_age += 1
                    frac = _safe_div((src_i - (shift_ref or src_i)), shift_jump, 1.0)
                    if frac < SHIFT_RETRACE:
                        shift_side = 0
                    elif shift_age >= shift_run:
                        is_shift = True
                        pred_p00 += innovation * innovation
                        pred_p11 += SLOPE_RESET_SHARE * innovation * innovation
                        shift_side = 0
                innov_var = pred_p00 + meas_var / obs_weight
                gain_level = _safe_div(pred_p00, innov_var, 0.0)
                gain_slope = _safe_div(pred_p01, innov_var, 0.0)
                k_level = pred_level + gain_level * innovation
                k_slope = k_slope + gain_slope * innovation
                k_p11 = pred_p11 - gain_slope * pred_p01
                k_p01 = (1 - gain_level) * pred_p01
                k_p00 = (1 - gain_level) * pred_p00

        is_warmed = i >= warmup
        bar_sigma = math.sqrt(bar_var_fast) if bar_var_fast is not None else math.sqrt(min_var)
        trend_score = _safe_div(k_slope * math.sqrt(eff_smooth), bar_sigma, 0.0)
        vol_ratio = math.sqrt(max(_safe_div(bar_var_fast, bar_var_base, 1.0), 0.0))

        # --- SuperTrend ratchet ---
        prev_dir = st_dir
        raw_lower = (k_level - eff_band * bar_sigma) if k_level is not None else None
        raw_upper = (k_level + eff_band * bar_sigma) if k_level is not None else None
        if is_warmed and k_level is not None and bar_var_fast is not None and src_i is not None:
            if st_lower is None or prev_dir != 1 or (raw_lower is not None and raw_lower > st_lower):
                st_lower = raw_lower
            if st_upper is None or prev_dir != -1 or (raw_upper is not None and raw_upper < st_upper):
                st_upper = raw_upper
            flip_held = spike_proof and is_spike
            if st_dir == 0:
                st_dir = 1 if src_i >= k_level else -1
            elif st_dir == 1 and src_i < (st_lower or 0.0) and not flip_held:
                st_dir = -1
            elif st_dir == -1 and src_i > (st_upper or 0.0) and not flip_held:
                st_dir = 1
        trend_dir = st_dir
        st_trail = st_lower if trend_dir == 1 else (st_upper if trend_dir == -1 else None)
        prev_trend = hist_trend[i - 1] if hist_trend else 0
        bull_flip = trend_dir == 1 and prev_trend == -1
        bear_flip = trend_dir == -1 and prev_trend == 1
        flipped = bool(bull_flip or bear_flip)

        # --- volatility regime ---
        if is_warmed:
            if vol_ratio > vol_high:
                vol_regime = 1
            elif vol_ratio < vol_low:
                vol_regime = -1
            elif vol_regime == 1 and vol_ratio < vol_high_exit:
                vol_regime = 0
            elif vol_regime == -1 and vol_ratio > vol_low_exit:
                vol_regime = 0

        # --- market regime (variance ratio) ---
        lag_src = src[i - vr_lag] if i >= vr_lag else None
        lag_change = (src_i - lag_src) if (src_i is not None and lag_src is not None) else None
        if bar_change is not None and lag_change is not None:
            one_sq = bar_change * bar_change
            lag_sq = (lag_change * lag_change) / vr_lag
            vr_one = one_sq if vr_one is None else (1 - vr_alpha) * vr_one + vr_alpha * one_sq
            vr_lag_bar = lag_sq if vr_lag_bar is None else (1 - vr_alpha) * vr_lag_bar + vr_alpha * lag_sq
        var_ratio = _safe_div(vr_lag_bar, vr_one, 1.0)
        if is_warmed:
            if var_ratio > TREND_VR_ENTER:
                market_regime = 1
            elif var_ratio < chop_threshold:
                market_regime = -1
            elif market_regime == 1 and var_ratio < TREND_VR_EXIT:
                market_regime = 0
            elif market_regime == -1 and var_ratio > chop_exit:
                market_regime = 0

        # --- pullback (informational, not traded) ---
        cur_high = float(bars[i].get("high") or 0.0)
        cur_low = float(bars[i].get("low") or 0.0)
        prev_high = hist_high[i - 1] if hist_high else cur_high
        prev_low = hist_low[i - 1] if hist_low else cur_low
        is_pb_up = is_pb_down = False
        if is_warmed and trend_dir != 0:
            if trend_dir != prev_trend:
                pb_armed, pb_extended = 0, False
            else:
                if k_level is not None and src_i is not None and trend_dir * (src_i - k_level) >= PB_EXTENSION * bar_sigma:
                    pb_extended = True
                if st_lower is not None and st_upper is not None and k_level is not None and src_i is not None:
                    zone = (cur_low <= k_level and src_i > st_lower) if trend_dir == 1 else (cur_high >= k_level and src_i < st_upper)
                    resume = (src_i > k_level and src_i > prev_high) if trend_dir == 1 else (src_i < k_level and src_i < prev_low)
                    if pb_extended and zone:
                        pb_armed = trend_dir
                    elif pb_armed == trend_dir and resume:
                        is_pb_up = trend_dir == 1 and market_regime != -1
                        is_pb_down = trend_dir == -1 and market_regime != -1
                        pb_armed, pb_extended = 0, False

        # --- score ---
        path_len: Optional[float] = None
        if i >= eff_smooth and src_i is not None:
            total = 0.0
            ok = True
            for j in range(i - eff_smooth + 1, i + 1):
                if src[j] is None or src[j - 1] is None:
                    ok = False
                    break
                total += abs(src[j] - src[j - 1])
            if ok:
                path_len = total
        ref = src[i - eff_smooth] if i >= eff_smooth else src_i
        efficiency = 0.0
        if path_len and src_i is not None and ref is not None:
            efficiency = _safe_div(abs(src_i - ref), path_len, 0.0)
        score_side = trend_dir if trend_dir != 0 else (1 if trend_score >= 0 else -1)
        cross_band = st_upper if trend_dir == 1 else st_lower
        thrust = _safe_div(score_side * ((src_i or 0.0) - (cross_band or src_i or 0.0)), bar_sigma, 0.0) if src_i is not None else 0.0
        eff_pts = min(1.0, efficiency / ER_FULL) * SCORE_EFF_MAX
        vol_pts = SCORE_VOL_MAX if vol_regime == -1 else (SCORE_VOL_EXP if vol_regime == 1 else SCORE_VOL_NORMAL)
        thrust_pts = min(1.0, max(0.0, thrust) / THRUST_FULL) * SCORE_THRUST_MAX
        signal_score = int(round(eff_pts + vol_pts + thrust_pts))

        # --- forecast edge (close vs forecast made `edge_horizon` bars ago) ---
        edge_dev = None
        ev_break = ev_exh = False
        if i >= edge_horizon:
            p_level = hist_level[i - edge_horizon]
            p_slope = hist_slope[i - edge_horizon]
            p_p00 = hist_p00[i - edge_horizon]
            p_p01 = hist_p01[i - edge_horizon]
            p_p11 = hist_p11[i - edge_horizon]
            p_var = hist_var[i - edge_horizon]
            p_dir = hist_trend[i - edge_horizon]
            edge_ok = is_warmed and trend_dir != 0 and trend_dir == p_dir and p_level is not None and p_p00 is not None
            if edge_ok:
                center = p_level + edge_horizon * p_slope
                var_e = (p_p00 or 0.0) + 2 * edge_horizon * (p_p01 or 0.0) + (edge_horizon ** 2) * (p_p11 or 0.0) + edge_horizon * (p_var or min_var)
                edge_sigma = CONE_CALIB * math.sqrt(max(var_e, 0.0))
                if edge_sigma > 0 and src_i is not None:
                    edge_dev = trend_dir * (src_i - center) / edge_sigma
                    out_break = edge_dev < -break_edge
                    out_exh = edge_dev > exh_edge
                    ev_break = out_break and inside_break
                    ev_exh = out_exh and inside_exh
                    inside_break = not out_break
                    inside_exh = not out_exh
                else:
                    inside_break = inside_exh = True
            else:
                inside_break = inside_exh = True
        else:
            inside_break = inside_exh = True

        # --- forecast (forward) ---
        fc_center = fc_sigma = None
        if k_level is not None and k_p00 is not None:
            fc_center = k_level + cone_bars * k_slope
            var_f = k_p00 + 2 * cone_bars * k_p01 + (cone_bars ** 2) * (k_p11 or 0.0) + cone_bars * (bar_var_fast or min_var)
            fc_sigma = cone_sigma * CONE_CALIB * math.sqrt(max(var_f, 0.0))

        out.append(
            KalmanPoint(
                ready=bool(is_warmed and k_level is not None and trend_dir != 0),
                time=str(bars[i].get("time") or ""),
                close=closes[i] or None,
                source=src_i,
                k_level=k_level,
                k_slope=k_slope,
                bar_sigma=bar_sigma,
                bar_var_fast=bar_var_fast,
                bar_var_base=bar_var_base,
                vol_ratio=vol_ratio,
                vol_regime=vol_regime,
                st_lower=st_lower,
                st_upper=st_upper,
                st_trail=st_trail,
                trend=trend_dir,
                flipped=flipped,
                bull_flip=bull_flip,
                bear_flip=bear_flip,
                trend_score=trend_score,
                signal_score=signal_score,
                eff_pts=eff_pts,
                vol_pts=vol_pts,
                thrust_pts=thrust_pts,
                var_ratio=var_ratio,
                market_regime=market_regime,
                is_spike=is_spike,
                is_outlier=is_outlier,
                is_shift=is_shift,
                is_pullback_up=is_pb_up,
                is_pullback_down=is_pb_down,
                edge_dev=edge_dev,
                ev_edge_break=ev_break,
                ev_exhaustion=ev_exh,
                forecast_center=fc_center,
                forecast_sigma=fc_sigma,
                risk_atr=atr_full[i] if i < len(atr_full) else None,
            )
        )
        hist_level.append(k_level)
        hist_slope.append(k_slope)
        hist_p00.append(k_p00)
        hist_p01.append(k_p01)
        hist_p11.append(k_p11)
        hist_var.append(bar_var_fast)
        hist_trend.append(trend_dir)
        hist_high.append(cur_high)
        hist_low.append(cur_low)
    return out


def _plan_for(point: KalmanPoint, *, sl_mode: str, sl_dist: float, tp1m: float, tp2m: float, tp3m: float) -> Optional[Dict[str, Any]]:
    """Entry + SL/TP ladder for a flip bar (Pine trade-entry maths)."""
    if not point.ready or not point.flipped or point.close is None:
        return None
    close = point.close
    low = close  # low/high not stored on the point; caller overrides via full bars
    atr = point.risk_atr or 0.0
    if atr <= 0:
        return None
    if point.trend == 1:
        sl_atr = close - sl_dist
        sl_wick = min(low - atr * WICK_BUFFER_ATR, close - atr * WICK_MIN_ATR)
        sl_trend = min(point.st_lower or close, close - atr * WICK_MIN_ATR)
        sl = sl_atr if sl_mode == "ATR" else (sl_wick if sl_mode == "Wick-Anchored" else sl_trend)
        risk = close - sl
        if risk <= 0:
            return None
        return {"side": "long", "entry": close, "sl": sl, "tp1": close + risk * tp1m, "tp2": close + risk * tp2m, "tp3": close + risk * tp3m}
    if point.trend == -1:
        high = close
        sl_atr = close + sl_dist
        sl_wick = max(high + atr * WICK_BUFFER_ATR, close + atr * WICK_MIN_ATR)
        sl_trend = max(point.st_upper or close, close + atr * WICK_MIN_ATR)
        sl = sl_atr if sl_mode == "ATR" else (sl_wick if sl_mode == "Wick-Anchored" else sl_trend)
        risk = sl - close
        if risk <= 0:
            return None
        return {"side": "short", "entry": close, "sl": sl, "tp1": close - risk * tp1m, "tp2": close - risk * tp2m, "tp3": close - risk * tp3m}
    return None


def _filter_block_reason(point: KalmanPoint, *, block_chop: bool, block_expansion: bool,
                         counter_slope: float, min_score: int, is_session_ok: bool) -> Optional[str]:
    if block_expansion and point.vol_regime == 1:
        return "volatility_expansion"
    if block_chop and point.market_regime == -1:
        return "chop"
    if point.signal_score < min_score:
        return f"score_{point.signal_score}<{min_score}"
    if not is_session_ok:
        return "session"
    if counter_slope != 0:
        if point.trend == 1 and point.trend_score < -counter_slope:
            return f"counter_slope_z{point.trend_score:.2f}"
        if point.trend == -1 and point.trend_score > counter_slope:
            return f"counter_slope_z{point.trend_score:.2f}"
    return None


def signal_series(
    bars: List[Dict[str, Any]],
    *,
    source: str = "close",
    preset: str = "Default",
    smooth_len: int = 21,
    band_factor: float = 2.0,
    spike_proof: bool = True,
    vol_len: int = 20,
    base_len: int = 100,
    outlier_sigma: float = 4.0,
    regime_len: int = 100,
    edge_horizon: int = 5,
    break_edge: float = 0.75,
    exh_edge: float = 1.5,
    shift_run: int = 3,
    atr_len: int = 13,
    chop_threshold: float = 0.8,
    vol_high: float = 1.3,
    vol_low: float = 0.8,
    cone_bars: int = 20,
    cone_sigma: float = 1.0,
    mintick: float = 0.0,
    sl_mode: str = "ATR",
    risk_preset: str = "Balanced",
    sl_mult: float = 1.5,
    tp1_mult: float = 1.0,
    tp2_mult: float = 2.0,
    tp3_mult: float = 3.0,
    block_chop: bool = True,
    block_expansion: bool = True,
    counter_slope: float = 0.0,
    min_score: int = 0,
    is_session_ok: Union[bool, List[bool], None] = True,
) -> List[Dict[str, Any]]:
    """One signal dict per bar (``{"ready": False}`` during warmup).

    Mirrors the DEMA module's contract so API routes and the ledger can
    swap engines. ``entry_armed`` is True only when the flip passes every
    from-flat filter (reversals always pass, as in Pine).
    """
    eff_sl, eff_tp1, eff_tp2, eff_tp3 = _resolve_risk(risk_preset, sl_mult, tp1_mult, tp2_mult, tp3_mult)
    if eff_tp1 >= eff_tp2 or eff_tp2 >= eff_tp3 or eff_sl <= 0:
        raise ValueError("Invalid risk multipliers: required TP1 < TP2 < TP3 and SL > 0")
    points = kalman_series(
        bars, source=source, preset=preset, smooth_len=smooth_len, band_factor=band_factor,
        spike_proof=spike_proof, vol_len=vol_len, base_len=base_len, outlier_sigma=outlier_sigma,
        regime_len=regime_len, edge_horizon=edge_horizon, break_edge=break_edge, exh_edge=exh_edge,
        shift_run=shift_run, atr_len=atr_len, chop_threshold=chop_threshold, vol_high=vol_high,
        vol_low=vol_low, cone_bars=cone_bars, cone_sigma=cone_sigma, mintick=mintick,
    )
    out: List[Dict[str, Any]] = []
    for i, p in enumerate(points):
        if not p.ready:
            out.append({"ready": False})
            continue
        session_ok = True
        if isinstance(is_session_ok, (list, tuple)):
            session_ok = bool(is_session_ok[i]) if i < len(is_session_ok) else True
        elif is_session_ok is not None:
            session_ok = bool(is_session_ok)
        blocked = _filter_block_reason(
            p, block_chop=block_chop, block_expansion=block_expansion,
            counter_slope=counter_slope, min_score=min_score, is_session_ok=session_ok,
        )
        sl_dist = (p.risk_atr or 0.0) * eff_sl
        # Re-derive SL/TP with the bar's real high/low for wick modes.
        plan = None
        if p.flipped and sl_dist > 0 and (p.risk_atr or 0) > 0:
            close = p.close or 0.0
            cur_high = float(bars[i].get("high") or 0.0)
            cur_low = float(bars[i].get("low") or 0.0)
            atr = p.risk_atr or 0.0
            if p.trend == 1:
                sl = (close - sl_dist) if sl_mode == "ATR" else (
                    min(cur_low - atr * WICK_BUFFER_ATR, close - atr * WICK_MIN_ATR)
                    if sl_mode == "Wick-Anchored"
                    else min(p.st_lower or close, close - atr * WICK_MIN_ATR)
                )
                risk = close - sl
                if risk > 0:
                    plan = {"side": "long", "entry": close, "sl": sl,
                            "tp1": close + risk * eff_tp1, "tp2": close + risk * eff_tp2, "tp3": close + risk * eff_tp3}
            else:
                sl = (close + sl_dist) if sl_mode == "ATR" else (
                    max(cur_high + atr * WICK_BUFFER_ATR, close + atr * WICK_MIN_ATR)
                    if sl_mode == "Wick-Anchored"
                    else max(p.st_upper or close, close + atr * WICK_MIN_ATR)
                )
                risk = sl - close
                if risk > 0:
                    plan = {"side": "short", "entry": close, "sl": sl,
                            "tp1": close - risk * eff_tp1, "tp2": close - risk * eff_tp2, "tp3": close - risk * eff_tp3}
        out.append({
            "ready": True,
            "time": p.time,
            "close": p.close,
            "kalman_level": round(p.k_level, 5) if p.k_level is not None else None,
            "kalman_slope": round(p.k_slope, 8) if p.k_slope is not None else None,
            "bar_sigma": p.bar_sigma,
            "trend": p.trend,
            "trend_word": "Bullish" if p.trend == 1 else "Bearish" if p.trend == -1 else "Neutral",
            "supertrend_line": round(p.st_trail, 5) if p.st_trail is not None else None,
            "st_lower": p.st_lower,
            "st_upper": p.st_upper,
            "flipped_on_last_bar": p.flipped,
            "bull_flip": p.bull_flip,
            "bear_flip": p.bear_flip,
            "entry_armed": bool(p.flipped and plan is not None and blocked is None),
            "blocked_reason": blocked,
            "trend_score": round(p.trend_score, 3),
            "signal_score": p.signal_score,
            "score_breakdown": {"eff": round(p.eff_pts, 1), "vol": round(p.vol_pts, 1), "thrust": round(p.thrust_pts, 1)},
            "vol_ratio": round(p.vol_ratio, 3) if p.vol_ratio is not None else None,
            "vol_regime": p.vol_regime,
            "var_ratio": round(p.var_ratio, 3),
            "market_regime": p.market_regime,
            "regime_word": "Trend" if p.market_regime == 1 else "Chop" if p.market_regime == -1 else "Mixed",
            "is_spike": p.is_spike,
            "is_outlier": p.is_outlier,
            "is_shift": p.is_shift,
            "is_pullback_up": p.is_pullback_up,
            "is_pullback_down": p.is_pullback_down,
            "edge_dev": round(p.edge_dev, 3) if p.edge_dev is not None else None,
            "ev_edge_break": p.ev_edge_break,
            "ev_exhaustion": p.ev_exhaustion,
            "forecast_center": p.forecast_center,
            "forecast_sigma": p.forecast_sigma,
            "forecast_bars": cone_bars,
            "plan": plan,
        })
    return out


def latest_signal(bars: List[Dict[str, Any]], **kwargs) -> Dict[str, Any]:
    """Current state for the console (last item of :func:`signal_series`)."""
    if not bars:
        return {"ready": False}
    return signal_series(bars, **kwargs)[-1]


@dataclass
class KstTrade:
    symbol: str
    direction: str
    entry_time: str
    entry_price: float
    stop_loss: float
    take_profit1: float = 0.0
    take_profit2: float = 0.0
    take_profit3: float = 0.0
    exit_time: Optional[str] = None
    exit_price: Optional[float] = None
    exit_reason: str = "open"  # sl_hit / be_stop / trail_stop / tp3 / reversal / end_of_data
    profit_r: float = 0.0
    tp1_reached: bool = False
    tp2_reached: bool = False
    tp3_reached: bool = False
    be_active: bool = False
    trailed: bool = False
    initial_risk: float = 0.0
    session: str = "unknown"
    killzone: str = "none"

    @property
    def outcome(self) -> str:
        if self.exit_price is None:
            return "OPEN"
        # Pine rule: a trade is a WIN once TP1 is touched (incl. BE stop-outs).
        if self.tp1_reached:
            return "WIN"
        return "LOSS" if self.profit_r < 0 else "BREAKEVEN"


@dataclass
class KstStats:
    trades: int = 0
    wins: int = 0
    losses: int = 0
    win_rate: float = 0.0
    expectancy_r: float = 0.0
    total_r: float = 0.0
    max_drawdown_r: float = 0.0
    profit_factor: float = 0.0
    open_trades: int = 0
    by_key: Dict[str, Dict[str, Any]] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, Any]:
        pf = round(self.profit_factor, 3) if self.profit_factor != float("inf") else None
        return {
            "trades": self.trades, "wins": self.wins, "losses": self.losses,
            "win_rate": round(self.win_rate, 3), "expectancy_r": round(self.expectancy_r, 3),
            "total_r": round(self.total_r, 2), "max_drawdown_r": round(self.max_drawdown_r, 2),
            "profit_factor": pf, "open_trades": self.open_trades,
            "ranking": sorted(
                ({"key": k, **v} for k, v in self.by_key.items()),
                key=lambda r: -r.get("expectancy_r", 0.0),
            ),
        }


def run_backtest(
    bars: List[Dict[str, Any]],
    *,
    symbol: str = "XAUUSD",
    source: str = "close",
    preset: str = "Default",
    smooth_len: int = 21,
    band_factor: float = 2.0,
    spike_proof: bool = True,
    vol_len: int = 20,
    base_len: int = 100,
    outlier_sigma: float = 4.0,
    regime_len: int = 100,
    edge_horizon: int = 5,
    break_edge: float = 0.75,
    exh_edge: float = 1.5,
    shift_run: int = 3,
    atr_len: int = 13,
    chop_threshold: float = 0.8,
    vol_high: float = 1.3,
    vol_low: float = 0.8,
    cone_bars: int = 20,
    cone_sigma: float = 1.0,
    mintick: float = 0.0,
    sl_mode: str = "ATR",
    risk_preset: str = "Balanced",
    sl_mult: float = 1.5,
    tp1_mult: float = 1.0,
    tp2_mult: float = 2.0,
    tp3_mult: float = 3.0,
    be_after_tp1: bool = True,
    trail_stop: bool = False,
    block_chop: bool = True,
    block_expansion: bool = True,
    counter_slope: float = 0.0,
    min_score: int = 0,
    is_session_ok: Union[bool, List[bool], None] = True,
) -> Dict[str, Any]:
    """Replay the Pine trade engine over closed bars.

    Pine rules: entry on a confirmed flip (from flat only when the
    filters pass; reversals always pass), SL/TP1-3 ladder, BE after
    TP1, optional SuperTrend trailing stop, win = TP1 touched, TP
    priority on intrabar SL/TP conflicts, exit on the bar after entry
    at the earliest.
    """
    eff_sl, eff_tp1, eff_tp2, eff_tp3 = _resolve_risk(risk_preset, sl_mult, tp1_mult, tp2_mult, tp3_mult)
    if eff_tp1 >= eff_tp2 or eff_tp2 >= eff_tp3 or eff_sl <= 0:
        raise ValueError("Invalid risk multipliers: required TP1 < TP2 < TP3 and SL > 0")
    points = kalman_series(
        bars, source=source, preset=preset, smooth_len=smooth_len, band_factor=band_factor,
        spike_proof=spike_proof, vol_len=vol_len, base_len=base_len, outlier_sigma=outlier_sigma,
        regime_len=regime_len, edge_horizon=edge_horizon, break_edge=break_edge, exh_edge=exh_edge,
        shift_run=shift_run, atr_len=atr_len, chop_threshold=chop_threshold, vol_high=vol_high,
        vol_low=vol_low, cone_bars=cone_bars, cone_sigma=cone_sigma, mintick=mintick,
    )
    trades: List[KstTrade] = []
    active: Optional[KstTrade] = None
    entry_idx = -1

    def _close(t: KstTrade, exit_price: float, reason: str, when: str, init_risk: Optional[float] = None) -> None:
        t.exit_time, t.exit_price, t.exit_reason = when, exit_price, reason
        risk = init_risk if init_risk else abs(t.entry_price - t.stop_loss)
        move = (exit_price - t.entry_price) if t.direction == "long" else (t.entry_price - exit_price)
        t.profit_r = (move / risk) if risk else 0.0
        trades.append(t)

    for i, p in enumerate(points):
        if not p.ready:
            continue
        t_iso = p.time
        close = p.close or 0.0
        cur_high = float(bars[i].get("high") or 0.0)
        cur_low = float(bars[i].get("low") or 0.0)

        if active is not None:
            eff_sl_bar = active.stop_loss  # BE moved this bar does not stop in this bar
            sl_hit = (close > 0) and i > entry_idx and (
                (cur_low <= eff_sl_bar) if active.direction == "long" else (cur_high >= eff_sl_bar)
            )
            tp1_hit = (i > entry_idx) and ((cur_high >= active.take_profit1) if active.direction == "long" else (cur_low <= active.take_profit1))
            tp2_hit = (i > entry_idx) and ((cur_high >= active.take_profit2) if active.direction == "long" else (cur_low <= active.take_profit2))
            tp3_hit = (i > entry_idx) and ((cur_high >= active.take_profit3) if active.direction == "long" else (cur_low <= active.take_profit3))
            tp1_first = bool(tp1_hit and not active.tp1_reached)
            tp2_first = bool(tp2_hit and not active.tp2_reached)
            tp3_first = bool(tp3_hit and not active.tp3_reached)
            if tp1_first:
                active.tp1_reached = True
            if tp2_first:
                active.tp2_reached = True
            if tp3_first:
                active.tp3_reached = True
            was_be = active.be_active and active.stop_loss == active.entry_price and not tp1_first
            # Bar-start BE: a BE move on this bar cannot stop out in this bar (Pine effectiveSL).
            # _close must use initial risk: stop_loss may have moved to entry (BE) since.
            init_risk = active.initial_risk
            if be_after_tp1 and tp1_first and not active.be_active:
                active.stop_loss = max(active.stop_loss, active.entry_price) if active.direction == "long" else min(active.stop_loss, active.entry_price)
                active.be_active = True
            if tp3_hit or (sl_hit and not tp1_first and not tp3_first):
                reason = "tp3" if tp3_hit else ("be_stop" if was_be else "sl_hit")
                stop_px = eff_sl_bar if reason != "tp3" else active.take_profit3
                _close(active, stop_px, reason, t_iso, init_risk)
                active = None
            elif trail_stop and active is not None and active.direction == p.trend and p.st_trail is not None and i > entry_idx:
                new_sl = max(active.stop_loss, p.st_trail) if active.direction == "long" else min(active.stop_loss, p.st_trail)
                if new_sl != active.stop_loss:
                    active.stop_loss = new_sl
                    active.trailed = True

        # --- flip / entry / reversal ---
        if p.bull_flip or p.bear_flip:
            session_ok = True
            if isinstance(is_session_ok, (list, tuple)):
                session_ok = bool(is_session_ok[i]) if i < len(is_session_ok) else True
            elif is_session_ok is not None:
                session_ok = bool(is_session_ok)
            blocked = _filter_block_reason(
                p, block_chop=block_chop, block_expansion=block_expansion,
                counter_slope=counter_slope, min_score=min_score, is_session_ok=session_ok,
            )
            sig_long = bool(p.bull_flip and (active is not None and active.direction == "short" or (blocked is None)))
            sig_short = bool(p.bear_flip and (active is not None and active.direction == "long" or (blocked is None)))
            if active is not None and ((active.direction == "long" and sig_short) or (active.direction == "short" and sig_long)):
                _close(active, close, "reversal", t_iso, active.initial_risk)
                active = None
            if active is None and (sig_long or sig_short) and (p.risk_atr or 0) > 0:
                sl_dist = (p.risk_atr or 0.0) * eff_sl
                atr = p.risk_atr or 0.0
                if sig_long:
                    sl = (close - sl_dist) if sl_mode == "ATR" else (
                        min(cur_low - atr * WICK_BUFFER_ATR, close - atr * WICK_MIN_ATR)
                        if sl_mode == "Wick-Anchored"
                        else min(p.st_lower or close, close - atr * WICK_MIN_ATR)
                    )
                    risk = close - sl
                    if risk > 0:
                        active = KstTrade(symbol=symbol, direction="long", entry_time=t_iso, entry_price=close,
                                          stop_loss=sl, take_profit1=close + risk * eff_tp1,
                                          take_profit2=close + risk * eff_tp2, take_profit3=close + risk * eff_tp3,
                                          initial_risk=risk)
                        entry_idx = i
                else:
                    sl = (close + sl_dist) if sl_mode == "ATR" else (
                        max(cur_high + atr * WICK_BUFFER_ATR, close + atr * WICK_MIN_ATR)
                        if sl_mode == "Wick-Anchored"
                        else max(p.st_upper or close, close + atr * WICK_MIN_ATR)
                    )
                    risk = sl - close
                    if risk > 0:
                        active = KstTrade(symbol=symbol, direction="short", entry_time=t_iso, entry_price=close,
                                          stop_loss=sl, take_profit1=close - risk * eff_tp1,
                                          take_profit2=close - risk * eff_tp2, take_profit3=close - risk * eff_tp3,
                                          initial_risk=risk)
                        entry_idx = i

    if active is not None:
        active.exit_reason = "end_of_data"
        trades.append(active)

    stats = KstStats()
    equity = peak = gross_win = gross_loss = 0.0
    for t in trades:
        stats.trades += 1
        if t.outcome == "WIN":
            stats.wins += 1
            gross_win += t.profit_r
        elif t.outcome == "LOSS":
            stats.losses += 1
            gross_loss += abs(t.profit_r)
        elif t.outcome == "OPEN":
            stats.open_trades += 1
        stats.total_r += t.profit_r
        equity += t.profit_r
        peak = max(peak, equity)
        stats.max_drawdown_r = max(stats.max_drawdown_r, peak - equity)
        key = f"{t.symbol}|{t.direction}"
        bucket = stats.by_key.setdefault(key, {"trades": 0, "wins": 0, "total_r": 0.0})
        bucket["trades"] += 1
        bucket["wins"] += 1 if t.outcome == "WIN" else 0
        bucket["total_r"] = round(bucket["total_r"] + t.profit_r, 2)
    closed = stats.trades - stats.open_trades
    stats.win_rate = stats.wins / closed if closed else 0.0
    stats.expectancy_r = stats.total_r / closed if closed else 0.0
    stats.profit_factor = gross_win / gross_loss if gross_loss else (float("inf") if gross_win else 0.0)
    eff_smooth_len, eff_band = _resolve_preset(preset, smooth_len, band_factor)
    return {
        "symbol": symbol,
        "bars": len(bars),
        "config": {
            "preset": preset, "smooth_len": eff_smooth_len, "band_factor": eff_band,
            "sl_mode": sl_mode, "risk_preset": risk_preset, "sl_mult": eff_sl,
            "tp1_mult": eff_tp1, "tp2_mult": eff_tp2, "tp3_mult": eff_tp3,
            "be_after_tp1": be_after_tp1, "trail_stop": trail_stop,
        },
        "stats": stats.as_dict(),
        "trades": [t.__dict__ for t in trades],
    }
