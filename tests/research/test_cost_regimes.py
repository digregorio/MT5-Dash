"""Catch exit-time selection, unit overrides and inclusive/half-open mistakes."""
from dataclasses import replace
import importlib
import importlib.util

import pytest

from services.research.contracts import CostProfile, EventTime, ResearchError, TimeRange
from .cost_fixture import MON,TUE,WED,trade,instrument,rule,profile


def resolve(*args,**kwargs):
    assert importlib.util.find_spec('services.research.costs'), 'cost selector absent'
    return importlib.import_module('services.research.costs').resolve_cost_rule(*args,**kwargs)


def test_cost_regime_locks_at_entry():
    selected = resolve(trade(),profile(),instrument(),scenario='baseline')
    assert selected.rule_id == 'A' and selected.policy == 'entry_locked'
    assert selected.rates['spread_roundtrip_points'] == 2
    assert selected.rates['financing_points_per_day'] == 0
    assert resolve(trade(entry_time_utc=TUE,entry_event=EventTime(TUE,TUE)),profile(),
                   instrument(),scenario='baseline').rule_id == 'B'


def test_entry_interval_crossing_cost_boundary_is_unknown():
    with pytest.raises(ResearchError,match='ambiguous_cost_regime'):
        resolve(trade(entry_time_utc=None,entry_event=EventTime(TUE-60,TUE+60)),profile(),instrument(),scenario='baseline')
    with pytest.raises(ResearchError,match='ambiguous_cost_regime'):
        resolve(trade(entry_time_utc=None,entry_event=EventTime(TUE-60,TUE)),profile(),instrument(),scenario='baseline')


def test_instrument_units_are_not_overridden_by_cost_profile():
    bad = CostProfile('bad',(rule(point_size=.1),))
    with pytest.raises(ResearchError,match='instrument_cost_mismatch'):
        resolve(trade(),bad,instrument(),scenario='baseline')


def test_decimal_compatibility_is_exact_not_tolerant():
    with pytest.raises(ResearchError,match='instrument_cost_mismatch'):
        resolve(trade(),CostProfile('x',(rule(point_size=.0100000000001),)),instrument(),scenario='baseline')


def test_overlap_is_structural_even_if_entry_not_inside_overlap():
    bad = replace(profile(),rules=(rule(),rule(rule_id='X',effective_range=TimeRange(TUE-10,WED))))
    with pytest.raises(ResearchError,match='overlapping_cost_rules'):
        resolve(trade(),bad,instrument(),scenario='baseline')


@pytest.mark.parametrize('profile_value,inst,want',[
    (CostProfile('empty',()),instrument(),'missing_cost_rule'),
    (CostProfile('gap',(rule(effective_range=TimeRange(MON+1,TUE)),)),instrument(),'missing_cost_rule'),
    (profile(),instrument(price_basis='unknown'),'unknown_price_basis'),
    (profile(),instrument(price_basis='last'),'instrument_cost_mismatch'),
    (profile(),instrument(effective_range=TimeRange(MON,WED)),'instrument_regime_crossing'),
])
def test_missing_economics_or_instrument_crossing_are_explicit(profile_value,inst,want):
    with pytest.raises(ResearchError,match=want):
        resolve(trade(),profile_value,inst,scenario='baseline')


def test_instrument_covers_possible_life_not_only_scalars():
    with pytest.raises(ResearchError,match='instrument_regime_crossing'):
        resolve(trade(exit_time_utc=None,exit_event=EventTime(WED-60,WED+60)),profile(),
                instrument(effective_range=TimeRange(MON-100,WED+1)),scenario='baseline')


def test_missing_entry_bound_is_not_inferred_from_decision():
    with pytest.raises(ResearchError,match='unknown_entry_time'):
        resolve(trade(entry_event=None,entry_time_utc=None),profile(),instrument(),scenario='baseline')
