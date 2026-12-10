"""DST normalization uses the real replay; pinned indicators isolate exit policy.

Breaks caught: a second/restarted replay, opening-time events, scored carry-in or
tail entries, invented open R, weakened warm-up, config/identity leakage, or a
normalizer silently accepting invalid risk, coverage, or unclosed input.
"""
from dataclasses import replace
from datetime import datetime, timezone
import math
from pathlib import Path
import subprocess
import sys

import pytest

from services import dema_supertrend_indicators as native
from services.research.contracts import (
    AdapterInput, Bar, EventTime, InstrumentKey, ResearchError, SeriesData,
    SeriesKey, TimeRange, canonical_json,
)
from tests.research.helpers import START, descriptor

STEP = 900
CONFIG = {'dema_length': 4}


def _adapter():
    from services.research.adapters.dst import DSTAdapter
    return DSTAdapter()


def _bars(prices):
    return tuple(Bar(START + i * STEP, p, p + .4, p - .4, p,
                     1, None, 0, START + i * STEP) for i, p in enumerate(prices))


def _trend_bars():
    # Nonempty native fixture: four length-4 trades (three closed, one open),
    # and a real length-200 trade. No indicators or trades are fabricated.
    return _bars([100.] * 420 + [100 - 3*i for i in range(1, 9)]
                 + [76 + 5*i for i in range(1, 30)]
                 + [221 - 7*i for i in range(1, 25)]
                 + [53 + 9*i for i in range(1, 15)])


def _input(bars=None, *, start_index=420, end_index=None, source='Broker',
           variant='v1', timeframe='M15'):
    from services.research.contracts import CoverageReport
    bars = _trend_bars() if bars is None else bars
    end_index = len(bars) if end_index is None else end_index
    desc = descriptor(server=source)
    key = SeriesKey(desc.source.source_uid, 'GOLD', timeframe)
    end = bars[-1].open_time_utc + STEP
    coverage = CoverageReport(key, TimeRange(START, end), end, 'complete',
                              len(bars), bars[0].open_time_utc, bars[-1].open_time_utc)
    series = SeriesData(key, bars, desc.instrument, desc.clock, desc.calendar, coverage)
    return AdapterInput(InstrumentKey(key.source_uid, key.broker_symbol), 'GOLD', variant,
                        {timeframe: series},
                        TimeRange(START + start_index*STEP, START + end_index*STEP),
                        end, aliases=desc.aliases)


def _native_rows(bars):
    return [dict(time=datetime.fromtimestamp(b.open_time_utc, timezone.utc)
                 .replace(tzinfo=None).isoformat(), open=b.open, high=b.high,
                 low=b.low, close=b.close) for b in bars]


def _native_run(data, **config):
    return native.run_backtest(_native_rows(next(iter(data.series.values())).bars),
                               symbol=data.symbol, **config)


def _close_time(value):
    return int(datetime.fromisoformat(value).replace(tzinfo=timezone.utc).timestamp()) + STEP


def _pin_policy(monkeypatch, *, stop_and_flip=False, zero_stop=None):
    bars = list(_bars([100, 100, 100, 90, 110, 90, 110, 112]))
    bars[6] = replace(bars[6], high=151)
    if stop_and_flip:
        bars[4] = replace(bars[4], high=151)
    points = [native.SupertrendPoint(1, 50, 50, 150, False) for _ in bars]
    for index, direction in ((3, -1), (4, 1), (5, -1), (6, 1)):
        dn = zero_stop if index == 3 and zero_stop is not None else 150
        points[index] = native.SupertrendPoint(direction, 50 if direction == 1 else dn,
                                               50, dn, True)
    # The real indicators are pure, causal and have no I/O. Only their outputs
    # are pinned, as in the existing policy suite; the native replay stays real.
    monkeypatch.setattr(native, 'dema', lambda closes, length: [100.] * len(closes))
    monkeypatch.setattr(native, 'supertrend', lambda rows, *args: points[:len(rows)])
    return tuple(bars)


