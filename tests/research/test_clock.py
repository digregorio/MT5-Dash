"""Catch shifted epochs, unsupported claims and silent clock-domain bypasses."""
from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta, timezone
import hashlib
from importlib import metadata, resources
import json
from pathlib import Path
import sys
from zoneinfo import TZPATH, ZoneInfo, ZoneInfoNotFoundError

import pytest

from services.research.clock import ICTClockPolicy
from services.research.contracts import (
    CalendarProfile, ClockProfile, OffsetPeriod, ResearchError, TimeRange,
    WeeklyOpenInterval, from_dict, to_jsonable,
)

MODES = ('native_input_parity', 'historical_verified')
UTC = timezone.utc
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def second(text):
    return int((datetime.fromisoformat(text).replace(tzinfo=UTC) - EPOCH).total_seconds())


def make_policy(mode='historical_verified', *, periods=None, start=0, end=86400,
                offset=0, calendar_zone='UTC', **changes):
    profile = ClockProfile('fixture-clock', 'UTC', tuple(periods) if periods is not None else
                           (OffsetPeriod(TimeRange(start, end), offset),),
                           'synthetic-schedule-v1', ('synthetic UTC epoch declaration',))
    profile = replace(profile, **changes)
    calendar = CalendarProfile('fixture-247', tuple(WeeklyOpenInterval(d, 0, 86400) for d in range(7)),
                               calendar_zone, (), ('synthetic 24/7 calendar declaration',))
    return ICTClockPolicy(profile, mode, calendar=calendar)


@pytest.fixture
def utc_zero_policy():
    return make_policy()


