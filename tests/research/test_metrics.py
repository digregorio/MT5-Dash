"""Hand-derived metrics: catch diluted samples, invented times and unsafe pooling."""
from dataclasses import replace
import importlib
import importlib.util
import json
import math
import subprocess
import sys

import pytest

from services.research.contracts import (
    CostedTrade, EventTime, MetricsReport, ResearchError, ResolvedCostRule,
    SeriesKey, canonical_json, from_dict, to_jsonable,
)
from .cost_fixture import MON, trade

REQUIRED = ('strategy', 'variant_id', 'scenario', 'path')
ZERO = ResolvedCostRule('zero', 'baseline', 'entry_locked', 'synthetic',
                        {'provenance': 'explicit known synthetic zero costs'})


def api():
    assert importlib.util.find_spec('services.research.metrics'), 'metrics module absent'
    return importlib.import_module('services.research.metrics')


def record(name='a', r=2, *, when=MON+60, scenario='baseline', **changes):
    native = trade(record_id=name, opportunity_id='o-'+name, entry_time_utc=MON,
        decision_time_utc=MON, exit_time_utc=when, decision_event=EventTime(MON, MON),
        entry_event=EventTime(MON, MON), exit_event=EventTime(when, when),
        gross_r=r, **changes)
    return CostedTrade(native, scenario, 0, r, None, replace(ZERO, scenario=scenario))


def summarize(records, *extra):
    return api().summarize(records, group_by=REQUIRED+extra)


def only(records, *extra):
    groups = summarize(records, *extra).groups['by_symbol']
    assert len(groups) == 1
    return groups[0]


@pytest.fixture
def metric_records():
    closed = [record('a', 2), record('b', -1, when=MON+120), record('c', 0, when=MON+180)]
    opened = replace(record('open', None, status='open', native_status='active'),
                     cost_r=None, cost_reason='trade_not_closed', resolved_rule=None)
    opened = replace(opened, trade=replace(opened.trade, exit_event=None, exit_time_utc=None, exit=None))
    noentry = replace(opened, trade=replace(opened.trade, record_id='none', opportunity_id='o-none',
        status='not_entered', native_status='expired', entry=None, entry_event=None, entry_time_utc=None))
    censored = replace(noentry, trade=replace(noentry.trade, record_id='censored', opportunity_id='o-censored',
        status='censored', native_status='active', sample_status='censored', reason='unfinished_lifecycle'))
    return (*closed, opened, noentry, censored)


def test_open_and_nonentries_do_not_dilute_expectancy(metric_records):
    group = only(metric_records)
    counts = group['counts']
    assert counts['records'] == counts['opportunities'] == 6
    assert counts['entries'] == 4
    assert counts['closed'] == counts['eligible_closed'] == 3
    assert counts['open'] == counts['not_entered'] == counts['censored'] == 1
    assert group['native_statuses'] == {'target': 3, 'active': 2, 'expired': 1}
    assert group['sample_statuses'] == {'eligible': 5, 'censored': 1}
    assert group['reasons'] == {'unfinished_lifecycle': 1}
    for basis in ('gross', 'net'):
        values = group[basis]
        assert values['observed_count'] == values['closed_count'] == 3
        assert values['wins'] == values['losses'] == values['breakeven'] == 1
        assert values['win_rate'] == pytest.approx(1/3)
        assert values['expectancy_r'] == pytest.approx(1/3)
        assert values['profit_factor'] == values['payoff'] == 2
        assert values['total_r'] == values['max_drawdown_r'] == 1
        assert [p['cumulative_r'] for p in values['r_curve']] == [2, 1, 1]
    assert group['cost_coverage']['complete'] is True
    assert group['duration']['mean_seconds'] == 120


@pytest.mark.parametrize('returns,pf,pf_reason,win_rate,payoff,payoff_reason,total,dd', [
    ([2, 1], None, 'no_losses', 1, None, 'no_losses', 3, 0),
    ([-2, -1], 0, None, 0, None, 'no_wins', -3, 3),
    ([0, 0], None, 'no_losses', 0, None, 'no_wins_or_losses', 0, 0),
])
def test_degenerate_denominators_have_explicit_reasons(returns, pf, pf_reason, win_rate, payoff, payoff_reason, total, dd):
    group = only([record(str(i), r, when=MON+i+1) for i, r in enumerate(returns)])
    for basis in ('gross', 'net'):
        m = group[basis]
        assert m['profit_factor'] == pf
        assert m['undefined_reasons'].get('profit_factor') == pf_reason
        assert m['win_rate'] == win_rate
        assert m['payoff'] == payoff
        assert m['undefined_reasons'].get('payoff') == payoff_reason
        assert m['total_r'] == total
        assert m['max_drawdown_r'] == dd
    json.dumps(to_jsonable(group), allow_nan=False)


