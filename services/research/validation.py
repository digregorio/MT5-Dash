"""Validation without trading runtime or current-terminal assumptions."""
import math

from .contracts import Bar, ResearchError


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
    if bar.spread_points is not None and (not math.isfinite(bar.spread_points) or bar.spread_points < 0):
        raise ResearchError('invalid_spread')
