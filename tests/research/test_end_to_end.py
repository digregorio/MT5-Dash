"""Real, nonempty fixture replay through publication; no operational dependencies.

Breaks caught: skipped replay, dropped audit/cohorts, a registry special-case,
partial data advertised as a negative result, or a zero-signal benchmark.
"""
from dataclasses import replace
import hashlib
import importlib
import importlib.util
import json

import pytest

from services.research.contracts import DatasetSpec, TimeRange, from_dict, to_jsonable


def benchmark():
    assert importlib.util.find_spec('scripts.benchmark_research'), 'offline benchmark integration absent'
    return importlib.import_module('scripts.benchmark_research')


def test_benchmark_synthetic_baseline_captures_current_dependency_closure():
    # A newly imported local module must be fingerprinted, not exempted from
    # provenance or discovered only after expensive fixture acquisition.
    from services.research.fingerprints import capture_code
    from services.research.runner import _RESOURCES
    b = benchmark()
    code = capture_code(b._baseline(),repository=b.ROOT,resources=_RESOURCES)
    assert {'api/research.py','services/research_dashboard.py'} <= set(code.baseline.source_manifest)
    assert code.baseline.approval_reference == 'synthetic-test-scope-only; NOT approval for a real campaign'


@pytest.mark.parametrize('relative', [
    'ops.sqlite.', 'ops.sqlite ', 'ops.sqlite:review',
    'parent./result.json', 'parent /result.json', 'parent:review/result.json',
])
def test_benchmark_rejects_output_alias_before_fixture_persistence(tmp_path, monkeypatch, relative):
    from services.research.contracts import ResearchError
    b = benchmark()
    def forbidden(*args, **kwargs):
        pytest.fail('unsafe output reached expensive fixture construction')
    monkeypatch.setattr(b, 'build_fixture', forbidden)
    with pytest.raises(ResearchError, match='unsafe_path'):
        b.run_benchmark(strategy='dst', bars=576, workers=1, memory_budget_mb=512,
                        output=tmp_path/relative)
    assert not list(tmp_path.iterdir())


@pytest.fixture(scope='module')
def integrated_case(tmp_path_factory):
    b = benchmark()
    root = tmp_path_factory.mktemp('nonempty-integration')
    operations = root/'operations.fixture'
    operations.write_bytes(b'fixture-only operational store sentinel')
    before = hashlib.sha256(operations.read_bytes()).hexdigest()
    dataset, acquisition, provider = b.build_fixture(root/'inputs',bars=576,
        symbols=('GOLD','SECOND'),timeframes=('M15','M5'))
    yield b,root,dataset,acquisition,provider
    assert hashlib.sha256(operations.read_bytes()).hexdigest() == before


@pytest.mark.parametrize('strategy,mode',[('dst',None),('ict','native_input_parity'),('ict','historical_verified')])
def test_nonempty_acquire_freeze_cost_metrics_report_and_deterministic_resume(integrated_case,strategy,mode,monkeypatch):
    from services.research import artifacts
    from services.research.registry import default_registry
    from services.research.reporting import regenerate_report
    b,root,dataset,acquisition,provider = integrated_case
    assert acquisition.status == 'complete'
    assert sum(c.revisions for c in acquisition.reports) > 0
    assert len(dataset.manifest.semantic['series']) == 4
    assert provider.real_provider_calls == 0 and provider.fetch_calls >= 4
    spec = b.fixture_spec(dataset,strategy=strategy,clock_mode=mode)
    path = artifacts.execute_run(spec,dataset,default_registry(),root/f'{strategy}-{mode}').root
    bundle = artifacts.read_bundle(path)
    run = bundle['run']
    records = tuple(r for job in run.jobs for r in job.records)
    assert run.status == 'complete', to_jsonable(run.quality)
    assert records and {r.scenario for r in records} == {'baseline','stress'}
    assert {r.trade.series.broker_symbol for r in records} == {'GOLD','SECOND'}
    if strategy == 'dst':
        assert any(r.trade.status == 'closed' for r in records)
    else:
        assert len({r.trade.opportunity_id for r in records}) > 0
        assert {r.trade.path for r in records} <= {'limit','m5'}
        for job in run.jobs:
            assessment = job.diagnostics['variants']['v0']['clock_assessment']
            assert assessment['operational_parity'] == 'not_claimed'
            assert assessment['historical_fidelity'] == ('pass' if mode=='historical_verified' else 'unverified')
    publication = run.diagnostics['publication']
    assert publication['spec']['cost_mode'] == 'net_scenarios'
    assert publication['spec']['protocol']['cost_regime_policy'] == 'entry_locked'
    assert publication['code']['baseline']['source_manifest']
    assert all(a['attempt_count'] and a['effective_segments'] for a in publication['dataset']['audit'])
    report = (path/'report.md').read_text(encoding='utf-8')
    assert 'inconclusive' in report and 'entry_locked' in report and 'effective_segments' in report
    assert all(c.cohort_id in report for c in spec.cohorts)
    before = {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in path.iterdir() if p.is_file()}
    def prohibited(*args,**kwargs): raise AssertionError('resume must not replay')
    monkeypatch.setattr(artifacts,'run_research',prohibited)
    again = artifacts.execute_run(spec,dataset,default_registry(),root/f'{strategy}-{mode}')
    assert again.root == path
    regenerate_report(path)
    assert before == {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in path.iterdir() if p.is_file()}


