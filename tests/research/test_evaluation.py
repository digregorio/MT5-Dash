"""Catch automatic conclusions from selected survivors or unpaired cost copies."""
from dataclasses import replace
import importlib
import json
import random
import subprocess
import sys
from fractions import Fraction

import pytest

from services.research.contracts import (
    BootstrapResult, EvaluationResult, EventTime, QualityIndex, QualityIssue, QualityScope,
    ResearchError, SeriesKey, TimeRange, canonical_json, from_dict, to_jsonable,
)
from tests.research.cost_fixture import KEY, MON
from tests.research.evaluation_fixture import B, DAY, WEEK, cohort, job, protocol, record

START = 1782086400  # Monday June 22, 2026, UTC
OTHER = SeriesKey('other-feed', 'OTHER', 'M15')
ALIAS = SeriesKey('other-feed', 'TEST.alias', 'M15')


def api():
    return importlib.import_module('services.research.evaluation')


def p(**changes):
    return protocol(**(dict(development=TimeRange(START-WEEK, START),
                           holdout=TimeRange(START, START+20*WEEK), embargo_seconds=0) | changes))


def sample(*, closed=100, weeks=20, net=1, stress=1, series=KEY, prefix='', **changes):
    rows = []
    for i in range(closed):
        entry = START+(i % weeks)*WEEK+100+i
        baseline = record(prefix+str(i), decision=entry-1, entry=entry, exit=entry+1,
                          gross_r=max(net, stress if stress is not None else net)+1,
                          cost_r=max(net, stress if stress is not None else net)+1-net,
                          series=series, **changes)
        rows.append(baseline)
        if stress is not None:
            cost = baseline.trade.gross_r-stress
            rows.append(replace(baseline, scenario='stress', cost_r=cost, net_r=stress,
                                resolved_rule=replace(baseline.resolved_rule, scenario='stress')))
    return tuple(rows)


def run(rows=None, *, prot=None, quality=None, cohorts=None):
    return api().evaluate(sample() if rows is None else rows, prot or p(),
        quality=quality if quality is not None else QualityIndex((job('a'),), ()),
        cohorts=cohorts if cohorts is not None else (cohort(),))


def result(rows=None, **kwargs):
    return run(rows, **kwargs).cohorts['test']


def labels(*pairs):
    return {'series_metadata': [dict(series=to_jsonable(key), canonical_symbol=name,
                                    asset_class='synthetic') for key, name in pairs]}


def test_constant_paired_positive_returns_are_conditionally_favorable():
    r = result()
    assert r['classification'] == 'favorable_conditional'
    for scenario in ('baseline', 'stress'):
        assert r['scenarios'][scenario]['interval'] == dict(lower_r=1, upper_r=1, expectancy_r=1)
        assert r['scenarios'][scenario]['valid'] == 2000
    assert not r['reasons']


def test_baseline_negative_rule_does_not_invent_stress_requirement():
    r = result(sample(net=-1, stress=None))
    assert r['classification'] == 'unfavorable'
    assert r['scenarios']['baseline']['interval']['upper_r'] == -1
    assert 'missing_scenario' in r['scenarios']['stress']['reasons']


@pytest.mark.parametrize('closed,weeks', [(99, 20), (100, 19)])
def test_minimum_original_sample_is_not_rounded_up(closed, weeks):
    assert result(sample(closed=closed, weeks=weeks))['classification'] == 'inconclusive'


def stub_bounds(monkeypatch, *, bounds=None, valid=2000):
    # Only exact threshold/boundary tests replace stochastic calculation; all
    # blocks, original net validation, quality and evaluator decisions remain real.
    def bootstrap(blocks, prot):
        outputs = [{} for _ in range(4)]
        for key, group in blocks.groups.items():
            scenario = group['dimensions']['scenario']
            lower, upper = (bounds or {}).get(scenario, (1, 1))
            values = (dict(lower_r=lower, upper_r=upper, expectancy_r=1), valid,
                      prot.resamples-valid, [])
            for out, value in zip(outputs, values, strict=True):
                out[key] = dict(by_series={s: value for s in group['by_series']},
                                pooled_trade_diagnostic=value)
        return BootstrapResult(outputs[0], tuple((0,)*len(blocks.weeks) for _ in range(prot.resamples)),
                               outputs[1], outputs[2], outputs[3])
    monkeypatch.setattr(api(), 'bootstrap_expectancy', bootstrap)


