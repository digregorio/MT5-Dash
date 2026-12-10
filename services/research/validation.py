"""Validation without trading runtime or current-terminal assumptions."""
import math
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .contracts import Bar, CoverageReport, GapSegment, ResearchError, TIMEFRAME_SECONDS, TimeRange


def validate_bar(bar: Bar) -> None:
    if type(bar.open_time_utc) is not int or type(bar.source_time_raw) is not int:
        raise ResearchError('invalid_timestamp')
    if any(not isinstance(p, (int, float)) or isinstance(p, bool) or not math.isfinite(p)
           for p in (bar.open, bar.high, bar.low, bar.close)):
        raise ResearchError('nonfinite_price')
    if not bar.low <= min(bar.open, bar.close) <= max(bar.open, bar.close) <= bar.high:
        raise ResearchError('ohlc_envelope')
    if any(type(v) is not int or v < 0 for v in (bar.tick_volume, bar.real_volume)):
        raise ResearchError('invalid_volume')
    if bar.spread_points is not None and (
            not isinstance(bar.spread_points, (int, float)) or isinstance(bar.spread_points, bool)
            or not math.isfinite(bar.spread_points) or bar.spread_points < 0):
        raise ResearchError('invalid_spread')


def audit_coverage(key, bars, requested, *, calendar, closed_at_utc):
    """Audit the declared fixed UTC grid; never infer a weekend or a timezone.

    Non-grid source bars are diagnosed, not shifted into synthetic timestamps.
    A non-UTC phase needs an explicit future contract before certification.
    """
    duration = TIMEFRAME_SECONDS[key.timeframe]
    valid, errors, duplicates, revisions = {}, [], 0, 0
    for bar in bars:
        try:
            validate_bar(bar)
            if bar.open_time_utc % duration:
                raise ResearchError('unaligned_timestamp')
        except ResearchError as exc:
            errors.append(f'invalid_bar:{exc.code}:{bar.open_time_utc}')
            continue
        if not requested.start <= bar.open_time_utc < requested.end:
            continue
        if bar.open_time_utc + duration > closed_at_utc:
            continue
        if bar.open_time_utc in valid:
            duplicates += 1
            revisions += valid[bar.open_time_utc] != bar
        valid[bar.open_time_utc] = bar
    known = bool(calendar.evidence and calendar.weekly_open_intervals and calendar.profile_id != 'unknown')
    reasons = []
    try:
        tz = timezone.utc if calendar.timezone == 'UTC' else ZoneInfo(calendar.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        tz, known = timezone.utc, False
        reasons.append('calendar_timezone_unavailable')
    if not known:
        reasons.append('unknown_calendar')
    gaps = []
    start = ((requested.start + duration - 1) // duration) * duration
    for t in range(start, requested.end, duration):
        if t in valid:
            continue
        if t + duration > closed_at_utc:
            kind = 'not_closed'
        elif not known:
            kind = 'unknown'
        elif any(c.start <= t and c.end >= t + duration for c in calendar.dated_closures):
            kind = 'declared_closed'
        else:
            local = datetime.fromtimestamp(t, tz)
            second = local.hour * 3600 + local.minute * 60 + local.second
            is_open = any(s.weekday == local.weekday() and s.start_second <= second < s.end_second
                          for s in calendar.weekly_open_intervals)
            kind = 'unexpected' if is_open else 'declared_closed'
        end = min(t + duration, requested.end)
        if gaps and gaps[-1].kind == kind and gaps[-1].interval.end == t:
            begin = gaps.pop().interval.start
        else:
            begin = t
        gaps.append(GapSegment(TimeRange(begin, end), kind))
    kinds = {gap.kind for gap in gaps}
    status = ('error' if errors else 'unknown' if not known or 'unknown' in kinds else
              'partial' if kinds - {'declared_closed'} else 'complete')
    reasons.extend(sorted(kinds - {'declared_closed'}))
    return CoverageReport(key, requested, closed_at_utc, status, len(valid),
                          min(valid) if valid else None, max(valid) if valid else None,
                          duplicates, revisions, tuple(sorted(set(errors))), tuple(gaps), tuple(reasons))