def test_all_wins_and_empty_groups_are_strict_json():
    report = summarize([])
    assert report.groups['by_symbol'] == ()
    assert report.groups['pooled_trade_diagnostic'] == ()
    empty = report.groups['empty_sample']
    assert empty['counts']['records'] == 0
    for basis in ('gross', 'net'):
        for metric in ('expectancy_r', 'profit_factor', 'win_rate', 'payoff', 'total_r', 'max_drawdown_r'):
            assert empty[basis][metric] is None
            assert empty[basis]['undefined_reasons'][metric] == 'no_closed_trades'
    assert from_dict(MetricsReport, json.loads(canonical_json(report))) == report


@pytest.mark.parametrize('changed', [
    {'net_r': None, 'cost_reason': 'missing_cost_profile', 'cost_r': None},
    {'net_r': float('nan')}, {'cost_r': float('inf')},
    {'cost_reason': 'unknown_price_basis'},
    {'resolved_rule': None},
    {'resolved_rule': replace(ZERO, scenario='other')},
    {'resolved_rule': replace(ZERO, policy='exit_locked')},
    {'cost_r': -1},
])
def test_missing_net_blocks_entire_cohort_instead_of_partial_mean(changed):
    missing = replace(record('b', -1), **changed)
    group = only([record('a', 2), missing])
    assert group['gross']['expectancy_r'] == .5
    assert group['cost_coverage']['known_closed'] == 1
    assert group['cost_coverage']['closed'] == 2
    assert group['cost_coverage']['fraction'] == .5
    assert group['cost_coverage']['complete'] is False
    assert group['net']['observed_count'] == 1
    for name in ('total_r', 'expectancy_r', 'profit_factor', 'win_rate', 'payoff', 'max_drawdown_r'):
        assert group['net'][name] is None
        assert group['net']['undefined_reasons'][name] == 'incomplete_cost_coverage'
    json.dumps(to_jsonable(group), allow_nan=False)


def test_gross_only_cannot_claim_net_even_with_accidental_numbers():
    group = only([record(scenario='gross_only')])
    assert group['gross']['expectancy_r'] == 2
    assert group['net']['expectancy_r'] is None
    assert group['cost_coverage']['reasons'] == {'gross_only': 1}


@pytest.mark.parametrize('r', [None, float('nan'), float('inf'), True])
def test_unknown_gross_blocks_full_gross_sample_without_invalid_json(r):
    bad = replace(record('b'), trade=replace(record('b').trade, gross_r=r), net_r=None, cost_r=None)
    group = only([record(), bad])
    assert group['gross']['closed_count'] == 2
    assert group['gross']['observed_count'] == 1
    assert group['gross']['expectancy_r'] is None
    assert group['gross']['undefined_reasons']['expectancy_r'] == 'incomplete_gross_coverage'
    json.dumps(to_jsonable(group), allow_nan=False)


def test_noneligible_native_closed_trades_remain_counted_but_not_in_r_sample():
    rows = [record(), record('carry', 50, sample_status='carry_in'),
            record('outside', 100, sample_status='outside'),
            record('censored', 200, sample_status='censored')]
    group = only(rows)
    assert group['counts']['closed'] == 4
    assert group['counts']['eligible_closed'] == 1
    assert group['counts']['censored'] == 1
    assert group['gross']['expectancy_r'] == 2
    assert group['gross']['total_r'] == 2
    assert group['sample_statuses'] == {'eligible': 1, 'carry_in': 1, 'outside': 1, 'censored': 1}


@pytest.mark.parametrize('missing', REQUIRED)
def test_required_dimensions_cannot_be_silently_pooled(missing):
    with pytest.raises(ResearchError, match='unsafe_grouping'):
        api().summarize([record()], group_by=tuple(d for d in REQUIRED if d != missing))


@pytest.mark.parametrize('extra', [('invented',), ('strategy',)])
def test_unknown_or_duplicate_dimensions_are_refused(extra):
    with pytest.raises(ResearchError, match='invalid_grouping'):
        summarize([record()], *extra)


@pytest.mark.parametrize('path', ['all', '*', ''])
def test_path_all_never_becomes_an_ict_portfolio(path):
    with pytest.raises(ResearchError, match='unsafe_grouping'):
        summarize([record(strategy_id='ict', path=path)])