@pytest.mark.parametrize('valid,want', [(1899, 'inconclusive'), (1900, 'favorable_conditional')])
def test_exact_95_percent_valid_draw_boundary(monkeypatch, valid, want):
    stub_bounds(monkeypatch, valid=valid)
    assert result()['classification'] == want


@pytest.mark.parametrize('base,stress', [((0, 1), (1, 1)), ((-1, 0), (-2, -1)), ((1, 1), (-1, -1))])
def test_bounds_require_strict_signs(monkeypatch, base, stress):
    stub_bounds(monkeypatch, bounds={'baseline': base, 'stress': stress})
    assert result()['classification'] == 'inconclusive'


def test_classifications_require_scoped_quality_and_matching_cost_samples():
    for net in (1, -1):
        q = QualityIndex((job('a'),), (QualityIssue('clock', 'blocking', {}, QualityScope(job_id='a')),))
        r = result(sample(net=net), quality=q)
        assert r['classification'] == 'inconclusive'
        assert 'blocking_quality' in r['reasons']
    rows = sample()
    r = result(rows[:-1])
    assert r['classification'] == 'inconclusive'
    assert 'scenario_record_mismatch' in r['reasons']
    # A warning remains visible but does not invalidate a healthy result.
    q = QualityIndex((job('a'),), (QualityIssue('notice', 'warning', {}, QualityScope()),))
    assert result(quality=q)['classification'] == 'favorable_conditional'


@pytest.mark.parametrize('net', [1, -1])
@pytest.mark.parametrize('changes', [dict(net_r=None), dict(net_r=999), dict(resolved_rule=None),
                                   dict(cost_r=-1)])
def test_missing_or_fabricated_net_blocks_both_automatic_conclusions(net, changes):
    rows = list(sample(net=net))
    rows[0] = replace(rows[0], **changes)
    r = result(rows)
    assert r['classification'] == 'inconclusive'
    assert r['scenarios']['baseline']['interval']['lower_r'] is None
    assert r['denominators']['cost_coverage']['baseline']['unknown_closed'] == 1


def test_gross_only_is_inconclusive():
    rows = tuple(replace(r, scenario='gross_only', cost_r=None, net_r=None, resolved_rule=None)
                 for r in sample(stress=None))
    r = result(rows)
    assert r['classification'] == 'inconclusive'
    assert 'missing_scenario' in r['scenarios']['baseline']['reasons']
    assert r['denominators']['native_records'] == 100


def test_ambiguous_entry_week_blocks_classification_not_description():
    rows = sample(closed=99)+tuple(replace(r, trade=replace(r.trade,
        entry_time_utc=None, entry_event=EventTime(START+WEEK-1, START+WEEK+1)))
        for r in sample(closed=1, prefix='ambiguous'))
    r = result(rows)
    assert r['classification'] == 'inconclusive'
    assert r['scenarios']['baseline']['ambiguous_record_ids'] == ('ambiguous0',)
    assert r['denominators']['eligible_closed'] == 100
    assert r['descriptive_by_entry_year_utc']['groups']['by_symbol'][0]['counts']['closed'] == 100


def test_zero_signal_clean_cohort_is_inconclusive_not_unfavorable():
    r = result(())
    assert r['classification'] == 'inconclusive'
    assert r['denominators']['native_records'] == 0
    assert r['denominators']['matched_jobs'] == 1
    assert r['expected_jobs'][0]['status'] == 'complete'
    assert r['scenarios']['baseline']['closed_count'] == 0


