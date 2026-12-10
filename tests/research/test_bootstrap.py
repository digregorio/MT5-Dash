"""Catch wrong UTC grids, independent draws, survivor means and overflow."""
from dataclasses import replace
from datetime import datetime, timezone
import importlib
import random

import pytest

from services.research.contracts import (
    BootstrapResult, EventTime, ResearchError, SeriesKey, TimeRange, WeeklyBlocks,
    canonical_json, from_dict, to_jsonable,
)
from tests.research.cost_fixture import KEY
from tests.research.evaluation_fixture import DAY, WEEK, protocol, record

MON = 1782086400  # 2026-06-22 Monday 00:00 UTC
GROUP = canonical_json(['fixture', 'base', 'main', 'baseline'])
SERIES = canonical_json(KEY)


def api():
    return importlib.import_module('services.research.evaluation')


def pweeks(count=2, **changes):
    return protocol(**(dict(development=TimeRange(MON-WEEK, MON),
                           holdout=TimeRange(MON, MON+count*WEEK), embargo_seconds=0) | changes))


def one_leaf(blocks):
    return blocks.groups[GROUP]['by_series'][SERIES]


def manual_blocks(counts=(2, 1), sums=(4, -1)):
    leaf = dict(closed_count=sum(counts), assigned_count=sum(counts),
                nonempty_weeks=sum(c > 0 for c in counts), counts=counts, net_sums_r=sums,
                net_observed_counts=counts, ambiguous_record_ids=(), reasons=())
    return WeeklyBlocks((MON, MON+WEEK), {GROUP: {
        'dimensions': dict(strategy_id='fixture', variant_id='base', path='main', scenario='baseline'),
        'by_series': {SERIES: dict(leaf, series=to_jsonable(KEY))},
        'pooled_trade_diagnostic': leaf}}, ())


def stub_draws(monkeypatch, values):
    class FixedRandom:
        def __init__(self, seed):
            self.values = iter(values)

        def randrange(self, n):
            value = next(self.values)
            assert 0 <= value < n
            return value
    monkeypatch.setattr(random, 'Random', FixedRandom)


def test_cross_week_trade_belongs_only_to_entry_week():
    row = record('cross', decision=MON+6*DAY, entry=MON+WEEK, exit=MON+2*WEEK)
    leaf = one_leaf(api().weekly_blocks([row], pweeks()))
    assert leaf['counts'] == (0, 1)
    assert leaf['net_sums_r'] == (0, 2)


def test_interval_spanning_monday_has_no_forced_week():
    row = record('ambiguous', decision=MON+6*DAY,
                 entry=EventTime(MON+WEEK-60, MON+WEEK+60), exit=MON+WEEK+120)
    blocks = api().weekly_blocks([row], pweeks(resamples=3))
    leaf = one_leaf(blocks)
    assert leaf['closed_count'] == 1
    assert leaf['assigned_count'] == 0
    assert leaf['counts'] == (0, 0)
    assert leaf['ambiguous_record_ids'] == ('ambiguous',)
    assert blocks.ambiguous_record_ids == ('ambiguous',)
    result = api().bootstrap_expectancy(blocks, pweeks(resamples=3))
    assert result.intervals[GROUP]['by_series'][SERIES]['lower_r'] is None
    assert result.invalid[GROUP]['by_series'][SERIES] == 3


def test_partial_and_empty_weeks_remain_in_grid():
    p = pweeks(holdout=TimeRange(MON+2*DAY, MON+16*DAY))
    blocks = api().weekly_blocks([record('middle', decision=MON+WEEK, entry=MON+WEEK+1)], p)
    assert blocks.weeks == (MON, MON+WEEK, MON+2*WEEK)
    assert one_leaf(blocks)['counts'] == (0, 1, 0)


@pytest.mark.parametrize('start,end,expected', [
    (-1, 1, (-259200,)), (-259201, -259200, (-864000,)),
    (MON, MON+1, (MON,)), (MON, MON+WEEK, (MON,)),
])
def test_epoch_arithmetic_handles_negative_and_exact_monday_ranges(start, end, expected):
    p = protocol(development=TimeRange(start-2, start), holdout=TimeRange(start, end), embargo_seconds=0)
    assert api().weekly_blocks([], p).weeks == expected


