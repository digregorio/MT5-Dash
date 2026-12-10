"""Catch free net, changed fills, financing re-rating and risk/unit mistakes."""
from dataclasses import replace
import importlib
import math

import pytest

from services.research.contracts import CostProfile, EventTime, ResearchError, TimeRange
from .cost_fixture import MON,TUE,WED,trade,instrument,profile,rule


def apply(t=None,p=None,i=None,*,mode='net_scenarios',scenario='baseline'):
    fn = getattr(importlib.import_module('services.research.costs'),'apply_costs',None)
    assert fn, 'cost application absent'
    return fn(t or trade(),p,i or instrument(),mode=mode,scenario=scenario)


def test_costs_scale_by_point_size_and_initial_risk():
    a = apply(p=profile())
    assert a.cost_r == .05 and a.net_r == 1.95 and a.trade == trade()
    b = apply(p=CostProfile('x',(rule(point_size=.1),)),i=instrument(point_size=.1))
    assert b.cost_r == .5 and b.net_r == 1.5
    c = apply(trade(initial_stop=98),profile())
    assert c.cost_r == .025 and c.net_r == 1.975


def test_gross_only_never_becomes_zero_cost_net_result():
    r = apply(mode='gross_only',scenario='gross_only')
    assert r.cost_r is None and r.net_r is None and r.cost_reason == 'gross_only'
    assert r.resolved_rule is None and r.trade.gross_r == 2
    with pytest.raises(ResearchError,match='invalid_cost_mode'):
        apply(mode='gross_only',scenario='baseline')


def test_financing_uses_fractional_days_and_entry_locked_rate():
    p = replace(profile(),rules=(rule(financing_points_per_day=2),profile().rules[1]))
    r = apply(p=p)
    assert r.cost_r == .08 and r.net_r == 1.92  # 5 points + 2*1.5 days
    assert r.resolved_rule.rule_id == 'A'
    assert r.resolved_rule.rates['duration_days'] == 1.5


def test_intervals_use_longest_compatible_duration():
    r = apply(trade(entry_time_utc=None,entry_event=EventTime(MON,MON+60),exit_time_utc=None,
                    exit_event=EventTime(WED-60,WED)),CostProfile('x',(rule(financing_points_per_day=2),)))
    assert r.cost_r == .08
    assert r.resolved_rule.rates['duration_policy'] == 'duration_interval_upper_bound'


def test_short_costs_are_not_credits():
    r = apply(trade(direction='short',initial_stop=101,exit=98),profile())
    assert r.cost_r == .05 and r.net_r == 1.95


@pytest.mark.parametrize('changes,p,want',[
    ({'initial_stop':100},profile(),'invalid_initial_risk'),
    ({'entry':float('nan')},profile(),'invalid_initial_risk'),
    ({'gross_r':None},profile(),'unknown_gross_r'),
    ({'status':'open','gross_r':None},profile(),'trade_not_closed'),
    ({'entry_time_utc':None,'entry_event':None},profile(),'unknown_entry_time'),
    ({'exit_time_utc':None,'exit_event':None},profile(),'unknown_trade_lifetime'),
    ({},None,'missing_cost_profile'),
    ({},CostProfile('empty',()),'missing_cost_rule'),
    ({'entry_time_utc':None,'entry_event':EventTime(TUE-1,TUE)},profile(),'ambiguous_cost_regime'),
])
def test_unknown_never_becomes_free_net(changes,p,want):
    r = apply(trade(**changes),p)
    assert r.cost_r is None and r.net_r is None and r.cost_reason == want


def test_known_explicit_zero_is_different_from_unknown():
    zero = rule(spread_roundtrip_points=0,slippage_side_points=0,commission_roundtrip_points=0)
    r = apply(p=CostProfile('zero',(zero,)))
    assert r.cost_r == 0 and r.net_r == 2 and r.cost_reason is None


@pytest.mark.parametrize('rules,want',[
    ((rule(),rule(rule_id='X',effective_range=TimeRange(MON,TUE))),'overlapping_cost_rules'),
    ((rule(financing_points_per_day=-1),),'invalid_cost_config'),
    ((rule(spread_roundtrip_points=float('inf')),),'invalid_cost_config'),
])
def test_structural_cost_errors_remain_blocking(rules,want):
    with pytest.raises(ResearchError,match=want):
        apply(p=CostProfile('bad',rules))


def test_instrument_mismatch_has_no_net():
    r = apply(p=CostProfile('bad',(rule(point_size=.1),)))
    assert r.net_r is None and r.cost_reason == 'instrument_cost_mismatch'