def test_scenario_copies_do_not_double_denominators():
    r = result()
    d = r['denominators']
    assert d['native_records'] == d['holdout_native_records'] == d['eligible_closed'] == 100
    assert d['statuses'] == {'closed': 100}
    assert d['sample_statuses'] == {'eligible': 100}
    assert d['cost_coverage']['baseline']['known_closed'] == 100
    assert d['cost_coverage']['stress']['known_closed'] == 100
    assert r['partitions']['holdout']['native_count'] == 100
    assert r['partitions']['holdout']['observation_count'] == 200
    assert set(r['partitions']) == {'development', 'holdout', 'purged', 'carry_in', 'censored', 'outside'}
    assert 'not_funded_portfolio_equity' in r['limitations']


def test_cohort_filters_are_causal_and_do_not_erase_expected_jobs():
    q = QualityIndex((job('a'), job('b', OTHER, status='error')), ())
    c = cohort(series=(KEY, OTHER), filters=dict(labels((KEY, 'A'), (OTHER, 'B')),
        where={'session': ['london'], 'direction': ['long'], 'entry_year_utc': [2026]}))
    r = result(sample(tags={'session': 'london'}), quality=q, cohorts=(c,),
               prot=p(primary_series=(KEY, OTHER)))
    assert r['classification'] == 'inconclusive'
    assert r['denominators']['expected_jobs'] == 2
    assert r['denominators']['failed_jobs'] == 1
    assert len(r['expected_jobs']) == 2
    independent = cohort(filters={'where': {'session': ['london'], 'killzone': ['none']}})
    assert result(sample(tags={'session': 'london', 'killzone': 'none'}), cohorts=(independent,))[
        'classification'] == 'favorable_conditional'


@pytest.mark.parametrize('filters', [{'where': {'gross_r': [1]}}, {'outcome': ['win']},
    {'where': {'session': 'london'}}, {'where': {'entry_year_utc': [True]}}])
def test_unknown_filter_keys_and_outcome_predicates_are_rejected(filters):
    with pytest.raises(ResearchError) as exc:
        result(cohorts=(cohort(filters=filters),))
    assert exc.value.code == 'invalid_cohort'


@pytest.mark.parametrize('metadata,primary', [(False, (KEY, OTHER)), (True, (KEY,))])
def test_pooling_requires_complete_metadata_and_protocol_primaries(metadata, primary):
    c = cohort(series=(KEY, OTHER), filters=labels((KEY, 'A'), (OTHER, 'B')) if metadata else {})
    r = result(sample()+sample(series=OTHER, prefix='o'), cohorts=(c,),
               prot=p(primary_series=primary), quality=QualityIndex((job('a'), job('b', OTHER)), ()))
    assert r['classification'] == 'inconclusive'
    assert 'unresolved_primary_series' in r['reasons']


def test_duplicate_aliases_without_declared_primary_block_pooling():
    c = cohort(series=(KEY, ALIAS), filters=labels((KEY, 'A'), (ALIAS, 'A')))
    r = result(sample()+sample(series=ALIAS, prefix='alias'), cohorts=(c,),
               prot=p(primary_series=(KEY,)), quality=QualityIndex((job('a'), job('b', ALIAS)), ()))
    assert r['classification'] == 'inconclusive'
    assert r['denominators']['native_records'] == 200  # no retrospective auto-drop
    assert 'unresolved_primary_series' in r['reasons']


def test_cross_series_interval_uses_aggregate_draws_not_mean_limits():
    # Every week: five +2 R trades A, fifteen -1 R trades B => -0.25,
    # not the +0.5 mean of the two constant per-series limits.
    rows = sample(net=2, stress=None)+sample(series=OTHER, prefix='o', closed=300, net=-1, stress=None)
    c = cohort(series=(KEY, OTHER), filters=labels((KEY, 'A'), (OTHER, 'B')))
    r = result(rows, cohorts=(c,), prot=p(primary_series=(KEY, OTHER)),
               quality=QualityIndex((job('a'), job('b', OTHER)), ()))
    assert r['classification'] == 'unfavorable'
    assert r['scenarios']['baseline']['interval'] == dict(lower_r=-.25, upper_r=-.25, expectancy_r=-.25)
    assert r['scenarios']['baseline']['by_series'][canonical_json(KEY)]['interval']['lower_r'] == 2