@pytest.fixture(scope='module')
def ny_oracle():
    # Missing resources are an environment ERROR, never a skip or native fallback.
    key = 'America/New_York'
    try:
        zone = ZoneInfo(key)
    except ZoneInfoNotFoundError as exc:
        pytest.fail(f'environment_blocked: timezone resource {key} unavailable: {exc}')
    for folder in TZPATH:
        path = Path(folder) / key
        if path.is_file():
            resource = {'provider': 'system-tzif', 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
            break
    else:
        try:
            data = resources.files('tzdata.zoneinfo').joinpath('America', 'New_York').read_bytes()
            resource = {'provider': 'tzdata', 'version': metadata.version('tzdata'),
                        'sha256': hashlib.sha256(data).hexdigest()}
        except (ImportError, FileNotFoundError, metadata.PackageNotFoundError) as exc:
            pytest.fail(f'environment_blocked: cannot identify oracle resource: {exc}')
    return zone, {'key': key, 'python': sys.version.split()[0], **resource}


def oracle_killzone(utc, zone):
    local = (EPOCH + timedelta(seconds=utc)).astimezone(zone)
    minute = local.hour * 60 + local.minute
    # Literal research definition, not imported from the native implementation.
    for name, lower, upper in (('asia_kz', 1080, 1260), ('london_kz', 120, 300),
                               ('ny_am_kz', 510, 660), ('ny_pm_kz', 780, 900)):
        if lower <= minute < upper:
            return name
    return None


def test_clock_utc_zero_contract(utc_zero_policy):
    assessment = utc_zero_policy.validate(TimeRange(0, 86400))
    assert assessment.native_parity == 'not_tested'
    assert assessment.operational_parity == 'not_claimed'
    assert assessment.historical_fidelity == 'pass'
    assert utc_zero_policy.to_engine(0) == datetime(1970, 1, 1)
    assert utc_zero_policy.from_engine(datetime(1970, 1, 1)) == 0
    assert utc_zero_policy.offset_for_engine(datetime(1970, 1, 1)) == 0.0
    assert assessment.evidence['assessment_kind'] == 'declared_clock_domain'


@pytest.mark.parametrize('mode', MODES)
@pytest.mark.parametrize('changes', [
    {'source_epoch_basis': 'unknown'}, {'source_epoch_basis': 'server'},
    {'evidence': ()}, {'evidence': (' ',)}, {'tzdata_fingerprint': ''},
])
def test_clock_refuses_undocumented_epochs_and_resources(mode, changes):
    policy = make_policy(mode, **changes)
    result = policy.validate(TimeRange(0, 86400))
    assert result.historical_fidelity == 'unsupported'
    assert result.evidence['code'] == 'unsupported_clock'
    assert result.evidence['reason']
    assert result.native_parity == 'not_tested'
    assert result.operational_parity == 'not_claimed'


@pytest.mark.parametrize('offset', [7200, -18000, 19800])
def test_historical_mode_rejects_nonzero_offset(offset):
    policy = make_policy(offset=offset)
    assert policy.validate(TimeRange(0, 86400)).historical_fidelity == 'unsupported'
    with pytest.raises(ResearchError, match='unsupported_clock'):
        policy.offset_for_engine(datetime(1970, 1, 1))


@pytest.mark.parametrize('calendar_zone', ['Europe/Helsinki', 'America/New_York', ''])
def test_historical_mode_rejects_non_utc_calendar(calendar_zone):
    assert make_policy(calendar_zone=calendar_zone).validate(TimeRange(0, 86400)).historical_fidelity == 'unsupported'


def test_clock_requires_calendar_evidence(utc_zero_policy):
    policy = replace(utc_zero_policy, calendar=replace(utc_zero_policy.calendar, evidence=()))
    assert policy.validate(TimeRange(0, 86400)).historical_fidelity == 'unsupported'


@pytest.mark.parametrize('mode', MODES)
@pytest.mark.parametrize('field_name', ['tzdata_fingerprint', 'timezone'])
@pytest.mark.parametrize('value', [None, 7, True, [], {}])
def test_clock_deserialized_invalid_metadata_is_a_controlled_refusal(mode, field_name, value):
    base = make_policy(mode)
    if field_name == 'tzdata_fingerprint':
        raw = to_jsonable(base.profile)
        raw[field_name] = value
        policy = replace(base, profile=from_dict(ClockProfile, raw))
    else:
        raw = to_jsonable(base.calendar)
        raw[field_name] = value
        policy = replace(base, calendar=from_dict(CalendarProfile, raw))
    assessment = policy.validate(TimeRange(0, 86400))
    assert assessment.historical_fidelity == 'unsupported'
    assert assessment.evidence['code'] == 'unsupported_clock'
    for action in (lambda: policy.to_engine(0), lambda: policy.from_engine(datetime(1970, 1, 1)),
                   lambda: policy.offset_for_engine(datetime(1970, 1, 1))):
        with pytest.raises(ResearchError, match='unsupported_clock'):
            action()


@pytest.mark.parametrize('mode', MODES)
@pytest.mark.parametrize('segments', [
    (), ((1, 100, 0),), ((0, 99, 0),),
    ((0, 40, 0), (41, 100, 0)), ((0, 60, 0), (50, 100, 0)),
    ((0, 100, 0), (0, 100, 0)), ((0, 100, True),), ((0, 100, 0.0),),
])
def test_clock_rejects_incomplete_or_ambiguous_schedule(mode, segments):
    periods = tuple(OffsetPeriod(TimeRange(a, b), offset) for a, b, offset in segments)
    assessment = make_policy(mode, periods=periods).validate(TimeRange(0, 100))
    assert assessment.historical_fidelity == 'unsupported'
    assert assessment.evidence['code'] == 'unsupported_clock'


def test_clock_schedule_is_half_open_sorted_and_not_globally_zero():
    periods = (OffsetPeriod(TimeRange(50, 100), 7200), OffsetPeriod(TimeRange(-100, 50), 0))
    native = make_policy('native_input_parity', periods=periods)
    assert native.offset_for_engine(datetime(1970, 1, 1, 0, 0, 49)) == 0
    assert native.offset_for_engine(datetime(1970, 1, 1, 0, 0, 50)) == 2
    assert native.validate(TimeRange(-100, 100)).historical_fidelity == 'unverified'
    historical = replace(native, mode='historical_verified')
    assert historical.validate(TimeRange(-100, 50)).historical_fidelity == 'pass'
    assert historical.validate(TimeRange(-100, 51)).historical_fidelity == 'unsupported'
    with pytest.raises(FrozenInstanceError):
        native.mode = 'historical_verified'


@pytest.mark.parametrize('mode,changes,instant', [
    ('native_input_parity', {'source_epoch_basis': 'server'}, 0),
    ('historical_verified', {'offset': 7200}, 0),
    ('historical_verified', {'calendar_zone': 'Europe/Helsinki'}, 0),
    ('native_input_parity', {}, 86400),
    ('historical_verified', {}, -1),
])
def test_clock_conversion_cannot_bypass_domain_validation(mode, changes, instant):
    policy = make_policy(mode, **changes)
    naive = (EPOCH + timedelta(seconds=instant)).replace(tzinfo=None)
    for action in (lambda: policy.to_engine(instant), lambda: policy.from_engine(naive),
                   lambda: policy.offset_for_engine(naive)):
        with pytest.raises(ResearchError, match='unsupported_clock'):
            action()


@pytest.mark.parametrize('value', [True, 0.0, '0', None])
def test_clock_bridge_rejects_noninteger_seconds(utc_zero_policy, value):
    with pytest.raises(ResearchError, match='invalid_utc_second'):
        utc_zero_policy.to_engine(value)


@pytest.mark.parametrize('value', [datetime(1970, 1, 1, tzinfo=UTC),
                                   datetime(1970, 1, 1, microsecond=1), '1970-01-01'])
def test_clock_bridge_rejects_noncanonical_engine_datetime(utc_zero_policy, value):
    for action in (utc_zero_policy.from_engine, utc_zero_policy.offset_for_engine):
        with pytest.raises(ResearchError, match='invalid_engine_time'):
            action(value)


def test_clock_bridge_is_strict_and_host_independent():
    policy = make_policy('native_input_parity', start=-86400, offset=19800)
    assert policy.to_engine(-1) == datetime(1969, 12, 31, 23, 59, 59)
    assert policy.from_engine(datetime(1969, 12, 31, 23, 59, 59)) == -1
    assert policy.offset_for_engine(datetime(1969, 12, 31, 23, 59, 59)) == 5.5
    with pytest.raises(ResearchError, match='invalid_utc_second'):
        make_policy('native_input_parity', start=10**30, end=10**30 + 2).to_engine(10**30)


@pytest.mark.parametrize('mode', MODES)
@pytest.mark.parametrize('start,end,supported', [
    (-62135596800, -62135596798, True),   # First two datetime seconds.
    (253402300798, 253402300800, True),   # Exclusive end is not itself consumed.
    (-62135596802, -62135596800, False),
    (253402300800, 253402300802, False),
    (-62135596801, -62135596799, False),  # Context crosses the lower bound.
    (253402300799, 253402300801, False),  # Tail crosses the upper bound.
    (1790000000000, 1790000000002, False),  # Milliseconds supplied as seconds.
    (10**30, 10**30 + 2, False),
])
def test_clock_assessment_rejects_unrepresentable_consumed_seconds(mode, start, end, supported):
    policy = make_policy(mode, start=start, end=end)
    assessment = policy.validate(TimeRange(start, end))
    if supported:
        assert assessment.historical_fidelity == ('pass' if mode == 'historical_verified' else 'unverified')
        for instant in (start, end - 1):
            assert policy.from_engine(policy.to_engine(instant)) == instant
    else:
        assert assessment.historical_fidelity == 'unsupported'
        assert assessment.evidence['code'] == 'unsupported_clock'
        assert 'datetime' in assessment.evidence['reason']


def test_clock_rejects_unknown_mode():
    with pytest.raises(ResearchError, match='unsupported_clock'):
        make_policy('automatic')


@pytest.mark.parametrize('start,transition,end,before,after', [
    ('2026-03-27', '2026-03-29T01:00:00', '2026-03-31', 7200, 10800),
    ('2026-10-23', '2026-10-25T01:00:00', '2026-10-27', 10800, 7200),
])
def test_native_mode_keeps_247_transition_bars(start, transition, end, before, after):
    a, switch, b = map(second, (start, transition, end))
    policy = make_policy('native_input_parity', periods=(OffsetPeriod(TimeRange(a, switch), before),
                         OffsetPeriod(TimeRange(switch, b), after)), calendar_zone='Europe/Helsinki')
    utc = list(range(a, b, 900))
    encoded = [policy.to_engine(t) for t in utc]
    assert len(encoded) == len(set(encoded)) == 384
    assert all(right - left == timedelta(minutes=15) for left, right in zip(encoded, encoded[1:]))
    assert [policy.from_engine(t) for t in encoded] == utc
    assert policy.offset_for_engine(policy.to_engine(switch - 1)) == before / 3600
    assert policy.offset_for_engine(policy.to_engine(switch)) == after / 3600
    result = policy.validate(TimeRange(a, b))
    assert result.historical_fidelity == 'unverified'
    assert result.evidence['code'] == 'historical_clock_approximation'
    assert result.evidence['blocking_scope'] == 'job'
    assert result.evidence['interval'] == {'start': a, 'end': b, 'schema_version': 1}
    assert result.native_parity == 'not_tested'


def test_clock_assessment_preserves_frozen_evidence():
    result = make_policy('native_input_parity', offset=7200).validate(TimeRange(0, 100))
    evidence = to_jsonable(result.evidence)
    assert evidence['mode'] == 'native_input_parity'
    assert evidence['clock_profile_id'] == 'fixture-clock'
    assert evidence['calendar_profile_id'] == 'fixture-247'
    assert evidence['source_epoch_basis'] == 'UTC'
    assert evidence['schedule'][0]['offset_seconds'] == 7200
    assert evidence['clock_evidence'] == ['synthetic UTC epoch declaration']
    assert evidence['calendar_evidence'] == ['synthetic 24/7 calendar declaration']
    assert evidence['tzdata_fingerprint'] == 'synthetic-schedule-v1'
    with pytest.raises(TypeError):
        result.evidence['mode'] = 'historical_verified'


def test_clock_oracle_resource_is_identified(ny_oracle, record_testsuite_property):
    _, resource = ny_oracle
    assert len(resource['sha256']) == 64
    record_testsuite_property('ict_clock_oracle', json.dumps(resource, sort_keys=True))


@pytest.mark.parametrize('offset,mode,fidelity', [(0, 'historical_verified', 'pass'),
                                                  (7200, 'native_input_parity', 'unverified')])
def test_clock_oracle_distinguishes_three_claims(ny_oracle, offset, mode, fidelity):
    from services.trade_enrichment import killzone_label
    zone, _ = ny_oracle
    instant = second('2026-01-05T14:00:00')  # 09:00 NY; offset subtraction instead makes 07:00 NY.
    policy = make_policy(mode, start=instant, end=instant + 1, offset=offset)
    expected = oracle_killzone(instant, zone)
    assert expected == 'ny_am_kz'
    observed = killzone_label(policy.to_engine(instant), policy.offset_for_engine(policy.to_engine(instant)))
    assert observed == ('ny_am_kz' if offset == 0 else None)
    result = policy.validate(TimeRange(instant, instant + 1))
    assert result.historical_fidelity == fidelity
    assert result.native_parity == 'not_tested'
    assert result.operational_parity == 'not_claimed'


@pytest.mark.parametrize('day', ['2026-01-05', '2026-03-08', '2026-03-29',
                                 '2026-07-06', '2026-10-25', '2026-11-01'])
def test_zero_offset_killzone_boundaries_match_independent_oracle(ny_oracle, day):
    from services.trade_enrichment import killzone_label
    zone, _ = ny_oracle
    start = second(day)
    policy = make_policy(start=start, end=start + 86400)
    for instant in range(start, start + 86400, 60):
        engine_time = policy.to_engine(instant)
        assert killzone_label(engine_time, policy.offset_for_engine(engine_time)) == oracle_killzone(instant, zone)


def calendar_oracle(epochs, bars, offset):
    # Group real instants by an explicitly declared fixed-offset calendar.
    dates, weeks = {}, {}
    local_zone = timezone(timedelta(seconds=offset))
    for instant, bar in zip(epochs, bars, strict=True):
        local = (EPOCH + timedelta(seconds=instant)).astimezone(local_zone)
        dates.setdefault(local.date(), []).append(bar)
        iso = local.isocalendar()
        weeks.setdefault((iso.year, iso.week), []).append(bar)
    expected = {}
    for groups, high_name, low_name in ((dates, 'PDH', 'PDL'), (weeks, 'PWH', 'PWL')):
        previous = groups[sorted(groups)[-2]]
        expected[high_name] = max(bar['high'] for bar in previous)
        expected[low_name] = min(bar['low'] for bar in previous)
    return expected


@pytest.mark.parametrize('offset', [0, 7200])
def test_clock_calendar_references_use_declared_calendar_not_killzone_shift(offset):
    from services.ict.engine import reference_levels
    start, end = second('2026-01-01'), second('2026-01-20')
    policy = make_policy('historical_verified' if offset == 0 else 'native_input_parity',
                         start=start, end=end, offset=offset,
                         calendar_zone='UTC' if offset == 0 else 'Etc/GMT-2')
    epochs = list(range(start, end, 3600))
    bars = [{'time': policy.to_engine(t).isoformat(), 'high': i + 10., 'low': i + 1.}
            for i, t in enumerate(epochs)]
    expected = calendar_oracle(epochs, bars, offset)
    actual = reference_levels(bars, offset / 3600)
    assert {name: value['price'] for name, value in actual.items()} == expected
    if offset:
        shifted = [{**bar, 'time': (datetime.fromisoformat(bar['time']) + timedelta(seconds=offset)).isoformat()}
                   for bar in bars]
        wrong = reference_levels(shifted, offset / 3600)
        assert {name: value['price'] for name, value in wrong.items()} != expected


@pytest.mark.parametrize('timeframe,duration', [('M5', 300), ('M15', 900), ('H1', 3600), ('H4', 14400)])
def test_clock_close_time_matches_independent_utc_duration(timeframe, duration):
    from services.ict.engine import _close_time
    instant = second('2026-03-29T00:45:00')
    policy = make_policy(start=instant, end=instant + duration + 1)
    close = _close_time({'time': policy.to_engine(instant).isoformat()}, timeframe)
    assert policy.from_engine(close) == instant + duration
