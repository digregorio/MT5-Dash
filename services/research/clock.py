"""UTC boundaries and explicitly delimited, offline ICT clock claims.

The engine bridge is always UTC-naive, never broker-local wall time. Domain
validation is not replay parity, operational parity or verification of a feed.
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .contracts import (
    CalendarProfile, ClockAssessment, ClockProfile, EventTime, ICTClockMode,
    OffsetPeriod, ResearchError, TimeRange, to_jsonable,
)


def utc_second(value: datetime) -> int:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ResearchError('timezone_required', 'provide a timezone-aware datetime')
    if value.microsecond:
        raise ResearchError('subsecond_unsupported', 'UTCSecond requires exact seconds')
    return int(value.timestamp())


def event_in_range(event: EventTime | None, interval: TimeRange) -> bool:
    return event is not None and event.lower_utc >= interval.start and event.upper_utc < interval.end


_ENGINE_EPOCH = datetime(1970, 1, 1)


@dataclass(frozen=True)
class ICTClockPolicy:
    """A frozen declaration, with fail-closed checks on every public operation.

    Callers must validate the entire consumed context/evaluation/tail interval;
    point conversions cannot establish coverage of an entire replay. Native
    mode preserves inputs for comparison, not historical clock fidelity.
    """

    profile: ClockProfile
    mode: ICTClockMode
    calendar: CalendarProfile = field(kw_only=True)

    def __post_init__(self):
        if self.mode not in ('native_input_parity', 'historical_verified'):
            raise ResearchError('unsupported_clock', 'an explicit supported clock mode is required')

    @staticmethod
    def _documented(evidence: tuple[str, ...]) -> bool:
        return bool(evidence) and all(isinstance(item, str) and item.strip() for item in evidence)

    def _reason(self, interval: TimeRange) -> str | None:
        try:
            _ENGINE_EPOCH + timedelta(seconds=interval.start)
            _ENGINE_EPOCH + timedelta(seconds=interval.end - 1)
        except OverflowError:
            return 'consumed UTC interval is outside the datetime bridge range'
        profile, calendar = self.profile, self.calendar
        if profile.source_epoch_basis != 'UTC':
            return 'explicit UTC source epochs are required'
        if (not self._documented(profile.evidence) or not isinstance(profile.tzdata_fingerprint, str)
                or not profile.tzdata_fingerprint.strip()):
            return 'clock evidence and a frozen timezone resource identifier are required'
        if (not self._documented(calendar.evidence) or not isinstance(calendar.timezone, str)
                or not calendar.timezone.strip()):
            return 'an evidenced calendar with an explicit timezone is required'
        if self.mode == 'historical_verified' and calendar.timezone != 'UTC':
            return 'historical mode supports only a UTC calendar'
        periods = profile.broker_offset_schedule
        if not periods:
            return 'explicit historical offset coverage is required'
        if any(not isinstance(p, OffsetPeriod) or not isinstance(p.interval, TimeRange)
               or type(p.offset_seconds) is not int for p in periods):
            return 'offset periods require integer seconds and explicit intervals'
        periods = sorted(periods, key=lambda p: p.interval.start)
        if any(left.interval.end > right.interval.start for left, right in zip(periods, periods[1:])):
            return 'overlapping offset periods are ambiguous'
        cursor = interval.start
        for period in periods:
            if period.interval.end <= cursor:
                continue
            if period.interval.start >= interval.end:
                break
            if period.interval.start > cursor:
                return 'offset schedule has an uncovered consumed interval'
            if self.mode == 'historical_verified' and period.offset_seconds != 0:
                return 'historical mode requires documented zero offset throughout the consumed interval'
            cursor = min(period.interval.end, interval.end)
            if cursor == interval.end:
                return None
        return 'offset schedule does not cover the entire consumed interval'

    def validate(self, interval: TimeRange) -> ClockAssessment:
        """Assess declarations over [start, end), not the provenance of real data."""
        reason = self._reason(interval)
        native = self.mode == 'native_input_parity'
        evidence = {
            'assessment_kind': 'declared_clock_domain',
            'mode': self.mode,
            'interval': to_jsonable(interval),
            'clock_profile_id': self.profile.profile_id,
            'calendar_profile_id': self.calendar.profile_id,
            'source_epoch_basis': self.profile.source_epoch_basis,
            'calendar_timezone': self.calendar.timezone,
            'schedule': to_jsonable(self.profile.broker_offset_schedule),
            'clock_evidence': self.profile.evidence,
            'calendar_evidence': self.calendar.evidence,
            'tzdata_fingerprint': self.profile.tzdata_fingerprint,
            'code': 'unsupported_clock' if reason else (
                'historical_clock_approximation' if native else 'supported_clock_domain'),
            'reason': reason or ('native input comparison does not verify historical fidelity' if native else
                                 'documented UTC epochs, UTC calendar and zero offset'),
            'blocking_scope': 'job' if reason or native else None,
        }
        return ClockAssessment('not_tested', 'not_claimed',
                               'unsupported' if reason else ('unverified' if native else 'pass'), evidence)

    def _require_point(self, utc: int) -> None:
        reason = self._reason(TimeRange(utc, utc + 1))
        if reason:
            raise ResearchError('unsupported_clock', reason)

    def to_engine(self, utc: int) -> datetime:
        """Encode an integer UTC second without projecting it into local time."""
        if type(utc) is not int:
            raise ResearchError('invalid_utc_second', 'an integer UTC second is required')
        try:
            result = _ENGINE_EPOCH + timedelta(seconds=utc)
        except OverflowError as exc:
            raise ResearchError('invalid_utc_second', 'UTC second is outside datetime range') from exc
        self._require_point(utc)
        return result

    def from_engine(self, value: datetime) -> int:
        """Decode UTC-naive seconds; aware or subsecond values are not canonical."""
        if not isinstance(value, datetime) or value.tzinfo is not None or value.microsecond:
            raise ResearchError('invalid_engine_time', 'a UTC-naive datetime in exact seconds is required')
        delta = value - _ENGINE_EPOCH
        utc = delta.days * 86400 + delta.seconds
        self._require_point(utc)
        return utc

    def offset_for_engine(self, value: datetime) -> float:
        """Resolve the declared historical offset at a UTC-naive engine instant."""
        utc = self.from_engine(value)
        return next(p.offset_seconds / 3600 for p in self.profile.broker_offset_schedule
                    if p.interval.start <= utc < p.interval.end)