def test_third_registered_adapter_runs_unchanged_pipeline(integrated_case):
    from services.research.artifacts import execute_run,read_bundle
    from services.research.registry import default_registry
    from .test_extension_contract import FixtureAdapter
    b,root,dataset,_,_ = integrated_case
    registry = default_registry()
    registry.register('fixture',FixtureAdapter)
    spec = b.fixture_spec(dataset,strategy='fixture')
    bundle = read_bundle(execute_run(spec,dataset,registry,root/'third').root)
    assert bundle['run'].status == 'complete'
    assert len(bundle['run'].jobs) == 2
    assert all(j.records for j in bundle['run'].jobs)
    assert all(c.cohort_id in bundle['evaluation'].cohorts for c in spec.cohorts)


def test_missing_context_and_short_tail_never_become_negative_evidence(tmp_path):
    from services.research.artifacts import execute_run,read_bundle
    from services.research.registry import default_registry
    b = benchmark()
    dataset, acquisition, _ = b.build_fixture(tmp_path/'partial',bars=576,missing_context=True)
    assert acquisition.status == 'partial'
    spec = b.fixture_spec(dataset,strategy='ict',clock_mode='historical_verified')
    path = execute_run(spec,dataset,default_registry(),tmp_path/'result').root
    bundle = read_bundle(path)
    run = bundle['run']
    assert run.quality.issues
    report = (path/'report.md').read_text(encoding='utf-8')
    assert 'inconclusive' in report or 'PARTIAL' in report
    assert all(c.cohort_id in report for c in spec.cohorts)
    # Same genuine fixture, but evaluation ends just before the last motif:
    # later decisions/exits remain tail/outside, never an extra independent run.
    full,_,_ = b.build_fixture(tmp_path/'full',bars=576)
    tail_spec = b.fixture_spec(full,strategy='dst')
    end = tail_spec.evaluation.start + 30*900
    tail_spec = replace(tail_spec,campaign_id='tail-cut',evaluation=TimeRange(tail_spec.evaluation.start,end),
        protocol=replace(tail_spec.protocol,development=TimeRange(tail_spec.evaluation.start,end-900),
                         holdout=TimeRange(end-900,end)))
    tail = read_bundle(execute_run(tail_spec,full,default_registry(),tmp_path/'tail-result').root)
    assert any(r.trade.sample_status == 'outside' for j in tail['run'].jobs for r in j.records)
    assert all(e['classification']=='inconclusive' for e in tail['evaluation'].cohorts.values())
    from services.research.archive import HistoryArchive
    from services.research.datasets import freeze_dataset
    selection = from_dict(DatasetSpec,full.manifest.semantic['spec'])
    archive = HistoryArchive(tmp_path/'full/archive.sqlite',root=tmp_path/'full',forbidden=())
    try:
        short = freeze_dataset(archive,replace(selection,evaluation=tail_spec.evaluation,tail=None),
                               tmp_path/'full/no-tail')
    finally:
        archive.close()
    short_spec = replace(tail_spec,dataset_id=short.manifest.dataset_id,campaign_id='no-tail')
    no_tail = read_bundle(execute_run(short_spec,short,default_registry(),tmp_path/'no-tail-result').root)
    assert any(r.trade.status == 'open' for j in no_tail['run'].jobs for r in j.records)
    assert all(e['classification']=='inconclusive' for e in no_tail['evaluation'].cohorts.values())


def test_public_benchmark_help_and_invalid_policy_never_import_mt5(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    guard = tmp_path/'MetaTrader5.py'
    guard.write_text("raise RuntimeError('SDK_IMPORT_FORBIDDEN')\n",encoding='utf-8')
    env = dict(os.environ,PYTHONPATH=str(tmp_path)+os.pathsep+str(root))
    env.pop('RESEARCH_TEST_ROOT',None)
    command = [sys.executable,'-B',str(root/'scripts/benchmark_research.py')]
    help_result = subprocess.run([*command,'--help'],cwd=tmp_path,env=env,capture_output=True,text=True,timeout=60)
    assert help_result.returncode == 0, help_result.stderr
    invalid = subprocess.run([*command,'--strategy','dst','--bars','0','--output',str(tmp_path/'invalid.json')],
        cwd=tmp_path,env=env,capture_output=True,text=True,timeout=60)
    assert invalid.returncode == 2 and 'SDK_IMPORT_FORBIDDEN' not in invalid.stderr
    assert set(p.name for p in tmp_path.iterdir()) == {'MetaTrader5.py'}


@pytest.mark.parametrize('strategy',['dst','ict'])
def test_benchmark_measures_real_nonempty_work_and_repeatable_content(tmp_path,strategy):
    b = benchmark()
    first = b.run_benchmark(strategy=strategy,bars=576,workers=1,memory_budget_mb=512,
                            output=tmp_path/'first.json')
    second = b.run_benchmark(strategy=strategy,bars=576,workers=1,memory_budget_mb=512,
                             output=tmp_path/'second.json')
    assert first['source'] == 'fixture' and first['real_provider_calls'] == 0
    assert first['status'] == 'complete' and first['counts']['records'] > 0
    assert first['counts']['replays'] == 1 and first['counts']['bars_read'] >= 576
    assert all(first['seconds'][k] > 0 for k in ('acquisition','read','replay','costs','report'))
    assert first['memory']['estimated_reserved_bytes'] <= 512*1024*1024
    assert first['memory']['hard_rss_limit'] is False
    assert first['artifact_bytes'] > 0 and first['memory']['measured_process_peak_rss_bytes'] is not None
    assert first['hashes'] == second['hashes']
    assert json.loads((tmp_path/'first.json').read_text(encoding='utf-8')) == first