def test_bootstrap_uses_trade_weighted_ratio_not_weekly_mean(monkeypatch):
    stub_draws(monkeypatch, (0, 0, 1, 1, 0, 1))
    result = api().bootstrap_expectancy(manual_blocks(), pweeks(resamples=3))
    assert result.indices == ((0, 0), (1, 1), (0, 1))
    leaf = result.intervals[GROUP]['by_series'][SERIES]
    assert leaf['expectancy_r'] == pytest.approx(1)
    assert leaf['lower_r'] == pytest.approx(-.9)
    assert leaf['upper_r'] == pytest.approx(1.95)
    assert result.valid[GROUP]['by_series'][SERIES] == 3


def test_bootstrap_uses_common_weeks_across_symbols_and_scenarios(monkeypatch):
    other = SeriesKey('other-feed', 'OTHER', 'M15')
    rows = []
    for key, name, gross in ((KEY, 'a', 2), (other, 'b', -1)):
        for scenario in ('baseline', 'stress'):
            for i in range(2):
                rows.append(record(name+str(i), series=key, scenario=scenario,
                                   decision=MON+i*WEEK, entry=MON+i*WEEK+1, gross_r=gross))
    p = pweeks(resamples=3)
    blocks = api().weekly_blocks(rows, p)
    stub_draws(monkeypatch, (0, 0, 1, 1, 0, 1))  # Exhausted if redrawn for any series or scenario.
    result = api().bootstrap_expectancy(blocks, p)
    assert len(result.indices) == 3
    assert len(result.intervals) == 2
    for group in result.intervals:
        assert len(result.intervals[group]['by_series']) == 2
        assert result.intervals[group]['pooled_trade_diagnostic']['expectancy_r'] == .5
        assert result.valid[group]['pooled_trade_diagnostic'] + result.invalid[group]['pooled_trade_diagnostic'] == 3


def test_same_seed_is_repeatable_and_does_not_mutate_global_rng():
    before = random.getstate()
    p = pweeks(resamples=23)
    a = api().bootstrap_expectancy(manual_blocks(), p)
    b = api().bootstrap_expectancy(manual_blocks(), p)
    assert canonical_json(a) == canonical_json(b)
    assert random.getstate() == before
    assert len(a.indices) == 23 and all(len(row) == 2 for row in a.indices)
    assert canonical_json(from_dict(BootstrapResult, to_jsonable(a))) == canonical_json(a)


def test_no_trade_draw_is_invalid_not_zero(monkeypatch):
    stub_draws(monkeypatch, (0, 0, 1, 1, 0, 1))
    p = pweeks(resamples=3, min_valid_resample_fraction=1)
    result = api().bootstrap_expectancy(manual_blocks((0, 1), (0, -1)), p)
    assert result.valid[GROUP]['by_series'][SERIES] == 2
    assert result.invalid[GROUP]['by_series'][SERIES] == 1
    assert result.intervals[GROUP]['by_series'][SERIES]['lower_r'] is None
    assert 'insufficient_valid_resamples' in result.reasons[GROUP]['by_series'][SERIES]


@pytest.mark.parametrize('kind,reason', [
    ('missing_net', 'unknown_cost_or_net_r'), ('incoherent', 'inconsistent_net_r'),
    ('missing_provenance', 'incomplete_cost_provenance'), ('risk', 'invalid_initial_risk'),
    ('gross', 'unknown_gross_r'), ('noneligible', 'invalid_closed_sample'),
])
def test_incomplete_original_net_sample_cannot_bootstrap_survivors(kind, reason):
    good = record('good', decision=MON, entry=MON+1)
    bad = record('bad', decision=MON+WEEK, entry=MON+WEEK+1)
    if kind == 'missing_net':
        bad = replace(bad, net_r=None)
    elif kind == 'incoherent':
        bad = replace(bad, net_r=999)
    elif kind == 'missing_provenance':
        bad = replace(bad, resolved_rule=replace(bad.resolved_rule, rates={}))
    else:
        changes = {'risk': {'initial_stop': 100}, 'gross': {'gross_r': float('nan')},
                   'noneligible': {'sample_status': 'censored'}}[kind]
        bad = replace(bad, trade=replace(bad.trade, **changes))
    p = pweeks(resamples=7)
    blocks = api().weekly_blocks([good, bad], p)
    leaf = one_leaf(blocks)
    assert leaf['closed_count'] == 2
    assert reason in leaf['reasons']
    result = api().bootstrap_expectancy(blocks, p)
    assert result.valid[GROUP]['by_series'][SERIES] == 0
    assert result.invalid[GROUP]['by_series'][SERIES] == 7
    assert result.intervals[GROUP]['by_series'][SERIES]['expectancy_r'] is None
    canonical_json(result)


