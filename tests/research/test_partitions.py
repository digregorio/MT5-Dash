"""Catch causal leakage, guessed event membership and cost-copy inflation."""
from dataclasses import replace
import importlib

import pytest

from services.research.contracts import (
    EventTime, RecordPartitions, ResearchError, TimeRange, canonical_json, from_dict, to_jsonable,
)
from tests.research.evaluation_fixture import B, DAY, protocol, record

FIELDS = ('development', 'holdout', 'purged', 'carry_in', 'censored', 'outside')


def partition(rows, p=None):
    # Resolve inside each test: a missing API is a behavior failure, not a fixture collection error.
    return importlib.import_module('services.research.evaluation').partition_records(rows, p or protocol())


def ids(rows):
    return {r.trade.record_id for r in rows}


def test_development_trade_crossing_holdout_is_purged():
    rows = [record(name, decision=B-2*DAY, entry=B-2*DAY+1, exit=exit_, status=status)
            for name, exit_, status in [('crossing', B+DAY, 'closed'), ('touch', B, 'closed'),
                                       ('unknown_exit', None, 'open'), ('ends_before', B-1, 'closed')]]
    before = canonical_json(rows)
    parts = partition(rows)
    assert ids(parts.purged) == {'crossing', 'touch', 'unknown_exit'}
    assert ids(parts.development) == {'ends_before'}
    assert not parts.holdout
    assert canonical_json(rows) == before


def test_decision_and_entry_on_opposite_sides_are_never_holdout_trade():
    row = record('opposite_sides', decision=B-DAY, entry=B, exit=B+DAY)
    parts = partition([row])
    assert ids(parts.purged) == {'opposite_sides'}
    assert not parts.holdout


@pytest.mark.parametrize('decision,entry,want', [
    (B-DAY, B-DAY+1, 'purged'),
    (B-2*DAY, B-DAY, 'purged'),
    (EventTime(B-DAY-1, B-DAY), B-DAY+1, 'purged'),
    (B-DAY-2, B-DAY-1, 'development'),
])
def test_embargo_intersects_decision_or_entry(decision, entry, want):
    parts = partition([record('embargo', decision=decision, entry=entry, exit=B-1)])
    assert ids(getattr(parts, want)) == {'embargo'}


@pytest.mark.parametrize('decision,entry,exit_,want', [
    (EventTime(B-1, B), EventTime(B-1, B), B+10, 'censored'),
    (B-2*DAY, EventTime(B-1, B), B+10, 'purged'),
    (None, B+2, B+3, 'censored'),
    (B+1, None, None, 'censored'),
    (EventTime(B-30*DAY-1, B-30*DAY), B-29*DAY, B-28*DAY, 'censored'),
])
def test_interval_touching_boundary_is_not_forced_into_split(decision, entry, exit_, want):
    parts = partition([record('uncertain', decision=decision, entry=entry, exit=exit_)])
    assert ids(getattr(parts, want)) == {'uncertain'}


def test_decision_only_nonentries_count_by_decision_without_invented_lifetime():
    rows = [record('dev', decision=B-2*DAY, entry=None, exit=None,
                   status='not_entered', entry_event=None, entry_time_utc=None),
            record('hold', decision=B, entry=None, exit=None, status='no_data')]
    parts = partition(rows)
    assert ids(parts.development) == {'dev'}
    assert ids(parts.holdout) == {'hold'}
    assert not parts.purged


@pytest.mark.parametrize('name,decision,entry,exit_,want,reason', [
    ('context', B-31*DAY, B-31*DAY+1, B-30*DAY-1, 'outside', 'context_only'),
    ('carry', B-31*DAY, B-30*DAY, B+10, 'carry_in', 'carry_in'),
    ('tail_entry', B+29*DAY, B+30*DAY, B+31*DAY, 'outside', 'boundary_crossing'),
    ('tail_decision', B+30*DAY, B+30*DAY+1, None, 'outside', 'tail_decision'),
    ('dev_start', B-30*DAY, B-30*DAY, B-29*DAY, 'development', 'development'),
    ('hold_start', B, B, B+1, 'holdout', 'holdout'),
    ('hold_end', B+30*DAY-1, B+30*DAY-1, B+31*DAY, 'holdout', 'holdout'),
])
def test_outer_context_carry_tail_and_half_open_endpoints(name, decision, entry, exit_, want, reason):
    parts = partition([record(name, decision=decision, entry=entry, exit=exit_)])
    assert ids(getattr(parts, want)) == {name}
    assert parts.reasons[canonical_json(['baseline', name])] == reason


