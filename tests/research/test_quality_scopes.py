"""Catch disappearing expected jobs and unjustified causal-quality narrowing."""
from dataclasses import replace
import importlib

import pytest

from services.research.contracts import (
    QualityIndex, QualityIssue, QualityScope, ResearchError, SeriesKey, TimeRange, canonical_json,
)
from tests.research.cost_fixture import KEY
from tests.research.evaluation_fixture import B, DAY, cohort, job, protocol

OTHER = SeriesKey('other-feed', 'OTHER', 'M15')
M5 = SeriesKey(KEY.source_uid, KEY.broker_symbol, 'M5')
H1 = SeriesKey(KEY.source_uid, KEY.broker_symbol, 'H1')


def issue(code='defect', *, severity='blocking', evidence=None, interval=None, **scope):
    return QualityIssue(code, severity, evidence or {}, QualityScope(**scope), interval)


def scoped(quality, c=None, p=None):
    return importlib.import_module('services.research.evaluation').quality_for_cohort(
        quality, c or cohort(), p or protocol())


def codes(issues):
    return {i.code for i in issues}


def test_failed_zero_trade_member_blocks_declared_cohort_only():
    quality = QualityIndex((job('a'), job('b', OTHER, status='error')), ())
    assert 'failed_expected_job' in codes(scoped(quality, cohort(series=(KEY, OTHER))))
    assert not scoped(quality)


def test_missing_expected_job_cannot_disappear():
    issues = scoped(QualityIndex((job('a'),), ()), cohort(series=(KEY, OTHER)))
    assert codes(issues) == {'missing_expected_job'}
    assert issues[0].scope.series == OTHER
    assert issues[0].severity == 'blocking'


@pytest.mark.parametrize('changes,want', [({'dependencies': (M5,)}, 'missing_job_dependency'),
                                         ({'paths': ('other',)}, 'missing_job_path')])
def test_missing_dependency_or_path_blocks(changes, want):
    assert want in codes(scoped(QualityIndex((replace(job('a'), **changes),), ())))


def test_multiple_jobs_for_one_member_are_not_arbitrarily_selected():
    quality = QualityIndex((job('a'), job('b')), ())
    assert codes(scoped(quality)) == {'ambiguous_expected_job'}


@pytest.mark.parametrize('status', ['error', 'pending', 'typo'])
def test_noncomplete_status_is_not_assumed_healthy(status):
    assert 'failed_expected_job' in codes(scoped(QualityIndex((job('a', status=status),), ())))


def test_partial_job_requires_explanatory_scoped_issues():
    jobs = (job('a', status='partial', paths=('main', 'm5')),)
    assert codes(scoped(QualityIndex(jobs, ()))) == {'unexplained_partial_job'}
    warning = issue(severity='warning', job_id='a', path='m5')
    assert 'unexplained_partial_job' in codes(scoped(QualityIndex(jobs, (warning,))))
    explained = issue(job_id='a', variant_id='other', path='m5')
    assert not scoped(QualityIndex(jobs, (explained,)))
    assert codes(scoped(QualityIndex(jobs, (explained,)), cohort(variant='other', path='m5'))) == {'defect'}


@pytest.mark.parametrize('scope,evidence', [
    (dict(job_id='a', path='nonexistent'), {}),
    (dict(job_id='a'), {'dependent_paths': ['nonexistent']}),
])
def test_impossible_job_path_references_are_rejected(scope, evidence):
    quality = QualityIndex((job('a', status='partial'),), (issue(evidence=evidence, **scope),))
    with pytest.raises(ResearchError) as exc:
        scoped(quality)
    assert exc.value.code == 'invalid_quality_index'


@pytest.mark.parametrize('scope,evidence', [
    (dict(path='nonexistent'), {}),
    ({}, {'dependent_paths': ['nonexistent']}),
])
def test_global_issue_on_unadvertised_paths_does_not_explain_partial_job(scope, evidence):
    quality = QualityIndex((job('a', status='partial'),), (issue(evidence=evidence, **scope),))
    assert 'unexplained_partial_job' in codes(scoped(quality))


def test_global_blocking_and_warning_scopes():
    quality = QualityIndex((job('a'),), (issue('global'), issue('notice', severity='warning')))
    assert codes(scoped(quality)) == {'global', 'notice'}
    assert {i.code: i.severity for i in scoped(quality)} == {'global': 'blocking', 'notice': 'warning'}