def test_variants_and_cost_scenarios_do_not_multiply_sample():
    rows = []
    for variant in ('v1', 'v2'):
        for scenario in ('baseline', 'stress'):
            for i, r in enumerate((2, -1, 0)):
                rows.append(record(str(i), r, scenario=scenario, variant_id=variant))
    report = summarize(rows)
    assert len(report.groups['by_symbol']) == 4
    assert report.groups['pooled_trade_diagnostic'] == ()
    for group in report.groups['by_symbol']:
        assert group['counts']['closed'] == group['counts']['opportunities'] == 3
        assert group['gross']['expectancy_r'] == pytest.approx(1/3)


def test_ict_alternative_paths_are_never_added_together():
    report = summarize([record('same', 2, strategy_id='ict', path='limit'),
                        record('same', -1, strategy_id='ict', path='m5')])
    assert len(report.groups['by_symbol']) == 2
    assert {g['key']['path'] for g in report.groups['by_symbol']} == {'limit', 'm5'}
    assert report.groups['pooled_trade_diagnostic'] == ()


def test_two_sources_with_same_alias_remain_separate_and_pool_only_diagnostically():
    rows = [record('a', 2, series=SeriesKey('feed-A', 'GOLD', 'M15'),
                   tags={'canonical_symbol': 'XAUUSD', 'asset_class': 'metals'}),
            record('a', -1, series=SeriesKey('feed-B', 'GOLD', 'M15'),
                   tags={'canonical_symbol': 'XAUUSD', 'asset_class': 'metals'})]
    report = summarize(rows, 'canonical_symbol', 'asset_class')
    assert len(report.groups['by_symbol']) == 2
    assert {g['key']['source'] for g in report.groups['by_symbol']} == {'feed-A', 'feed-B'}
    for group in report.groups['by_symbol']:
        assert group['counts']['closed'] == 1
        assert group['key']['canonical_symbol'] == 'XAUUSD'
    pooled, = report.groups['pooled_trade_diagnostic']
    assert pooled['kind'] == 'pooled_trade_diagnostic'
    assert pooled['observed_series'] == 2
    assert pooled['independent_instruments'] is None
    assert pooled['independence_reason'] == 'primary_series_not_selected'
    assert pooled['gross']['expectancy_r'] == .5
    assert pooled['gross']['max_drawdown_r'] is None
    assert pooled['gross']['undefined_reasons']['max_drawdown_r'] == 'pooled_trade_diagnostic'
    assert pooled['gross']['r_curve'] == ()


def test_timeframes_remain_separate_before_exploratory_pooling():
    group = summarize([record('a', 2), record('a', -1, series=SeriesKey('cost-source', 'TEST', 'H1'))])
    assert len(group.groups['by_symbol']) == 2
    assert {g['key']['timeframe'] for g in group.groups['by_symbol']} == {'H1', 'M15'}


@pytest.mark.parametrize('change', [{}, {'net_r': 1}])
def test_duplicate_records_cannot_inflate_trade_count(change):
    row = record()
    with pytest.raises(ResearchError, match='duplicate_metric_record'):
        summarize([row, replace(row, **change)])


def test_opportunity_count_is_not_record_count():
    rows = [record('a'), replace(record('b'), trade=replace(record('b').trade, opportunity_id='o-a'))]
    group = only(rows)
    assert group['counts']['records'] == 2
    assert group['counts']['opportunities'] == 1


@pytest.mark.parametrize('entry,expected', [
    (EventTime(1735689599, 1735689600), 'unknown'),  # crosses into 2025
    (EventTime(1735689600, 1735689660), 2025),
    (EventTime(1735689600, 1735689600), 2025),
    (None, 'unknown'),
])
def test_entry_year_requires_entire_interval_in_one_utc_year(entry, expected):
    row = record()
    row = replace(row, trade=replace(row.trade, entry_event=entry, entry_time_utc=None))
    assert only([row], 'entry_year_utc')['key']['entry_year_utc'] == expected


def test_exact_legacy_scalars_are_used_only_when_event_is_absent():
    row = record()
    row = replace(row, trade=replace(row.trade, entry_event=None, exit_event=None))
    group = only([row], 'entry_year_utc')
    assert group['key']['entry_year_utc'] == 2026
    assert group['gross']['r_curve'][0]['exit_upper_utc'] == MON+60
    assert group['duration']['mean_seconds'] == 60


def test_scalar_cannot_override_uncertain_event():
    row = record()
    row = replace(row, trade=replace(row.trade, entry_event=EventTime(MON, MON+1)))
    with pytest.raises(ResearchError, match='inconsistent_event_time'):
        summarize([row], 'entry_year_utc')