@pytest.mark.parametrize('sign', [1, -1])
@pytest.mark.parametrize('split_residual', [False, True])
def test_lossy_weekly_intermediates_cannot_reverse_either_conclusion(sign, split_residual):
    third = SeriesKey('third', 'THIRD', 'M15')
    fourth = SeriesKey('fourth', 'FOURTH', 'M15')
    values = ([(KEY, -1e16), (KEY, -1), (KEY, 0), (OTHER, 1e16), (third, .5)]
              if not split_residual else
              [(KEY, -1e16), (fourth, -1), (KEY, 0), (OTHER, 1e16), (third, .5)])
    series = (KEY, OTHER, third, fourth) if split_residual else (KEY, OTHER, third)
    rows = []
    for week in range(20):
        for i, (key, net) in enumerate(values):
            if split_residual:
                net = net if (i < 3) == (week % 2 == 0) else 0
            t = START+week*WEEK+10+i
            for scenario in ('baseline', 'stress'):
                rows.append(record(f'{week}-{i}', decision=t-1, entry=t, exit=t+1,
                    series=key, scenario=scenario, gross_r=sign*net, cost_r=0))
    # Exact decimal total is -0.5/week; a lossy float sum would flip it to +0.5.
    exact = sum((Fraction(str(r.net_r)) for r in rows if r.scenario == 'baseline'), Fraction(0))/100
    assert exact == Fraction(-sign, 20 if split_residual else 10)
    c = cohort(series=series, filters=labels(*((k, str(i)) for i, k in enumerate(series))))
    r = result(rows, cohorts=(c,), prot=p(primary_series=series),
               quality=QualityIndex(tuple(job(str(i), k) for i, k in enumerate(series)), ()))
    assert r['classification'] == 'inconclusive'
    for scenario in ('baseline', 'stress'):
        assert r['scenarios'][scenario]['interval'] == dict(lower_r=None, upper_r=None, expectancy_r=None)
        assert 'numeric_precision_loss' in r['scenarios'][scenario]['reasons']
        assert r['scenarios'][scenario]['valid'] == 0


def test_impossible_path_cannot_explain_partial_job_to_evaluator():
    q = QualityIndex((job('a', status='partial', paths=('main',)),),
        (QualityIssue('adapter_failure', 'blocking', {}, QualityScope(job_id='a', path='nonexistent')),))
    with pytest.raises(ResearchError) as exc:
        result(quality=q)
    assert exc.value.code == 'invalid_quality_index'


def test_annual_unknown_and_predeclared_era_diagnostics():
    unknown = record('unknown', entry=None, decision=START+1, exit=None, status='not_entered', gross_r=None)
    r = result(sample()+ (unknown,))
    years = {x['key']['entry_year_utc'] for x in r['descriptive_by_entry_year_utc']['groups']['by_symbol']}
    assert years == {2026, 'unknown'}
    c = cohort(filters={'where': {'entry_year_utc': [2024, 2025]}})
    era = result(sample()+ (unknown,), cohorts=(c,))
    assert era['denominators']['native_records'] == 0
    assert era['denominators']['expected_jobs'] == 1
    assert era['classification'] == 'inconclusive'


def test_variants_and_ict_paths_never_share_a_classification():
    rows = sample(path='limit')+sample(prefix='other', path='m5', variant_id='v2', net=-1, stress=None)
    cohorts = (cohort('limit', path='limit'), cohort('m5', path='m5', variant='v2'))
    evaluated = run(rows, cohorts=cohorts, quality=QualityIndex((job('a', paths=('limit', 'm5')),), ()))
    assert evaluated.cohorts['limit']['classification'] == 'favorable_conditional'
    assert evaluated.cohorts['m5']['classification'] == 'unfavorable'


