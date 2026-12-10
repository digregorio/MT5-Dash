"""Read-only, causal value-profile observations of persisted ICT ideas."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from typing import Any, Callable
from zoneinfo import ZoneInfo

from services.ict.value_profile import (
    ALGORITHM_VERSION,
    SymbolProfileConfig,
    ValueProfileError,
    build_session_profile,
    previous_value_session,
    validate_symbol_config,
)


UTC = timezone.utc
NY = ZoneInfo("America/New_York")
_SESSION_KEYS = ("session_start_utc", "session_end_utc", "valid_from_utc", "valid_until_utc")
_WALKABLE_REASONS = ("no_profile_bars", "insufficient_coverage")


def _canonical_json(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str,
    ).encode("utf-8")


def _datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    raise ValueError("datetime must be a datetime or ISO timestamp")


def _server_utc(value: Any, offset_for: Callable[[datetime], float]) -> datetime:
    """Normalize a server-naive timestamp with the historical broker offset."""
    dt = _datetime(value)
    if dt.tzinfo is not None:
        return dt.astimezone(UTC)
    offset = float(offset_for(dt))
    if not math.isfinite(offset):
        raise ValueError("server UTC offset must be finite")
    return (dt - timedelta(hours=offset)).replace(tzinfo=UTC)


def _cutoff_time(value: Any) -> datetime | None:
    """Normalize a run cutoff; legacy naive cutoffs retain their UTC basis."""
    try:
        dt = _datetime(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _number(value: Any) -> float:
    if isinstance(value, bool):
        raise ValueError("numeric idea field must be finite")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("numeric idea field must be finite")
    return number


def _session_closes_on_weekend(session: dict) -> bool:
    """Whether a 17h-NY session ends on Saturday/Sunday, when only 24/7 assets trade.

    Weekday sessions are complete or genuinely gapped: stepping back would either
    hide a data gap behind a stale profile or burn steps pointlessly. Weekend
    sessions (Fri17h-Sat17h partial, Sat17h-Sun17h empty) step back to Friday's
    last fully traded session instead of dying on the calendar gap.
    """
    try:
        end = _datetime(session.get("session_end_utc"))
    except (TypeError, ValueError, OverflowError):
        return False
    if end.tzinfo is None:
        end = end.replace(tzinfo=UTC)
    try:
        weekday = end.astimezone(NY).weekday()
    except (ValueError, OverflowError):
        return False
    return weekday in (5, 6)


def _empty_arm() -> dict:
    return {"outcome": None, "result_r": None, "trade": None}


def _freeze_arm(
    idea: dict, *, kind: str, cutoff: datetime | None, offset_for: Callable[[datetime], float],
) -> dict:
    if kind == "m5":
        outcome = idea.get("outcome")
        result_r = idea.get("result_r")
        trade = idea.get("trade")
        resolved_at = idea.get("resolved_at")
    else:
        outcome = idea.get("limit_outcome")
        result_r = idea.get("limit_r")
        trade = idea.get("limit_trade")
        resolved_at = trade.get("at") if isinstance(trade, dict) else None

    try:
        resolved = _server_utc(resolved_at, offset_for)
    except (TypeError, ValueError, OverflowError):
        resolved = None
    if outcome is None or cutoff is None or resolved is None or resolved > cutoff:
        return _empty_arm()
    frozen_trade = {"rr": trade.get("rr")} if isinstance(trade, dict) else None
    return {"outcome": outcome, "result_r": result_r, "trade": frozen_trade}


def _freeze_outcomes(idea: dict, cutoff_at: Any, offset_for: Callable[[datetime], float]) -> dict:
    cutoff = _cutoff_time(cutoff_at)
    return {
        "m5": _freeze_arm(idea, kind="m5", cutoff=cutoff, offset_for=offset_for),
        "limit": _freeze_arm(idea, kind="limit", cutoff=cutoff, offset_for=offset_for),
    }


def _base_observation(run: dict, idea: dict, offset_for: Callable[[datetime], float]) -> dict:
    return {
        "run_id": run.get("run_id"),
        "idea_id": idea.get("idea_id"),
        "source": idea.get("source"),
        "symbol": idea.get("symbol"),
        "canonical_symbol": idea.get("canonical_symbol") or idea.get("symbol"),
        "timeframe": idea.get("timeframe"),
        "direction": idea.get("direction"),
        "detected_at": idea.get("detected_at"),
        "idea_hash": hashlib.sha256(_canonical_json(idea)).hexdigest(),
        "outcomes": _freeze_outcomes(idea, run.get("cutoff_at"), offset_for),
    }


def _excluded(base: dict, reason: str) -> dict:
    return {
        **base,
        "status": "excluded",
        "exclusion_reason": reason,
        "profile_id": None,
        "profile": None,
        "diagnostics": None,
    }


def _diagnostic_inputs(idea: dict) -> tuple[float, float, float, float, int]:
    zone = idea.get("zone") or {}
    levels = idea.get("levels") or {}
    sweep = idea.get("sweep") or {}
    top = _number(zone["top"])
    bottom = _number(zone["bottom"])
    if top < bottom:
        raise ValueError("zone top must not be below zone bottom")
    swept_price = _number(sweep["price"])
    stop = _number(levels["stop"])
    atr = _number(levels["atr"])
    if atr <= 0:
        raise ValueError("ATR must be positive")
    direction = idea.get("direction")
    if direction not in ("long", "short"):
        raise ValueError("direction must be long or short")
    sign = 1 if direction == "long" else -1
    return (top + bottom) / 2.0, swept_price, stop, atr, sign


def _nearest(price: float, profile: dict, atr: float) -> tuple[float, str]:
    levels = (("poc", profile["poc"]), ("vah", profile["vah"]), ("val", profile["val"]))
    name, level = min(levels, key=lambda item: abs(price - item[1]))
    return abs(price - level) / atr, name


def _diagnostics(profile: dict, inputs: tuple[float, float, float, float, int]) -> dict:
    zone_mid, swept_price, stop, atr, sign = inputs
    sweep_distance, sweep_level = _nearest(swept_price, profile, atr)
    stop_distance, stop_level = _nearest(stop, profile, atr)
    return {
        "zone_in_value": profile["val"] <= zone_mid <= profile["vah"],
        "zone_poc_ahead_atr": sign * (profile["poc"] - zone_mid) / atr,
        "sweep_nearest_value_atr": sweep_distance,
        "sweep_nearest_value_level": sweep_level,
        "stop_nearest_value_atr": stop_distance,
        "stop_nearest_value_level": stop_level,
    }


def _profile_matches(
    profile: dict | None, session: dict, *, price_step: float, expected_bars: int,
) -> bool:
    if not isinstance(profile, dict):
        return False
    raw_step = profile.get("price_step")
    cached_expected = profile.get("expected_bars")
    try:
        cached_step = float(raw_step)
    except (TypeError, ValueError, OverflowError):
        return False
    return (
        not isinstance(raw_step, bool)
        and math.isfinite(cached_step)
        and cached_step == price_step
        and isinstance(cached_expected, int)
        and not isinstance(cached_expected, bool)
        and cached_expected == expected_bars
        and profile.get("algorithm_version") == ALGORITHM_VERSION
        and profile.get("timeframe") == "M15"
        and all(profile.get(key) == session.get(key) for key in _SESSION_KEYS)
    )


def profile_key(idea: dict, session: dict, config: SymbolProfileConfig) -> str:
    """Return the stable identity of a symbol's previous-session M15 profile."""
    price_step, expected_bars = validate_symbol_config(config)
    payload = {
        "canonical_symbol": idea.get("canonical_symbol") or idea.get("symbol"),
        "session": {key: session.get(key) for key in _SESSION_KEYS},
        "algorithm_version": ALGORITHM_VERSION,
        "price_step": price_step,
        "expected_bars": expected_bars,
        "timeframe": "M15",
    }
    return hashlib.sha256(_canonical_json(payload)).hexdigest()