@pytest.mark.parametrize('field,value,applies', [
    ('strategy_id', 'other', False), ('variant_id', 'other', False), ('path', 'other', False),
    ('job_id', 'b', False), ('series', OTHER, False),
    ('strategy_id', '*', True), ('variant_id', '*', True), ('path', '*', True),
    ('job_id', '*', True), ('series', M5, True),
])
def test_literal_and_wildcard_scopes_and_all_dependencies(field, value, applies):
    jobs = (job('a', dependencies=(KEY, M5)), job('b', OTHER))
    issues = scoped(QualityIndex(jobs, (issue(**{field: value}),)))
    assert ('defect' in codes(issues)) is applies


def test_missing_m5_does_not_block_independent_limit_cohort():
    defect = issue('missing_m5', job_id='a', series=M5, path='m5', evidence={'dependent_paths': ['m5']})
    quality = QualityIndex((job('a', H1, paths=('limit', 'm5'), dependencies=(H1, M5)),), (defect,))
    assert not scoped(quality, cohort(series=(H1,), path='limit'))
    assert codes(scoped(quality, cohort(series=(H1,), path='m5'))) == {'missing_m5'}


def test_supplied_incomplete_m5_blocks_limit_and_m5():
    defect = issue('incomplete_m5', job_id='a', series=M5,
                   evidence={'dependent_paths': ['limit', 'm5']})
    quality = QualityIndex((job('a', H1, paths=('limit', 'm5'), dependencies=(H1, M5)),), (defect,))
    for path in ('limit', 'm5'):
        assert codes(scoped(quality, cohort(series=(H1,), path=path))) == {'incomplete_m5'}


def test_conflicting_path_evidence_cannot_suppress_issue():
    defect = issue(job_id='a', series=M5, path='m5', evidence={'dependent_paths': ['limit']})
    quality = QualityIndex((job('a', paths=('limit', 'm5'), dependencies=(KEY, M5)),), (defect,))
    for path in ('limit', 'm5'):
        assert 'defect' in codes(scoped(quality, cohort(path=path)))


def test_clock_or_context_issue_without_causal_proof_covers_job():
    defect = issue('historical_clock_approximation', job_id='a', series=M5,
                   interval=TimeRange(B-10*DAY, B-9*DAY),
                   evidence={'causal_reach_proven': True})
    j = replace(job('a', dependencies=(KEY, M5)), causal_intervals=(TimeRange(B, B+DAY),))
    c = cohort(filters={'where': {'entry_year_utc': [2025], 'session': ['london']}})
    assert codes(scoped(QualityIndex((j,), (defect,)), c)) == {'historical_clock_approximation'}


@pytest.mark.parametrize('quality', [
    QualityIndex((job('a'), job('a', OTHER)), ()),
    QualityIndex((job('a'),), (issue(job_id='missing'),)),
    QualityIndex((job('a'),), (issue(job_id='a', series=OTHER),)),
    QualityIndex((job('a', dependencies=(KEY, OTHER)),), ()),
    QualityIndex((job('a'),), (issue(severity='quiet'),)),
    QualityIndex((job('a'),), (issue(evidence={'dependent_paths': 'm5'}),)),
])
def test_invalid_inventory_references_fail_closed(quality):
    with pytest.raises(ResearchError) as exc:
        scoped(quality)
    assert exc.value.code == 'invalid_quality_index'


def test_quality_is_deduplicated_sorted_and_immutable():
    a, z = issue('a'), issue('z', severity='warning')
    quality = QualityIndex((job('a'),), (z, a, z))
    before = canonical_json(quality)
    result = scoped(quality)
    assert tuple(canonical_json(i) for i in result) == tuple(sorted({canonical_json(a), canonical_json(z)}))
    assert canonical_json(quality) == before


def test_quality_public_entry_validates_protocol_and_cohort():
    quality = QualityIndex((job('a'),), ())
    with pytest.raises(ResearchError) as exc:
        scoped(quality, p=protocol(seed=True))
    assert exc.value.code == 'invalid_evaluation_protocol'
    with pytest.raises(ResearchError) as exc:
        scoped(quality, c=cohort(series=()))
    assert exc.value.code == 'invalid_cohort'
