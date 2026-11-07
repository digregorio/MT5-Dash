"""Pure time/session enrichment shared by history, journal and analytics.

MT5 timestamps are *server time* encoded as if they were UTC epochs. We keep
both representations: ``*_time`` (server clock, what the operator sees in the
terminal) and ``*_time_utc`` (true UTC, for cross-broker consolidation).
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from services.session_service import SESSION_DEFINITIONS, TradingSession

logger = logging.getLogger(__name__)

UTC = timezone.utc

# ICT killzones in MT5 server time (single source; session_service.OVERLAP
# uses the same wall clock). Ranges are [start, end) in minutes from midnight
# on the server clock (UTC+offset derived from MT5 tick; see server_now()).
KILLZONES: dict[str, tuple[int, int]] = {
    "asia_kz": (1 * 60, 4 * 60),          # 01:00-04:00
    "london_kz": (9 * 60, 12 * 60),       # 09:00-12:00
    "ny_am_kz": (15 * 60 + 30, 18 * 60),  # 15:30-18:00 (overlap)
    "ny_pm_kz": (20 * 60, 22 * 60),       # 20:00-22:00
}

# The same ICT killzones anchored in America/New_York wall clock — the
# canonical definition (docs/TIMEZONE_STANDARDS.md). The server-time table
# above is only an approximation that holds while the broker switches
# UTC+2/+3 with EU DST; the NY table is correct for any broker offset.
KILLZONES_NY: dict[str, tuple[int, int]] = {
    "asia_kz": (18 * 60, 21 * 60),          # 18:00-21:00 NY
    "london_kz": (2 * 60, 5 * 60),          # 02:00-05:00 NY
    "ny_am_kz": (8 * 60 + 30, 11 * 60),     # 08:30-11:00 NY
    "ny_pm_kz": (13 * 60, 15 * 60),         # 13:00-15:00 NY
}

# Weekend gate for killzone ALERTS (the analytics labels above stay untouched).
# Forex closes Friday ~17:00 NY and reopens with Asia on Sunday evening:
# * Monday-Thursday: every window notifies.
# * Friday: the Asia window (18:00-21:00 NY) sits after the close -> noise.
# * Saturday: market closed all day -> no alerts at all.
# * Sunday: only Asia may notify (first session of the new week).
KILLZONE_ALERT_GATE: dict[int, tuple[str, ...]] = {
    4: ("london_kz", "ny_am_kz", "ny_pm_kz"),   # Friday: post-close Asia suppressed
    5: (),                                      # Saturday: market closed
    6: ("asia_kz",),                            # Sunday: restart with Asia open
}


def killzone_alert_windows(ny_weekday: Optional[int]) -> tuple[str, ...]:
    """Window names allowed to raise killzone alerts on a NY weekday (0=Mon)."""
    if ny_weekday is None:
        return tuple(KILLZONES_NY)  # unknown weekday (legacy fallback): keep current behavior
    return KILLZONE_ALERT_GATE.get(ny_weekday, tuple(KILLZONES_NY))

_ny_tz: Any = None
_ny_tz_failed = False


def _to_ny(server_dt: datetime, offset_hours: float) -> Optional[datetime]:
    global _ny_tz, _ny_tz_failed
    if _ny_tz_failed:
        return None
    try:
        if _ny_tz is None:
            from zoneinfo import ZoneInfo
            _ny_tz = ZoneInfo("America/New_York")
    except Exception:  # noqa: BLE001 - tz database missing: legacy fallback below
        _ny_tz_failed = True
        logger.warning("IANA tz database unavailable — killzones fall back to server wall clock")
        return None
    return server_to_utc(server_dt, offset_hours).astimezone(_ny_tz)


# Pool session buckets inside the current *day* for PDH/PDL-style levels.
# Kept distinct from KILLZONES (ICT concept) — see engine._session_of.
SESSION_POOL_RANGES: dict[str, tuple[int, int]] = {
    "ASIA": (1 * 60, 8 * 60),
    "LONDON": (9 * 60, 15 * 60 + 30),
    "NY": (15 * 60 + 30, 22 * 60),
}


def server_time_from_epoch(epoch: Any) -> Optional[datetime]:
    """MT5 ``deal.time``/``rates.time`` -> naive server-clock datetime."""
    try:
        value = float(epoch)
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None
    return datetime.fromtimestamp(value, tz=UTC).replace(tzinfo=None)


def server_to_utc(server_dt: Optional[datetime], offset_hours: float) -> Optional[datetime]:
    if server_dt is None:
        return None
    return (server_dt - timedelta(hours=float(offset_hours))).replace(tzinfo=UTC)


def server_now(offset_hours: float) -> datetime:
    """Current MT5 server clock (naive) from UTC + broker offset.

    Single source for ICT ``now``: ``UTC now + offset`` where ``offset`` is
    the value returned by ``GET_RATES.server_utc_offset_hours`` with fallback
    to ``MT5_SERVER_UTC_OFFSET_HOURS``. Keeps the wall clock out of
    ``killzone_label`` / ``SESSION_DEFINITIONS`` decisions.
    """
    return (datetime.now(tz=UTC).replace(tzinfo=None) + timedelta(hours=float(offset_hours)))


def parse_time(value: Any) -> Optional[datetime]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def naive(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value.replace(tzinfo=None) if value.tzinfo is not None else value


def session_label(server_dt: Optional[datetime]) -> str:
    """Primary session for a server-clock datetime: overlap > ny > london > asia > off."""
    if server_dt is None:
        return "unknown"
    minutes = server_dt.hour * 60 + server_dt.minute
    active = []
    for session, info in SESSION_DEFINITIONS.items():
        start, end = info.start_minutes, info.end_minutes
        inside = start <= minutes < end if start < end else (minutes >= start or minutes < end)
        if inside:
            active.append(session)
    for preferred in (TradingSession.OVERLAP, TradingSession.NEW_YORK, TradingSession.LONDON, TradingSession.ASIA):
        if preferred in active:
            return preferred.value
    return "off_hours"


def killzone_status(server_dt: Optional[datetime], offset_hours: Optional[float] = None) -> dict[str, Any]:
    """Killzone session state for one server-clock datetime.

    Returns ``{"current": label|None, "ny_minutes": int|None, "ny_date": str|None,
    "next": {"name", "event", "in_minutes"}}`` where ``event`` is the next
    boundary ("open" start / "close" end) and ``in_minutes`` counts down to it.
    Used by the operational console banner and the killzone alerts.
    """
    if server_dt is None:
        return {"current": None, "ny_minutes": None, "ny_date": None, "next": None}
    windows, minutes, ny_date = KILLZONES, None, None
    if offset_hours is not None:
        ny = _to_ny(server_dt, float(offset_hours))
        if ny is not None:
            minutes = ny.hour * 60 + ny.minute
            ny_date = ny.date().isoformat()
            windows = KILLZONES_NY
    if minutes is None:
        minutes = server_dt.hour * 60 + server_dt.minute
    current = None
    for name, (start, end) in windows.items():
        if start <= minutes < end:
            current = name
            break
    candidates = []
    for name, (start, end) in windows.items():
        candidates.append((start - minutes, name, "open"))
        candidates.append((end - minutes, name, "close"))
    # Boundaries already passed today wrap to tomorrow (+24h).
    upcoming = [((d + 1440) if d < 0 else d, n, ev) for d, n, ev in candidates]
    delta, name, event = min(upcoming)
    hours, mins = divmod(delta, 60)
    nxt = {"name": name, "event": event, "in_minutes": delta,
           "label": f"{hours}h{mins:02d}" if hours else f"{mins} min"}
    return {"current": current, "ny_minutes": minutes, "ny_date": ny_date, "next": nxt}


def killzone_label(server_dt: Optional[datetime], offset_hours: Optional[float] = None) -> Optional[str]:
    """Killzone for a server-clock datetime.

    With ``offset_hours`` (the tick-derived broker offset) the label is computed
    in America/New_York — DST-safe and broker-offset-safe, the canonical ICT
    definition. Without it, the legacy server-wall-clock windows are used
    (kept for historical analytics labels).
    """
    if server_dt is None:
        return None
    windows = KILLZONES
    if offset_hours is not None:
        ny = _to_ny(server_dt, float(offset_hours))
        if ny is not None:
            minutes = ny.hour * 60 + ny.minute
            for name, (start, end) in KILLZONES_NY.items():
                if start <= minutes < end:
                    return name
            return None
    minutes = server_dt.hour * 60 + server_dt.minute
    for name, (start, end) in windows.items():
        if start <= minutes < end:
            return name
    return None


def time_context(server_dt: Optional[datetime], offset_hours: float) -> dict[str, Any]:
    """Everything analytics needs about a moment, computed once."""
    utc_dt = server_to_utc(server_dt, offset_hours)
    return {
        "time": server_dt.isoformat(timespec="seconds") if server_dt else None,
        "time_utc": utc_dt.isoformat(timespec="seconds") if utc_dt else None,
        "hour_server": server_dt.hour if server_dt else None,
        "weekday": server_dt.strftime("%A") if server_dt else None,
        "session": session_label(server_dt),
        "killzone": killzone_label(server_dt),
    }