@pytest.mark.parametrize('length, expected_count', [(4, 4), (200, 1)])
def test_dst_adapter_matches_native_trade_fields(length, expected_count):
    data = _input()
    direct = _native_run(data, dema_length=length)
    result = _adapter().run(data, {'dema_length': length})
    assert len(result.records) == len(direct['trades']) == expected_count
    for record, trade in zip(result.records, direct['trades'], strict=True):
        assert (record.direction, record.entry, record.initial_stop, record.exit) == (
            trade['direction'], trade['entry_price'], trade['stop_loss'], trade['exit_price'])
        assert record.entry_time_utc == record.decision_time_utc == _close_time(trade['entry_time'])
        assert record.native_status == trade['exit_reason']
        assert record.path == 'native' and record.series == data.series['M15'].key
        if trade['exit_price'] is None:
            assert record.status == 'open' and record.gross_r is None
            assert record.exit_event is None and record.exit_time_utc is None
        else:
            assert record.status == 'closed' and record.gross_r == trade['profit_r']
    assert result.clock_assessment is None
    assert 'stats' not in result.diagnostics  # native buckets aren't final metrics
    canonical_json(result)


def test_open_trade_is_not_a_zero_return_trade():
    result = _adapter().run(_input(), CONFIG)
    opened = [r for r in result.records if r.status == 'open']
    assert len(opened) == 1 and opened[0].gross_r is None and opened[0].exit is None
    assert opened[0].native_status == 'end_of_data'
    assert opened[0].sample_status == 'eligible'


def test_replay_is_called_once_with_complete_history(monkeypatch):
    data = _input(end_index=460)
    original = native.run_backtest
    calls = []

    def counted(rows, **kwargs):
        calls.append((len(rows), kwargs))
        return original(rows, **kwargs)

    monkeypatch.setattr(native, 'run_backtest', counted)
    result = _adapter().run(data, CONFIG)
    assert len(result.records) == 4
    assert calls == [(495, dict(symbol='GOLD', dema_length=4, atr_period=12,
                                atr_multiplier=3.0, exit_mode='flip', min_hold_bars=0))]


def test_carry_in_blocks_entries_without_becoming_scored_trade(monkeypatch):
    bars = _pin_policy(monkeypatch)
    data = _input(bars, start_index=5, end_index=6)
    direct = _native_run(data, dema_length=2, atr_period=2, exit_mode='stop_only')
    result = _adapter().run(data, {'dema_length': 2, 'atr_period': 2, 'exit_mode': 'stop_only'})
    eligible_times = [_close_time(t['entry_time']) for t in direct['trades']
                      if data.evaluation.start <= _close_time(t['entry_time']) < data.evaluation.end]
    assert [r.entry_time_utc for r in result.records if r.sample_status == 'eligible'] == eligible_times == []
    assert result.counters['carry_in'] == 1
    assert result.records[0].sample_status == 'carry_in'
    assert result.records[0].native_status == 'stop_loss'
    assert result.records[0].gross_r == -1
    assert len(result.records) == len(direct['trades']) == 2
    assert result.diagnostics['continuous_replay'] is True
    # A boundary restart WOULD enter at the next flip: explicitly distinguish it.
    # Demonstrate the prohibited reset with aligned pinned points; replay stays real.
    aligned = [native.SupertrendPoint(-1, 150, 50, 150, True),
               native.SupertrendPoint(1, 50, 50, 150, True),
               native.SupertrendPoint(1, 50, 50, 150, False)]
    monkeypatch.setattr(native, 'supertrend', lambda rows, *args: aligned[:len(rows)])
    restarted = native.run_backtest(_native_rows(bars[5:]), symbol='GOLD', dema_length=2)
    assert restarted['trades']  # unlike the continuous replay's scored cohort


def test_stop_wins_over_flip_with_intrabar_interval_and_same_bar_reversal(monkeypatch):
    data = _input(_pin_policy(monkeypatch, stop_and_flip=True), start_index=3)
    result = _adapter().run(data, {'dema_length': 2, 'atr_period': 2})
    short, long = result.records[:2]
    assert (short.exit, short.native_status, short.gross_r) == (150, 'stop_loss', -1)
    assert short.exit_event == EventTime(START + 4*STEP, START + 5*STEP)
    assert short.exit_time_utc is None
    assert long.direction == 'long'
    assert long.entry_event == EventTime(START + 5*STEP, START + 5*STEP)


