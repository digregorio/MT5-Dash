"""UTC boundaries; ICT-specific policy is intentionally not implemented yet."""
from datetime import datetime

from .contracts import EventTime, ResearchError, TimeRange


def utc_second(value: datetime) -> int:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ResearchError('timezone_required', 'provide a timezone-aware datetime')
    if value.microsecond:
        raise ResearchError('subsecond_unsupported', 'UTCSecond requires exact seconds')
    return int(value.timestamp())


def event_in_range(event: EventTime | None, interval: TimeRange) -> bool:
    return event is not None and event.lower_utc >= interval.start and event.upper_utc < interval.end