def test_gap_is_not_a_new_split_and_development_lifetime_still_purges():
    p = protocol(development=TimeRange(B-30*DAY, B-2*DAY), embargo_seconds=0)
    parts = partition([record('gap', decision=B-DAY, entry=B-DAY, exit=B-1),
                       record('cross', decision=B-3*DAY, entry=B-3*DAY, exit=B)], p)
    assert ids(parts.outside) == {'gap'}
    assert ids(parts.purged) == {'cross'}


def test_cost_scenarios_share_native_partition_without_identity_collision():
    row = record('same')
    stress = replace(row, scenario='stress')
    parts = partition([stress, row])
    assert [(r.scenario, r.trade.record_id) for r in parts.holdout] == [('baseline', 'same'), ('stress', 'same')]
    assert len(parts.reasons) == 2


def test_duplicate_observation_is_rejected():
    row = record('same')
    with pytest.raises(ResearchError) as exc:
        partition([row, row])
    assert exc.value.code == 'duplicate_record'


def test_conflicting_native_scenario_copy_is_rejected():
    with pytest.raises(ResearchError) as exc:
        partition([record('same'), record('same', scenario='stress', gross_r=3)])
    assert exc.value.code == 'inconsistent_scenario_records'


def test_event_interval_overrides_scalar_uncertainty():
    good = record('interval', decision=EventTime(B-1, B), entry=B+1)
    assert ids(partition([good]).censored) == {'interval'}
    bad = replace(good, trade=replace(good.trade, decision_time_utc=B))
    with pytest.raises(ResearchError) as exc:
        partition([bad])
    assert exc.value.code == 'inconsistent_event_time'
    fallback = record('scalar', decision_event=None, entry_event=None, exit_event=None)
    assert ids(partition([fallback]).holdout) == {'scalar'}


@pytest.mark.parametrize('changes', [
    {'development': TimeRange(B-1, B+1)}, {'embargo_seconds': -1}, {'embargo_seconds': True},
    {'seed': True}, {'seed': 1.2}, {'resamples': 0}, {'resamples': True}, {'min_closed': 0},
    {'min_nonempty_weeks': -1}, {'min_valid_resample_fraction': 0},
    {'min_valid_resample_fraction': 1.1}, {'min_valid_resample_fraction': float('nan')},
    {'min_valid_resample_fraction': True}, {'week_assignment': 'exit_utc'},
    {'cost_regime_policy': 'prorate'}, {'primary_series': (record('a').trade.series,)*2},
])
def test_protocol_rejects_invalid_bounds_thresholds_and_policies(changes):
    with pytest.raises(ResearchError) as exc:
        partition([], protocol(**changes))
    assert exc.value.code == 'invalid_evaluation_protocol'


@pytest.mark.parametrize('changes', [{'record_id': ''}, {'strategy_id': ' '}, {'variant_id': ''},
                                    {'path': ' all '}, {'path': ' * '}])
def test_explicit_nonaggregate_identities_required(changes):
    with pytest.raises(ResearchError) as exc:
        partition([record('bad', **changes)])
    assert exc.value.code == 'invalid_record'


def test_partitions_roundtrip_strict_json_and_are_disjoint_order_invariant():
    rows = [record('z'), record('a'), record('b', decision=B-2*DAY, entry=B-2*DAY, exit=B-1)]
    parts = partition(rows)
    assert canonical_json(parts) == canonical_json(partition(list(reversed(rows))))
    assert canonical_json(from_dict(RecordPartitions, to_jsonable(parts))) == canonical_json(parts)
    observations = [(r.scenario, r.trade.record_id) for name in FIELDS for r in getattr(parts, name)]
    assert len(observations) == len(set(observations)) == len(rows)
    assert len(parts.reasons) == len(rows)
    empty = partition([])
    assert all(not getattr(empty, field) for field in FIELDS)