def build_observation(
    run: dict,
    idea: dict,
    bars_m15: list[dict],
    *,
    symbol_config: SymbolProfileConfig | None,
    offset_for: Callable[[datetime], float],
    persisted_profile: dict | None = None,
    min_coverage: float = 0.90,
    max_bins: int = 512,
) -> dict:
    """Annotate one idea, optionally reusing its immutable persisted profile."""
    base = _base_observation(run, idea, offset_for)
    if symbol_config is None:
        return _excluded(base, "missing_symbol_config")

    try:
        price_step, expected_bars = validate_symbol_config(symbol_config)
        inputs = _diagnostic_inputs(idea)
        if not base["canonical_symbol"]:
            raise ValueError("idea symbol is required")
        detected_at = _datetime(idea.get("detected_at"))
        session = previous_value_session(detected_at, idea.get("timeframe"), offset_for)
    except ValueProfileError as exc:
        return _excluded(base, exc.reason)
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        return _excluded(base, "invalid_idea")

    # Only 24/7 assets (crypto) trade every 17h-NY session. Other symbols have
    # structurally empty/partial weekend sessions (Fri 17h-Sat 17h partial,
    # Sat 17h-Sun 17h empty), so Monday ideas step back to Friday's last fully
    # traded session. Only a weekend session steps back, on an empty OR a
    # partial session: a Friday-evening partial must not halt the walk with
    # insufficient_coverage before Friday's full session is reached. Weekday
    # failures are real data gaps and exclude immediately.
    last_exc: ValueProfileError | None = None
    profile: dict | None = None
    for step in range(5):
        if step:
            session = previous_value_session(
                _datetime(idea.get("detected_at")) - timedelta(days=step),
                idea.get("timeframe"), offset_for,
            )
        profile = persisted_profile if _profile_matches(
            persisted_profile, session, price_step=price_step, expected_bars=expected_bars,
        ) else None
        if profile is not None:
            break
        # Speed: normalize only bars near this session (+/-1d buffer covers
        # the server/UTC offset), instead of the whole cached history.
        try:
            lo = (_datetime(session["session_start_utc"]) - timedelta(days=1)).isoformat(timespec="seconds")[:19]
            hi = (_datetime(session["session_end_utc"]) + timedelta(days=1)).isoformat(timespec="seconds")[:19]
        except (TypeError, ValueError, OverflowError):
            lo = hi = ""
        normalized_bars = []
        for bar in bars_m15 or []:
            if not isinstance(bar, dict):
                continue
            raw = bar.get("time_utc", bar.get("time"))
            if lo and raw is not None and not (lo <= str(raw)[:19] <= hi):
                continue
            try:
                open_utc = _server_utc(raw, offset_for)
            except (TypeError, ValueError, OverflowError):
                continue
            normalized_bars.append({**bar, "time_utc": open_utc})
        try:
            profile = build_session_profile(
                normalized_bars,
                session=session,
                timeframe="M15",
                symbol_config=symbol_config,
                min_coverage=min_coverage,
                max_bins=max_bins,
            )
            break
        except ValueProfileError as exc:
            last_exc = exc
            if (
                step < 4
                and exc.reason in _WALKABLE_REASONS
                and _session_closes_on_weekend(session)
            ):
                continue
            return _excluded(base, exc.reason)
    if profile is None:
        return _excluded(base, last_exc.reason if last_exc is not None else "no_profile_bars")

    return {
        **base,
        "status": "included",
        "exclusion_reason": None,
        "profile_id": profile_key(idea, session, symbol_config),
        "profile": profile,
        "diagnostics": _diagnostics(profile, inputs),
    }