def test_flip_exit_and_entry_use_bar_close_not_indicator_open(monkeypatch):
    data = _input(_pin_policy(monkeypatch), start_index=3)
    short, long = _adapter().run(data, {'dema_length': 2, 'atr_period': 2}).records[:2]
    assert short.entry_event == short.decision_event == EventTime(START + 4*STEP, START + 4*STEP)
    assert short.exit_time_utc == START + 5*STEP
    assert short.exit_event == long.entry_event == EventTime(START + 5*STEP, START + 5*STEP)


def test_tail_decisions_are_preserved_but_never_scored():
    result = _adapter().run(_input(end_index=459), CONFIG)
    assert [r.sample_status for r in result.records] == ['eligible', 'eligible', 'outside', 'outside']
    assert result.records[1].exit_time_utc > START + 459*STEP
    assert result.records[-1].status == 'open' and result.records[-1].reason == 'tail_decision'


@pytest.mark.parametrize('offset, expected', [(0, 'eligible'), (-1, 'outside')])
def test_exact_entry_at_half_open_end_is_excluded(offset, expected):
    data = _input()
    entry = START + 421*STEP
    data = replace(data, evaluation=TimeRange(entry, entry + 1) if offset == 0
                   else TimeRange(entry-1, entry))
    record = _adapter().run(data, CONFIG).records[0]
    assert record.sample_status == expected


def test_prefix_entries_have_no_future_and_stable_ids():
    full = _input()
    prefix_bars = full.series['M15'].bars[:459]
    prefix = _input(prefix_bars)
    before = _adapter().run(prefix, CONFIG).records
    after = _adapter().run(full, CONFIG).records
    assert len(before) == 2
    fields = lambda r: (r.record_id, r.opportunity_id, r.decision_event, r.entry_event,
                        r.entry, r.initial_stop, r.direction, r.tags)
    assert [fields(r) for r in before] == [fields(r) for r in after[:2]]
    assert before[-1].status == 'open' and after[1].status == 'closed'


def test_default_requirements_demand_399_context_bars_not_convergence():
    requirements = _adapter().requirements({})
    assert requirements.required == ('M15',) and requirements.optional == ()
    assert dict(requirements.min_context_bars) == {'M15': 399}
    assert requirements.paths == ('native',)
    result = _adapter().run(_input(), {})
    assert result.diagnostics['resolved_config'] == dict(timeframe='M15', dema_length=200,
        atr_period=12, atr_multiplier=3.0, exit_mode='flip', min_hold_bars=0)
    assert result.diagnostics['initialization']['convergence'] == 'not_claimed'
    assert result.diagnostics['initialization']['required_context_bars'] == 399


def test_398_bars_cannot_warm_up_dema_200():
    with pytest.raises(ResearchError, match='insufficient_context'):
        _adapter().run(_input(start_index=398), {})
    assert _adapter().run(_input(start_index=399), {}).records


def test_context_is_counted_not_approximated_by_duration():
    data = _input()
    series = data.series['M15']
    sparse = replace(series, bars=series.bars[:398] + series.bars[420:])
    with pytest.raises(ResearchError, match='insufficient_context'):
        _adapter().run(replace(data, series={'M15': sparse}), {})


@pytest.mark.parametrize('config', [dict(unknown=1), dict(timeframe='M1'),
    dict(dema_length=0), dict(dema_length=True), dict(dema_length=2.5),
    dict(atr_period=0), dict(atr_period=True), dict(atr_multiplier=0),
    dict(atr_multiplier=math.inf), dict(atr_multiplier='3'), dict(atr_multiplier=True),
    dict(exit_mode='other'), dict(min_hold_bars=-1), dict(min_hold_bars=False)])
def test_invalid_parameters_are_domain_errors(config):
    with pytest.raises(ResearchError):
        _adapter().requirements(config)


@pytest.mark.parametrize('config', [dict(exit_mode='stop_only'), dict(min_hold_bars=3)])
def test_exit_policy_parameters_reach_native_replay(monkeypatch, config):
    data = _input(_pin_policy(monkeypatch), start_index=3)
    direct = _native_run(data, dema_length=2, atr_period=2, **config)
    records = _adapter().run(data, {'dema_length': 2, 'atr_period': 2, **config}).records
    assert len(records) == len(direct['trades'])
    assert [(r.entry, r.exit, r.native_status) for r in records] == [
        (t['entry_price'], t['exit_price'], t['exit_reason']) for t in direct['trades']]