def test_missing_baseline_ids_cannot_be_reconstructed_from_stress():
    rows = tuple(r for r in sample() if r.scenario != 'baseline' or r.trade.record_id != '0')
    r = result(rows)
    assert r['classification'] == 'inconclusive'
    assert r['denominators']['native_records'] == 100
    assert r['scenarios']['baseline']['closed_count'] == 99


def test_duplicate_cohort_ids_and_inconsistent_native_copies_fail_closed():
    with pytest.raises(ResearchError) as exc:
        run(cohorts=(cohort(), cohort()))
    assert exc.value.code == 'invalid_cohort'
    rows = list(sample())
    rows[1] = replace(rows[1], trade=replace(rows[1].trade, gross_r=9))
    with pytest.raises(ResearchError) as exc:
        run(rows)
    assert exc.value.code == 'inconsistent_scenario_records'


def test_evaluation_is_pure_repeatable_and_strict_json(tmp_path):
    rows, prot, q, cs = sample(), p(), QualityIndex((job('a'),), ()), (cohort(),)
    before = canonical_json([rows, prot, q, cs])
    state = random.getstate()
    r = run(rows, prot=prot, quality=q, cohorts=cs)
    assert canonical_json(r) == canonical_json(run(tuple(reversed(rows)), prot=prot, quality=q, cohorts=cs))
    assert canonical_json([rows, prot, q, cs]) == before
    assert random.getstate() == state
    assert from_dict(EvaluationResult, json.loads(canonical_json(r))) == r
    assert not tuple(tmp_path.iterdir())


def test_import_and_empty_evaluation_under_inherited_offline_sentinels():
    # Parent itself runs through spawn_offline_pytest; isolated child inherits
    # the same sitecustomize, PYTHONPATH and no-bytecode environment.
    completed = subprocess.run([sys.executable, '-B', '-c',
        'from services.research.evaluation import evaluate; '
        'from tests.research.evaluation_fixture import protocol; '
        'from services.research.contracts import QualityIndex; '
        'assert not evaluate((),protocol(),quality=QualityIndex((),()),cohorts=()).cohorts'],
        capture_output=True, text=True, check=False)
    assert completed.returncode == 0, completed.stderr


def test_runner_quality_index_flows_to_evaluator_without_terminal(tmp_path):
    from services.research.runner import run_research as replay
    from tests.research.runner_fixture import frozen_case, registry
    from tests.research.test_extension_contract import FixtureAdapter

    class InWindowAdapter(FixtureAdapter):
        def run(self, data, config):
            out = super().run(data, config)
            return replace(out, records=tuple(replace(t, decision_time_utc=MON+900,
                decision_event=EventTime(MON+900, MON+900), entry_time_utc=MON+901,
                entry_event=EventTime(MON+901, MON+901)) for t in out.records))

    spec, dataset, _ = frozen_case(tmp_path, symbols=('GOOD', 'FAIL'), parameters={'fail_symbol': 'FAIL'})
    keys = tuple(sorted(spec.protocol.primary_series, key=lambda k: k.broker_symbol))
    good = next(k for k in keys if k.broker_symbol == 'GOOD')
    cs = (cohort('good', (good,), variant='v0'),
          cohort('combined', keys, variant='v0', filters=labels(*((k, k.broker_symbol) for k in keys))))
    spec = replace(spec, cohorts=cs, protocol=replace(spec.protocol, min_closed=1, min_nonempty_weeks=1))
    native = replay(spec, dataset, registry=registry(InWindowAdapter))
    rows = tuple(r for j in native.jobs for r in j.records)
    evaluated = api().evaluate(rows, spec.protocol, quality=native.quality, cohorts=cs)
    assert evaluated.cohorts['good']['classification'] == 'favorable_conditional'
    assert evaluated.cohorts['combined']['classification'] == 'inconclusive'
    assert evaluated.cohorts['combined']['denominators']['expected_jobs'] == 2
    assert evaluated.cohorts['combined']['denominators']['failed_jobs'] == 1