def test_unknown_tags_and_direction_remain_unknown_without_alias_heuristics():
    group = only([record(direction='unmapped', tags={})], 'canonical_symbol', 'asset_class',
                 'direction', 'session', 'killzone')
    for name in ('canonical_symbol', 'asset_class', 'direction', 'session', 'killzone'):
        assert group['key'][name] == 'unknown'


def test_supplied_tags_are_preserved_including_inherited_killzone_none():
    group = only([record(tags={'session': 'london', 'killzone': 'none',
        'asset_class': 'forex', 'canonical_symbol': 'EURUSD'})],
        'session', 'killzone', 'asset_class', 'canonical_symbol', 'direction')
    assert group['key']['session'] == 'london'
    assert group['key']['killzone'] == 'none'
    assert group['key']['direction'] == 'long'


def test_tied_exits_and_concurrent_trades_have_deterministic_r_curve():
    # Alphabetical a precedes b at the same exit: 2 -> 1, DD=1, not -1 -> 1.
    rows = [record('b', -1), record('a', 2), record('c', 0, when=MON+120)]
    report = summarize(rows)
    assert canonical_json(report) == canonical_json(summarize(list(reversed(rows))))
    curve = report.groups['by_symbol'][0]['gross']
    assert [p['record_id'] for p in curve['r_curve']] == ['a', 'b', 'c']
    assert curve['max_drawdown_r'] == 1
    assert curve['curve_order'] == 'exact_exit_utc_record_id'


def test_interval_exit_uses_upper_bound_with_explicit_approximation():
    row = record()
    row = replace(row, trade=replace(row.trade, exit_event=EventTime(MON+30, MON+60), exit_time_utc=None))
    group = only([row])
    assert group['gross']['curve_order'] == 'approximate_exit_upper_utc_record_id'
    assert group['gross']['r_curve'][0]['exit_upper_utc'] == MON+60
    assert group['duration']['mean_seconds'] is None
    assert group['duration']['mean_lower_seconds'] == 30
    assert group['duration']['mean_upper_seconds'] == 60
    assert group['duration']['undefined_reasons']['mean_seconds'] == 'interval_duration'


def test_unknown_exit_does_not_invent_time_or_report_complete_drawdown():
    row = record('unknown', -1)
    row = replace(row, trade=replace(row.trade, exit_event=None, exit_time_utc=None))
    group = only([record(), row])
    m = group['gross']
    assert m['expectancy_r'] == .5
    assert m['max_drawdown_r'] is None
    assert m['undefined_reasons']['max_drawdown_r'] == 'unknown_exit_time'
    assert m['curve_order'] == 'incomplete_exit_chronology'
    assert [p['record_id'] for p in m['r_curve']] == ['a']
    assert group['duration']['mean_seconds'] is None
    assert group['duration']['known_closed'] == 1


def test_status_and_failure_counts_survive_without_any_closed_trade(metric_records):
    no_data = replace(metric_records[-1], trade=replace(metric_records[-1].trade,
        record_id='no-data', opportunity_id='o-no-data', status='no_data',
        native_status='unconfirmed', sample_status='eligible', reason='missing_m5'))
    group = only([*metric_records[3:], no_data])
    assert group['counts']['closed'] == 0
    assert group['counts']['no_data'] == 1
    assert group['reasons']['missing_m5'] == 1
    assert group['gross']['expectancy_r'] is None
    assert group['gross']['undefined_reasons']['expectancy_r'] == 'no_closed_trades'


def test_extreme_finite_values_never_create_infinite_json():
    group = only([record('a', 1e308), record('b', 1e308, when=MON+120)])
    assert group['gross']['expectancy_r'] == 1e308
    assert group['gross']['total_r'] is None
    assert group['gross']['undefined_reasons']['total_r'] == 'unrepresentable_metric'
    json.dumps(to_jsonable(group), allow_nan=False)


def test_cost_output_roundtrips_directly_into_metrics():
    from .cost_fixture import instrument, profile
    from services.research.costs import apply_costs
    rows = [apply_costs(trade(), profile(), instrument(), mode='net_scenarios', scenario='baseline')]
    rows = [from_dict(CostedTrade, json.loads(canonical_json(row))) for row in rows]
    group = only(rows)
    assert group['gross']['expectancy_r'] == 2
    assert group['net']['expectancy_r'] == pytest.approx(1.95)
    assert group['cost_coverage']['complete'] is True
    assert group['duration']['mean_seconds'] == 129600


