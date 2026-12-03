"""Reports expose complete quality denominators and regenerate without replay."""
from dataclasses import replace
import importlib
import importlib.util
import json
import shutil

import pytest

from services.research.contracts import CohortSpec, QualityIssue, QualityScope, ResearchError
from .runner_fixture import frozen_case


def api():
    assert importlib.util.find_spec('services.research.reporting'), 'reporting absent'
    return importlib.import_module('services.research.reporting')


def test_report_is_regenerated_without_replay_or_mt5(tmp_path, monkeypatch):
    r = api()
    from services.research import artifacts as a
    spec, dataset, reg = frozen_case(tmp_path/'case')
    paths = a.execute_run(spec, dataset, reg, tmp_path/'results')
    text = (paths.root/'report.md').read_bytes()
    shutil.rmtree(dataset.path)
    (paths.root/'report.md').unlink()
    def blocked(*args, **kwargs):
        pytest.fail('regeneration must not access dataset/replay/MT5')
    monkeypatch.setattr(a, 'run_research', blocked)
    assert r.regenerate_report(paths.root).read_bytes() == text
    (paths.root/'metrics.json').write_text('{}', encoding='utf-8')
    with pytest.raises(ResearchError, match='artifact_hash_mismatch'):
        r.regenerate_report(paths.root)


def test_report_preserves_quality_for_failed_empty_jobs(tmp_path):
    api()
    from services.research.artifacts import execute_run
    spec, dataset, reg = frozen_case(tmp_path/'case', symbols=('GOLD','SILVER'))
    keys = spec.protocol.primary_series
    cohorts = tuple(CohortSpec(k.broker_symbol, 'fixture','v0','main',(k,),{}) for k in keys)
    paths = execute_run(replace(spec, cohorts=cohorts, memory_budget_mb=1), dataset, reg, tmp_path/'results')
    text = (paths.root/'report.md').read_text(encoding='utf-8')
    for expected in ('PARTIAL','GOLD','SILVER','memory_budget_exceeded','inconclusive','denominators',
                     'entry_locked','coverage','context','tail','not_claimed','survival','funded portfolio'):
        assert expected in text


def test_report_keeps_all_variants_and_scenarios_not_only_best(tmp_path):
    api()
    from services.research.artifacts import execute_run
    spec, dataset, reg = frozen_case(tmp_path/'case', variants=2)
    paths = execute_run(spec, dataset, reg, tmp_path/'results')
    text = (paths.root/'report.md').read_text(encoding='utf-8')
    for expected in ('v0','v1','baseline','stress','gross','net','entry_utc','resamples','code_baseline','source_manifest'):
        assert expected in text


@pytest.fixture(scope='module')
def partial_diagnostic_bundle(tmp_path_factory):
    from services.research import artifacts as a
    root = tmp_path_factory.mktemp('partial-diagnostic-report')
    spec, dataset, reg = frozen_case(root/'case')
    key = spec.protocol.primary_series[0]
    spec = replace(spec, cohorts=(CohortSpec('declared', 'fixture', 'v0', 'main', (key,), {}),))
    complete = a.read_bundle(a.execute_run(spec, dataset, reg, root/'results').root)
    run = complete['run']
    job = run.jobs[0]
    assert job.records, 'fixture must exercise suppression of actual trade records'
    diagnostics = {'counters':{'bars':17,'replays':1},
                   'variants':{'v0':{'clock_assessment':{'evidence':'JOB-CLOCK-EVIDENCE-REVIEW'}}}}
    quality = replace(run.quality, issues=(*run.quality.issues, QualityIssue('partial_fixture', 'blocking', {}, QualityScope(job_id=job.fingerprint))))
    partial = replace(run, status='partial', quality=quality,
                      jobs=(replace(job, status='partial', diagnostics=diagnostics),))
    paths = a._publish(root/'partial', partial, complete['metrics'], complete['evaluation'])
    shutil.rmtree(dataset.path)
    return paths, job.fingerprint


@pytest.mark.parametrize('view', ['initial', 'regenerated', 'api'])
def test_partial_job_counters_and_clock_evidence_remain_accessible_without_trades(partial_diagnostic_bundle, view):
    from services.research import artifacts as a
    paths, job_id = partial_diagnostic_bundle
    data = a.read_bundle(paths.root)
    assert not data['run'].jobs
    assert not (paths.root/'trades.jsonl').exists()
    assert not (paths.root/'metrics.json').exists()
    if view == 'api':
        assert 'job_diagnostics' in data, 'verified partial diagnostics must be available separately from trades'
        jobs = data['job_diagnostics']
        assert jobs[job_id]['diagnostics']['counters'] == {'bars':17,'replays':1}
        assert 'JOB-CLOCK-EVIDENCE-REVIEW' in json.dumps(jobs)
        assert 'records' not in json.dumps(jobs)
    else:
        if view == 'regenerated':
            (paths.root/'report.md').unlink()
            api().regenerate_report(paths.root)
        text = (paths.root/'report.md').read_text(encoding='utf-8')
        assert 'JOB-CLOCK-EVIDENCE-REVIEW' in text
        assert '"bars": 17' in text and '"replays": 1' in text
        assert 'partial_fixture' in text and 'inconclusive' in text
        assert 'Suppressed for a PARTIAL run.' in text
        # Quality/evaluation may legitimately cite record IDs as audit evidence;
        # no actual CostedTrade payload or descriptive R results may escape.
        assert '"trade":' not in text
        assert '"gross_r":' not in text and '"net_r":' not in text
