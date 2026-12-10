"""Research-only paired OB entries over frozen bars; never used by live workers.

Naive input timestamps are interpreted as UTC. Aware timestamps are normalised to UTC,
while the native ICT evaluator receives naive UTC values. Only fully closed bars at or
before the cutoff are visible to either arm.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_FLOOR
import math
from typing import Any

from services.ict import ideas

PairResult = dict[str, Any]
UTC = timezone.utc


def _decimal(value: Any) -> Decimal | None:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return result if result.is_finite() else None


def entry_for_cap(idea: dict, *, tick_size: float) -> float | None:
    """Return the 1 ATR proximal cap rounded toward, but never onto, the distal edge."""
    zone = idea.get("zone") or {}
    levels = idea.get("levels") or {}
    top, bottom = _decimal(zone.get("top")), _decimal(zone.get("bottom"))
    atr, tick = _decimal(levels.get("atr")), _decimal(tick_size)
    original = _decimal(levels.get("entry_ref"))
    if None in (top, bottom, atr, tick, original) or tick <= 0 or atr <= 0 or top <= bottom:
        return None
    if top - bottom <= atr:
        return None

    direction = idea.get("direction")
    if direction == "long":
        distal, raw, rounding = bottom, bottom + atr, ROUND_FLOOR
    elif direction == "short":
        distal, raw, rounding = top, top - atr, ROUND_CEILING
    else:
        return None
    capped = (raw / tick).to_integral_value(rounding=rounding) * tick
    if not (distal < capped < original) if direction == "long" else not (original < capped < distal):
        return None
    return float(capped)


def _utc(value: Any) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    else:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def _naive_iso(value: datetime) -> str:
    return value.astimezone(UTC).replace(tzinfo=None).isoformat(timespec="seconds")


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="seconds")


def _closed_bars(rows: list[dict], minutes: int, cutoff: datetime) -> list[dict]:
    """Normalise and deduplicate exactly as the native series does, without post-cutoff bars."""
    by_open: dict[datetime, dict] = {}
    for row in rows or []:
        try:
            opened = _utc(row["time"])
            float(row["high"]), float(row["low"]), float(row["close"])
        except (KeyError, TypeError, ValueError):
            continue
        if opened + timedelta(minutes=minutes) > cutoff:
            continue
        item = dict(row)
        item["time"] = _naive_iso(opened)
        by_open[opened] = item
    return [by_open[opened] for opened in sorted(by_open)]


def _interval(opened: datetime, minutes: int) -> dict[str, str]:
    return {"start": _iso(opened), "end": _iso(opened + timedelta(minutes=minutes))}


def _event_interval(at: Any, path: list[ideas.Bar], *, fill_minutes: int | None = None) -> dict[str, str] | None:
    if at is None:
        return None
    opened = _utc(at)
    if fill_minutes is not None:
        return _interval(opened, fill_minutes)
    closed = opened
    for bar in reversed(path):
        if bar[0].replace(tzinfo=UTC) + timedelta(minutes=bar[4]) == closed:
            return _interval(bar[0].replace(tzinfo=UTC), bar[4])
    return None


def _complete_prefix(path: list[ideas.Bar], detected: datetime, until: datetime) -> bool:
    """Certify every interval needed for the native result; later feed gaps are irrelevant."""
    expected = detected
    if until < detected:
        return False
    for bar in path:
        opened = bar[0].replace(tzinfo=UTC)
        if opened >= until:
            break
        closed = opened + timedelta(minutes=bar[4])
        if opened != expected or closed > until:
            return False
        expected = closed
    return expected == until


def _empty_arm(idea: dict, entry: float | None) -> dict[str, Any]:
    levels = idea.get("levels") or {}
    return {
        "status": "invalid",
        "entry": entry,
        "stop": float(levels["stop"]),
        "target": float(levels["target"]),
        "gross_r": None,
        "reason": None,
        "fill_interval": None,
        "exit_interval": None,
        "resolution_interval": None,
    }


def _evaluate_arm(idea: dict, m15: list[dict], m5: list[dict], *, cutoff: datetime) -> dict[str, Any]:
    entry = float(idea["levels"]["entry_ref"])
    arm = _empty_arm(idea, entry)
    detected = _utc(idea["detected_at"])
    native = ideas.evaluate(deepcopy(idea), m15, m5, now=cutoff.replace(tzinfo=None))
    tf_series = ideas._series(m15, "M15")
    fine_series = ideas._series(m5, "M5")
    path = ideas._merge(fine_series, tf_series, detected.replace(tzinfo=None))
    limit = native.get("limit_trade") or {}
    limit_status = limit.get("status")
    no_fill = native.get("state") == "expirada" and native.get("zone_entry") is None and not limit
    closed = limit_status in ideas.TRADE_STATES

    zone_entry = native.get("zone_entry") or {}
    fill_interval = _event_interval(zone_entry.get("at"), path, fill_minutes=zone_entry.get("bar_minutes"))
    if fill_interval and _complete_prefix(path, detected, _utc(fill_interval["end"])):
        arm["fill_interval"] = fill_interval

    terminal = cutoff
    if closed:
        terminal = _utc(limit.get("at"))
    elif no_fill:
        terminal = _utc(native.get("resolved_at"))
    if not _complete_prefix(path, detected, terminal):
        arm.update(status="censored", reason="coverage_gap")
        return arm

    if closed:
        exit_interval = _event_interval(limit.get("at"), path)
        arm.update(
            status="closed",
            gross_r=float(limit["r"]),
            reason=limit_status,
            exit_interval=exit_interval,
            resolution_interval=exit_interval,
        )
    elif no_fill:
        arm.update(
            status="not_entered",
            gross_r=0.0,
            reason=native.get("state_reason"),
            resolution_interval=_event_interval(native.get("resolved_at"), path),
        )
    else:
        arm.update(status="censored", reason="open_at_cutoff")
    return arm


def _research_idea(idea: dict) -> dict:
    """Keep frozen detection/setup facts, but never resume a previously published execution."""
    fresh = deepcopy(idea)
    fresh.update({
        "state": "armada",
        "state_reason": None,
        "events": [{"state": "armada", "at": idea.get("detected_at"), "text": "ideia detectada"}],
        "zone_entry": None,
        "confirmation": None,
        "trade": None,
        "limit_trade": None,
        "outcome": None,
        "result_r": None,
        "limit_outcome": None,
        "limit_r": None,
        "resolved_at": None,
        "m5_coverage": None,
        "window": None,
        "tracking": True,
    })
    return fresh


def evaluate_pair(
    idea: dict,
    m15: list[dict],
    m5: list[dict],
    *,
    tick_size: float,
    cutoff: datetime,
) -> PairResult:
    """Evaluate original and capped limits independently from the same detection and bars."""
    if not isinstance(cutoff, datetime) or cutoff.tzinfo is None or cutoff.utcoffset() != timedelta(0):
        raise ValueError("cutoff must be an explicit UTC-aware datetime")
    cutoff = cutoff.astimezone(UTC)
    detected = _utc(idea.get("detected_at"))
    if cutoff < detected:
        raise ValueError("cutoff cannot precede detection")

    frozen_m15 = _closed_bars(m15, 15, cutoff)
    frozen_m5 = _closed_bars(m5, 5, cutoff)
    original = _research_idea(idea)
    capped = deepcopy(original)
    cap_entry = entry_for_cap(capped, tick_size=tick_size)

    original_result = _evaluate_arm(original, frozen_m15, frozen_m5, cutoff=cutoff)
    if cap_entry is None:
        cap_result = _empty_arm(capped, None)
        cap_result["reason"] = "no_valid_tick"
    else:
        capped["levels"]["entry_ref"] = cap_entry
        cap_result = _evaluate_arm(capped, frozen_m15, frozen_m5, cutoff=cutoff)

    return {
        "opportunity_id": idea.get("idea_id"),
        "symbol": idea.get("canonical_symbol") or idea.get("symbol"),
        "detected_at": _iso(detected),
        "direction": idea.get("direction"),
        "original": original_result,
        "cap_1atr": cap_result,
    }


def net_r(gross_r: float, *, entry: float, stop: float, roundtrip_price: float) -> float:
    """Subtract an explicit round-trip price cost, expressed in the arm's own risk units."""
    gross = float(gross_r)
    risk = abs(float(entry) - float(stop))
    cost = float(roundtrip_price)
    if not math.isfinite(gross) or not math.isfinite(risk) or risk <= 0 or not math.isfinite(cost) or cost < 0:
        raise ValueError("finite gross R, positive finite risk and a non-negative finite cost are required")
    result = gross - cost / risk
    if not math.isfinite(result):
        raise ValueError("net R must remain finite")
    return result