def test_metrics_import_has_no_operational_dependencies():
    api()  # Absent implementation is an intentional RED, not a subprocess error.
    source = '''
import importlib, importlib.abc, sys
class Block(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname in ('MetaTrader5', 'config') or fullname.startswith(('api.', 'services.storage.', 'services.operational_', 'services.ai.', 'services.backtest.')) or 'training' in fullname or 'worker' in fullname:
            raise RuntimeError('forbidden import: ' + fullname)
sys.meta_path.insert(0, Block())
from services.research.metrics import summarize
assert summarize([], group_by=('strategy', 'variant_id', 'scenario', 'path')).groups['empty_sample']['counts']['records'] == 0
'''
    result = subprocess.run([sys.executable, '-B', '-c', source], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def restored_cost(row):
    return from_dict(CostedTrade, json.loads(canonical_json(row)))


@pytest.mark.parametrize('kind,reason', [
    ('bad_net', 'inconsistent_net_r'),
    ('blank_evidence', 'incomplete_cost_provenance'),
    ('blank_rule', 'incomplete_cost_provenance'),
    ('padded_rule', 'incomplete_cost_provenance'),
    ('blank_instrument', 'incomplete_cost_provenance'),
    ('padded_instrument', 'incomplete_cost_provenance'),
    ('missing_provenance', 'incomplete_cost_provenance'),
    ('blank_provenance', 'incomplete_cost_provenance'),
    ('padded_provenance', 'incomplete_cost_provenance'),
])
@pytest.mark.parametrize('pooled', [False, True])
def test_invalid_cost_integrity_blocks_whole_cohort(kind, reason, pooled):
    from services.research.costs import apply_costs
    from .cost_fixture import instrument, profile
    good = apply_costs(trade(), profile(), instrument(), mode='net_scenarios', scenario='baseline')
    rule = good.resolved_rule
    rules = {
        'blank_evidence': ResolvedCostRule('', 'baseline', 'entry_locked', '', {}),
        'blank_rule': replace(rule, rule_id=''),
        'padded_rule': replace(rule, rule_id=' '),
        'blank_instrument': replace(rule, instrument_hash=''),
        'padded_instrument': replace(rule, instrument_hash=' '),
        'missing_provenance': replace(rule, rates={}),
        'blank_provenance': replace(rule, rates={**rule.rates, 'provenance': ''}),
        'padded_provenance': replace(rule, rates={**rule.rates, 'provenance': ' '}),
    }
    bad = replace(good, net_r=200) if kind == 'bad_net' else replace(good, resolved_rule=rules[kind])
    bad = replace(bad, trade=replace(bad.trade, record_id='bad', opportunity_id='bad-opportunity'))
    if pooled:
        bad = replace(bad, trade=replace(bad.trade, series=SeriesKey('feed-b', 'OTHER', 'M15')))
    report = summarize([restored_cost(good), restored_cost(bad)])
    group = (report.groups['pooled_trade_diagnostic'][0] if pooled else report.groups['by_symbol'][0])
    assert group['cost_coverage']['complete'] is False
    assert group['cost_coverage']['known_closed'] == 1
    assert group['cost_coverage']['closed'] == 2
    assert group['cost_coverage']['reasons'] == {reason: 1}
    assert group['gross']['expectancy_r'] == 2
    assert group['net']['observed_count'] == 1
    assert group['net']['closed_count'] == 2
    for name in ('expectancy_r', 'total_r', 'win_rate', 'profit_factor', 'payoff', 'max_drawdown_r'):
        assert group['net'][name] is None
        assert group['net']['undefined_reasons'][name] == 'incomplete_cost_coverage'
    canonical_json(report)


@pytest.mark.parametrize('gross,net', [(1e-15, 2e-15), (1e15, 1e15+1000)])
def test_cost_consistency_does_not_use_a_loose_absolute_or_relative_floor(gross, net):
    row = replace(record(r=gross), net_r=net)
    group = only([restored_cost(row)])
    assert group['cost_coverage']['complete'] is False
    assert group['cost_coverage']['reasons'] == {'inconsistent_net_r': 1}


def test_genuine_cost_output_and_one_ulp_roundoff_remain_supported():
    from services.research.costs import apply_costs
    from .cost_fixture import instrument, profile
    good = apply_costs(trade(), profile(), instrument(), mode='net_scenarios', scenario='baseline')
    rounded = replace(good, net_r=math.nextafter(good.net_r, math.inf))
    for row in (good, rounded):
        report = summarize([restored_cost(row)])
        group = report.groups['by_symbol'][0]
        assert group['cost_coverage']['complete'] is True
        assert group['net']['expectancy_r'] == pytest.approx(1.95)
        canonical_json(report)