def test_nonfinite_or_overflow_has_null_with_reason():
    rows = [record(str(i), decision=MON, entry=MON+1, gross_r=1e308) for i in range(2)]
    p = pweeks(resamples=3)
    blocks = api().weekly_blocks(rows, p)
    assert one_leaf(blocks)['net_sums_r'][0] is None
    result = api().bootstrap_expectancy(blocks, p)
    assert 'numeric_overflow' in result.reasons[GROUP]['by_series'][SERIES]
    assert result.intervals[GROUP]['by_series'][SERIES]['lower_r'] is None
    canonical_json(blocks)
    canonical_json(result)


@pytest.mark.parametrize('mutation', ['length', 'negative', 'bool', 'observed', 'assigned', 'nonempty',
                                     'empty_sum', 'nan', 'dimensions', 'pool', 'grid'])
def test_invalid_weekly_blocks_are_rejected(mutation):
    raw = to_jsonable(manual_blocks((0, 1), (0, -1)))
    leaf = raw['groups'][GROUP]['by_series'][SERIES]
    if mutation == 'length': leaf['counts'] = [1]
    elif mutation == 'negative': leaf['counts'] = [-1, 2]
    elif mutation == 'bool': leaf['closed_count'] = True
    elif mutation == 'observed': leaf['net_observed_counts'] = [1, 1]
    elif mutation == 'assigned': leaf['assigned_count'] = 2
    elif mutation == 'nonempty': leaf['nonempty_weeks'] = 2
    elif mutation == 'empty_sum': leaf['net_sums_r'][0] = 9
    elif mutation == 'nan': leaf['net_sums_r'][1] = float('nan')
    elif mutation == 'dimensions': raw['groups'][GROUP]['dimensions']['scenario'] = 'stress'
    elif mutation == 'pool': raw['groups'][GROUP]['pooled_trade_diagnostic']['closed_count'] = 9
    elif mutation == 'grid': raw['weeks'][0] += 1
    bad = from_dict(WeeklyBlocks, raw)
    with pytest.raises(ResearchError) as exc:
        api().bootstrap_expectancy(bad, pweeks(resamples=3))
    assert exc.value.code == 'invalid_weekly_blocks'


def test_variants_and_paths_never_collapse_and_partitions_apply_first():
    rows = [record('a', decision=MON, entry=MON+1),
            record('b', decision=MON, entry=MON+1, path='limit'),
            record('c', decision=MON, entry=MON+1, variant_id='other'),
            record('carry', decision=MON-1, entry=MON+1)]
    p = pweeks()
    blocks = api().weekly_blocks(rows, p)
    assert len(blocks.groups) == 3
    assert sum(g['pooled_trade_diagnostic']['closed_count'] for g in blocks.groups.values()) == 3
    assert canonical_json(from_dict(WeeklyBlocks, to_jsonable(blocks))) == canonical_json(blocks)


@pytest.mark.parametrize('function', ['weekly_blocks', 'bootstrap_expectancy'])
def test_every_public_week_api_validates_protocol(function):
    with pytest.raises(ResearchError) as exc:
        getattr(api(), function)([] if function == 'weekly_blocks' else manual_blocks(), pweeks(seed=True))
    assert exc.value.code == 'invalid_evaluation_protocol'