@pytest.mark.parametrize('stop', [0, 90])
def test_zero_native_risk_is_invalid_not_a_breakeven(monkeypatch, stop):
    data = _input(_pin_policy(monkeypatch, zero_stop=stop), start_index=3)
    record = _adapter().run(data, {'dema_length': 2, 'atr_period': 2}).records[0]
    assert record.status == 'invalid' and record.reason == 'invalid_risk'
    assert record.native_status == 'stop_loss' and record.gross_r is None


def test_ids_bind_physical_source_variant_and_path_not_alias():
    adapter = _adapter()
    first = adapter.run(_input(), CONFIG).records[0]
    other_source = adapter.run(_input(source='Other'), CONFIG).records[0]
    other_variant = adapter.run(_input(variant='v2'), CONFIG).records[0]
    other_alias = adapter.run(replace(_input(), aliases={'GOLD': 'changed'}), CONFIG).records[0]
    assert first.record_id != other_source.record_id != other_variant.record_id
    assert first.opportunity_id == other_variant.opportunity_id
    assert first.record_id == other_alias.record_id
    assert len(first.record_id) == 64


def test_missing_required_timeframe_is_not_replaced_with_other_series():
    with pytest.raises(ResearchError, match='missing_series'):
        _adapter().run(_input(timeframe='M5'), CONFIG)


@pytest.mark.parametrize('defect, code', [('duplicate', 'invalid_series'),
    ('unsorted', 'invalid_series'), ('unclosed', 'unclosed_bar'), ('invalid', 'invalid_ohlc')])
def test_malformed_or_unclosed_series_is_not_replayed(defect, code):
    data = _input()
    series = data.series['M15']
    bars = list(series.bars)
    if defect == 'duplicate':
        bars[1] = bars[0]
    elif defect == 'unsorted':
        bars[0], bars[1] = bars[1], bars[0]
    elif defect == 'unclosed':
        data = replace(data, data_end_utc=data.data_end_utc-1,
                       evaluation=TimeRange(data.evaluation.start, data.evaluation.end-STEP))
    else:
        bars[0] = replace(bars[0], high=bars[0].low-1)
    with pytest.raises(ResearchError, match=code):
        _adapter().run(replace(data, series={'M15': replace(series, bars=tuple(bars))}), CONFIG)


def test_incomplete_coverage_is_blocking_scoped_quality_not_silent_success():
    data = _input()
    series = data.series['M15']
    partial = replace(series.coverage, status='partial', reasons=('unexpected_gap',))
    result = _adapter().run(replace(data, series={'M15': replace(series, coverage=partial)}), CONFIG)
    assert result.records
    issue, = result.quality
    assert issue.severity == 'blocking' and issue.code == 'incomplete_coverage'
    assert issue.scope.series == series.key and issue.scope.path == 'native'
    assert issue.scope.variant_id == 'v1' and issue.scope.strategy_id == 'dst'
    assert issue.evidence['reasons'] == ('unexpected_gap',)
    assert issue.interval is None  # no unproved causal bound


