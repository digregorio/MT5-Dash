"""Pure, optional operator-supplied calendars for watermark diagnostics only.

No broker hours are assumed. Invalid rules report unknown, never closed.
Windows belong to their starting local date; an exception replaces that
date's starts (including any overnight tail on the next date).
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
import json
import math
import re
from zoneinfo import ZoneInfo

from services.ict import watermark as wm
from services.instrument_identity import canonical_symbol as canonical_of


def _zone(value):
    if not isinstance(value, str):
        raise ValueError('timezone must be an IANA name or UTC±HH:MM')
    fixed = re.fullmatch(r'UTC([+-])(\d{2}):(\d{2})', value)
    if fixed:
        sign, hours, minutes = fixed.groups()
        if int(hours) > 23 or int(minutes) > 59:
            raise ValueError('invalid fixed timezone')
        return timezone(timedelta(minutes=(1 if sign == '+' else -1) * (int(hours) * 60 + int(minutes))))
    return ZoneInfo(value)


def _minute(value, *, end=False):
    if value == '24:00' and end:
        return 1440
    if not isinstance(value, str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', value):
        raise ValueError('session boundary must be HH:MM (24:00 allowed only as end)')
    h, m = map(int, value.split(':'))
    return h * 60 + m


def _windows(windows):
    if not isinstance(windows, list):
        raise ValueError('session windows must be a list')
    out = []
    for window in windows:
        if not isinstance(window, list) or len(window) != 2:
            raise ValueError('session window must contain start and end')
        start, end = _minute(window[0]), _minute(window[1], end=True)
        if start == end:
            raise ValueError('equal boundaries are ambiguous; use 00:00–24:00 for all day')
        out.append((start, end if end > start else end + 1440))
    return out


def _validate(rule):
    if not isinstance(rule, dict):
        raise ValueError('session rule must be an object')
    zone = _zone(rule.get('timezone'))
    weekly, exceptions = rule.get('weekly'), rule.get('exceptions', {})
    if not isinstance(weekly, dict) or not isinstance(exceptions, dict):
        raise ValueError('weekly and exceptions must be objects')
    for day, windows in weekly.items():
        if str(day) not in {'0', '1', '2', '3', '4', '5', '6'}:
            raise ValueError('weekly day must be 0 (Monday) through 6 (Sunday)')
        _windows(windows)
    for day, windows in exceptions.items():
        if not isinstance(day, str) or date.fromisoformat(day).isoformat() != day:
            raise ValueError('exception date must use YYYY-MM-DD')
        _windows(windows)
    return zone, weekly, exceptions


def _boundary(day, minute, zone, *, end=False):
    naive = datetime.combine(day, time()) + timedelta(minutes=minute)
    # Ambiguous fall-back: open on first occurrence, close on last occurrence.
    aware = naive.replace(tzinfo=zone, fold=1 if end else 0)
    if aware.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None) != naive:
        raise ValueError('session boundary falls in a nonexistent DST local time')
    return aware.timestamp()


def _session(rule, tf, now):
    if not isinstance(rule, dict):
        raise ValueError('session rule must be an object')
    overrides = rule.get('timeframes', {})
    if not isinstance(overrides, dict):
        raise ValueError('timeframes must be an object')
    override = overrides.get(tf, {})
    if not isinstance(override, dict):
        raise ValueError('timeframe override must be an object')
    zone, weekly, exceptions = _validate({**rule, **override})
    today = datetime.fromtimestamp(now, zone).date()
    intervals = []
    # Includes prior overnight tails and enough consecutive full days to avoid
    # treating midnight as a new opening for H4/D1. No historical I/O required.
    for delta in range(-3, 2):
        day = today + timedelta(days=delta)
        for start, end in _windows(exceptions.get(day.isoformat(), weekly.get(str(day.weekday()), []))):
            intervals.append((_boundary(day, start, zone), _boundary(day, end, zone, end=True)))
    merged = []
    for start, end in sorted(intervals):
        if end <= start:
            raise ValueError('session closes before it opens in UTC')
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return next(((start, end) for start, end in merged if start <= now < end), None)


def classify_row(row, *, market_open, now_epoch, offset, sessions, canonical_symbol=None):
    """Shared worker/API classifier; acquisition and schedule stay separate.

    A full broker-grid bar must *open* inside the current continuous session.
    Until its close plus polling grace, waiting is legitimate, even if the
    previous session's success/bar is old. The acquisition block still shows
    errors and expired/future last_success independently.
    """
    tf = str(row.get('timeframe') or 'M15').upper()
    success = wm.parse_epoch(row.get('last_success'))
    close = wm.broker_close_epoch(row.get('last_closed_bar'), tf, offset)
    acquisition_status = wm.classify(success, market_open=True, tf=tf, now_epoch=now_epoch)
    acquisition = {'status': acquisition_status, 'ok': bool(row.get('ok')), 'error': row.get('error'), 'ticks_fresh': bool(market_open)}
    session = {'source': 'ticks_proxy', 'open': bool(market_open), 'error': None}
    result = {**row, 'acquisition': acquisition, 'session': session}
    try:
        rules = json.loads(sessions) if isinstance(sessions, str) else sessions
        if not isinstance(rules, dict):
            raise ValueError('ICT_MARKET_SESSIONS must be a JSON object')
        symbol = str(row.get('symbol') or '')
        canonical = canonical_symbol or row.get('canonical_symbol') or canonical_of(symbol)
        key = next((key for key in (symbol, canonical, '*') if key in rules), None)
        if key is None:
            result['status'] = wm.classify(success, market_open=market_open, tf=tf, now_epoch=now_epoch, last_closed_bar_epoch=close)
            return result
        session['source'] = key
        interval = _session(rules[key], tf, now_epoch)
        session['open'] = interval is not None
        if interval is None:
            result['status'] = 'market_closed'
            return result
        seconds = wm.tf_seconds(tf)
        start, _ = interval
        first_close = math.ceil((start + offset * 3600) / seconds) * seconds - offset * 3600 + seconds
        session['expected_first_close'] = datetime.fromtimestamp(first_close, timezone.utc).isoformat(timespec='seconds')
        if now_epoch < first_close + wm.STALE_GRACE_SECONDS:
            result['status'] = 'waiting'
        else:
            result['status'] = wm.classify(success, market_open=True, tf=tf, now_epoch=now_epoch,
                                           last_closed_bar_epoch=close, expected_open_at=first_close)
            if success is not None and close is None:
                result['status'] = 'stale'  # A successful transport is not evidence of bar progress.
        return result
    except (ValueError, TypeError, KeyError, OverflowError) as exc:
        session.update(open=None, error=str(exc)[:200])
        result['status'] = 'unknown'
        return result