@pytest.mark.parametrize('defect, expected_errors', [
    ('old_window', ('evaluation_outside_coverage', 'evaluation_beyond_closed_at')),
    ('evaluation_end', ('evaluation_outside_coverage',)),
    ('context', ('replay_outside_coverage',)),
    ('tail', ('replay_outside_coverage',)),
    ('replay_watermark', ('replay_beyond_closed_at',)),
    ('evaluation_watermark', ('evaluation_beyond_closed_at',)),
])
def test_complete_coverage_cannot_certify_unaudited_dependencies(defect, expected_errors):
    # Break caught: trusting status='complete' for a different interval/closure
    # evidence. Keep the report legitimate for its own interval and replay real.
    data = _input()
    series = data.series['M15']
    coverage = series.coverage
    end = coverage.requested.end
    if defect == 'old_window':
        data = replace(data, evaluation=TimeRange(end+STEP, end+10*STEP),
                       data_end_utc=end+10*STEP)
    elif defect == 'evaluation_end':
        data = replace(data, evaluation=TimeRange(data.evaluation.start, end+1),
                       data_end_utc=end+1)
        coverage = replace(coverage, closed_at_utc=end+1)
    elif defect == 'context':
        coverage = replace(coverage, requested=TimeRange(START+STEP, end))
    elif defect == 'tail':
        data = replace(data, evaluation=TimeRange(data.evaluation.start, START+459*STEP))
        coverage = replace(coverage, requested=TimeRange(START, START+459*STEP))
    elif defect == 'replay_watermark':
        data = replace(data, evaluation=TimeRange(data.evaluation.start, START+459*STEP))
        coverage = replace(coverage, closed_at_utc=end-1)
    else:
        data = replace(data, evaluation=TimeRange(data.evaluation.start, end+STEP),
                       data_end_utc=end+STEP)
        coverage = replace(coverage, requested=TimeRange(START, end+STEP))
    data = replace(data, series={'M15': replace(series, coverage=coverage)})

    result = _adapter().run(data, CONFIG)

    assert len(result.records) == 4  # retain native replay for audit, not scoring
    issue, = result.quality
    assert issue.code == 'incomplete_coverage' and issue.severity == 'blocking'
    assert issue.evidence['status'] == 'complete'  # never rewrite upstream evidence
    assert issue.evidence['dependency_errors'] == expected_errors
    assert issue.scope.series == series.key and issue.scope.path == 'native'
    assert issue.scope.variant_id == 'v1' and issue.scope.strategy_id == 'dst'
    assert issue.interval is None  # initialization/tail influence is job-wide
    canonical_json(result)


def test_later_input_watermark_does_not_invalidate_fully_audited_dependencies():
    data = _input()
    data = replace(data, data_end_utc=data.data_end_utc+10*STEP)
    result = _adapter().run(data, CONFIG)
    assert len(result.records) == 4 and result.quality == ()


def test_dst_import_has_no_operational_dependencies():
    code = '''
import importlib.abc, sys
class Block(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname in ('MetaTrader5', 'config') or fullname.startswith(('api.', 'services.operational_', 'services.storage.', 'services.ai.', 'services.backtest.')) or 'worker' in fullname or 'training' in fullname:
            raise RuntimeError('forbidden import: ' + fullname)
sys.meta_path.insert(0, Block())
from services.research.adapters.dst import DSTAdapter
assert DSTAdapter().requirements({}).required == ('M15',)
'''
    probe = subprocess.run([sys.executable, '-B', '-c', code], capture_output=True, text=True)
    assert probe.returncode == 0, probe.stderr


def test_implementation_roots_include_adapter_and_native_engine():
    files = _adapter().implementation_files()
    assert Path(native.__file__).resolve() in files
    assert any(path.name == 'dst.py' for path in files)
    assert all(path.is_file() for path in files)


@pytest.mark.parametrize('timeframe, duration', [('M5', 300), ('M15', 900),
                                                ('H1', 3600), ('H4', 14400)])
def test_configured_timeframe_controls_actual_event_close(timeframe, duration):
    data = _input(timeframe=timeframe)
    series = data.series[timeframe]
    bars = tuple(replace(b, open_time_utc=START + i*duration,
                         source_time_raw=START + i*duration)
                 for i, b in enumerate(series.bars))
    end = START + len(bars)*duration
    coverage = replace(series.coverage, requested=TimeRange(START, end),
                       closed_at_utc=end, last_utc=bars[-1].open_time_utc)
    data = replace(data, series={timeframe: replace(series, bars=bars, coverage=coverage)},
                   evaluation=TimeRange(START+420*duration, end), data_end_utc=end)
    result = _adapter().run(data, {**CONFIG, 'timeframe': timeframe})
    assert len(result.records) == 4
    assert result.records[0].entry_time_utc == START + 421*duration


def test_flat_series_with_sufficient_context_has_no_invented_trades():
    result = _adapter().run(_input(_bars([100.] * 450)), {})
    assert result.records == () and result.counters['eligible'] == 0
    assert result.quality == ()


def test_context_trade_closed_before_window_is_not_counted_as_carry_in():
    result = _adapter().run(_input(start_index=450), CONFIG)
    assert [r.sample_status for r in result.records] == ['outside', 'carry_in', 'eligible', 'eligible']
    assert result.counters['carry_in'] == 1
    assert result.records[0].reason == 'context_trade'
