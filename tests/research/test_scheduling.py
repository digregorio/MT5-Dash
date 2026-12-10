"""Whole physical jobs, safe spawn transport and cooperative memory refusal."""
from concurrent.futures import Future
from concurrent.futures.process import BrokenProcessPool
from dataclasses import replace
import os

import pytest

from services.research.contracts import ResearchError, canonical_json
from services.research import runner as r
from .runner_fixture import frozen_case, Checkpoints, registry
from .test_extension_contract import FixtureAdapter


class ProcessIdentityAdapter(FixtureAdapter):
    def run(self,data,config):
        return replace(super().run(data,config),diagnostics={'pid':os.getpid()})


def semantic(result):
    return (result.fingerprint,result.status,
            tuple((j.fingerprint,j.status,j.records,j.quality) for j in result.jobs),
            result.quality)


def test_one_and_two_workers_have_same_records(tmp_path):
    # Catches splitting a symbol chronologically, cross-source mixing, lost JSON
    # types and accidental inline fallback instead of a real spawned process.
    spec,ds,_=frozen_case(tmp_path,sources=('A','B'),variants=2)
    reg=registry(ProcessIdentityAdapter)
    one=r.run_research(spec,ds,reg)
    two=r.run_research(replace(spec,workers=2),ds,reg)
    assert one.status==two.status=='complete'
    assert semantic(one)==semantic(two)
    assert two.diagnostics['memory']['peak_active_jobs']==2
    assert two.diagnostics['memory']['peak_estimated_reserved_bytes']<=spec.memory_budget_mb*1024*1024
    assert len(two.jobs)==2 and all(len(j.records)==4 for j in two.jobs)
    assert {x.net_r for j in two.jobs for x in j.records}=={.95}
    assert all(j.diagnostics['counters']=={'series_loads':1,'replays':2,'bars':2} for j in two.jobs)
    assert all(v['diagnostics']['pid']!=os.getpid() for j in two.jobs
               for v in j.diagnostics['variants'].values())
    for j in two.jobs:
        memory=j.diagnostics['memory']
        assert memory['estimated_job_bytes']>0
        assert memory['estimated_loaded_job_bytes']>=memory['measured_loaded_python_bytes']>0
        assert memory['measured_process_peak_rss_bytes'] is None or memory['measured_process_peak_rss_bytes']>0


@pytest.mark.parametrize('workers',[1,2])
def test_estimated_budget_rejects_before_loading_without_truncation(tmp_path,monkeypatch,workers):
    # Catches a budget check placed after SQLite reads or a bar-tail workaround.
    spec,ds,reg=frozen_case(tmp_path)
    assert hasattr(r,'estimate_job_bytes'), 'job estimator absent'
    req=FixtureAdapter().requirements({})
    assert r.estimate_job_bytes(ds,req)>1024*1024
    def forbidden(*args,**kwargs):
        pytest.fail('refused job loaded data or started a process')
    monkeypatch.setattr(r,'load_series',forbidden)
    if hasattr(r,'ProcessPoolExecutor'):
        monkeypatch.setattr(r,'ProcessPoolExecutor',forbidden)
    cp=Checkpoints()
    result=r.run_research(replace(spec,workers=workers,memory_budget_mb=1),ds,reg,checkpoint=cp)
    assert result.status=='partial' and len(result.quality.jobs)==1 and not cp.saved
    assert result.jobs[0].status=='error' and result.jobs[0].records==()
    issue=next(q for q in result.quality.issues if q.code=='memory_budget_exceeded')
    assert issue.evidence['stage']=='before_load' and issue.evidence['bars_truncated']==0


def test_worker_failure_keeps_prior_checkpoints(tmp_path,monkeypatch):
    # A real completed job followed by a failed Future exercises the coordinator,
    # without killing a process or risking the host's memory.
    spec,ds,reg=frozen_case(tmp_path,symbols=('A','B'))
    assert hasattr(r,'ProcessPoolExecutor'), 'parallel scheduler absent'
    class FaultPool:
        def __init__(self,**kwargs):
            self.count=0
        def __enter__(self):
            return self
        def __exit__(self,*args):
            return False
        def submit(self,fn,payload):
            self.count+=1
            future=Future()
            if self.count==1:
                future.set_result(fn(payload))
            else:
                assert cp.saved, 'failed future was submitted before prior checkpoint'
                future.set_exception(BrokenProcessPool('synthetic worker death'))
            return future
    monkeypatch.setattr(r,'ProcessPoolExecutor',FaultPool)
    # One estimated reservation fits but two do not; a successful checkpoint
    # therefore exists before the failed future is even submitted.
    assert hasattr(r,'estimate_job_bytes'), 'job estimator absent'
    estimate=r.estimate_job_bytes(ds,FixtureAdapter().requirements({}))
    budget=(estimate+1024*1024-1)//(1024*1024)
    cp=Checkpoints()
    result=r.run_research(replace(spec,workers=2,memory_budget_mb=budget),ds,reg,checkpoint=cp)
    assert result.status=='partial' and len(result.jobs)==len(result.quality.jobs)==2
    assert sorted(j.status for j in result.jobs)==['complete','error']
    assert len(cp.saved)==1 and cp.values[cp.saved[0]].status=='complete'
    assert any(q.code=='worker_failure' and q.scope.job_id for q in result.quality.issues)


@pytest.mark.parametrize('workers',[1,2])
def test_capturable_memory_error_is_structured(tmp_path,workers):
    spec,ds,reg=frozen_case(tmp_path,parameters={'raise_memory':True})
    result=r.run_research(replace(spec,workers=workers),ds,reg)
    assert result.status=='partial' and result.jobs[0].status=='error'
    assert not result.jobs[0].records
    assert any(q.code=='memory_error' and q.scope.job_id for q in result.quality.issues)


def test_post_load_reestimate_refuses_without_replay(tmp_path,monkeypatch):
    # Catches trusting a corrupt/understated manifest count after data is loaded.
    spec,ds,reg=frozen_case(tmp_path)
    assert hasattr(r,'estimate_job_bytes'), 'job estimator absent'
    real=r.load_series
    def enlarged(*args):
        series=real(*args)
        return replace(series,bars=series.bars*2000)
    class NoReplay(FixtureAdapter):
        def run(self,*args):
            pytest.fail('post-load refusal still replayed')
    monkeypatch.setattr(r,'load_series',enlarged)
    estimate=r.estimate_job_bytes(ds,FixtureAdapter().requirements({}))
    budget=(estimate+1024*1024-1)//(1024*1024)
    result=r.run_research(replace(spec,memory_budget_mb=budget),ds,registry(NoReplay))
    assert result.status=='partial' and result.jobs[0].records==()
    issue=next(q for q in result.quality.issues if q.code=='memory_budget_exceeded')
    assert issue.evidence['stage']=='after_load' and issue.evidence['bars_truncated']==0


def test_parallel_rejects_nonimportable_factory_without_fallback(tmp_path,monkeypatch):
    spec,ds,_=frozen_case(tmp_path)
    def local_factory():
        return FixtureAdapter()
    def forbidden(*args):
        pytest.fail('nonimportable factory reached data loading')
    monkeypatch.setattr(r,'load_series',forbidden)
    with pytest.raises(ResearchError,match='nonimportable_adapter_factory'):
        r.run_research(replace(spec,workers=2),ds,registry(local_factory))


@pytest.mark.parametrize('workers,budget',[(0,100),(-1,100),(True,100),(1,0),(1,-1),(1,True)])
def test_invalid_scheduler_limits_are_rejected(tmp_path,workers,budget):
    spec,ds,reg=frozen_case(tmp_path)
    with pytest.raises(ResearchError,match='invalid_workers|invalid_memory_budget'):
        r.run_research(replace(spec,workers=workers,memory_budget_mb=budget),ds,reg)


@pytest.mark.parametrize('symbols',[('A',),('A','B')])
def test_post_load_growth_is_readmitted_with_global_headroom(tmp_path,symbols):
    # Real metadata omitted by the row-count estimate; no patched sizing or I/O.
    spec,ds,reg=frozen_case(tmp_path,symbols=symbols,variants=2,
        metadata_note='historical evidence '*120000)
    spec=replace(spec,memory_budget_mb=40)
    one=r.run_research(spec,ds,reg)
    cp=Checkpoints()
    two=r.run_research(replace(spec,workers=2),ds,reg,checkpoint=cp)
    assert one.status==two.status=='complete', 'initial reservation is not the global ceiling'
    assert semantic(one)==semantic(two)
    assert len(cp.saved)==len(symbols), 'do not publish/checkpoint refused admission attempts'
    assert any(j.diagnostics['memory']['estimated_loaded_job_bytes']>
        r.estimate_job_bytes(ds,FixtureAdapter().requirements({})) for j in two.jobs)
    assert two.diagnostics['memory']['peak_estimated_reserved_bytes']<=40*1024*1024


@pytest.mark.parametrize('workers',[1,2])
def test_registry_resource_declaration_reaches_inline_and_spawn(tmp_path,workers):
    from services.research.registry import AdapterRegistry
    from .resource_fixture import ResourceAdapter
    spec,ds,_=frozen_case(tmp_path,parameters={'resource':'tests/research/strategy_weights.txt'})
    reg=AdapterRegistry()
    try:
        reg.register('fixture',ResourceAdapter,resources=('tests/research/strategy_weights.txt',))
    except TypeError:
        pytest.fail('registry cannot declare strategy resources for the runner')
    result=r.run_research(replace(spec,workers=workers),ds,reg)
    assert result.status=='complete'
    assert result.jobs[0].diagnostics['variants']['v0']['diagnostics']['resource_value']=='synthetic strategy resource\n'


@pytest.mark.parametrize('workers',[1,2])
def test_undeclared_dynamic_resource_refuses_job_without_checkpoint(tmp_path,workers):
    from services.research.registry import AdapterRegistry
    from .resource_fixture import ResourceAdapter
    spec,ds,_=frozen_case(tmp_path,parameters={'resource':'tests/research/strategy_weights.txt'})
    reg=AdapterRegistry()
    reg.register('fixture',ResourceAdapter)
    cp=Checkpoints()
    result=r.run_research(replace(spec,workers=workers),ds,reg,checkpoint=cp)
    assert result.status=='partial'
    assert result.jobs[0].status=='error' and not result.jobs[0].records
    assert 'unfingerprinted_dependency' in {q.code for q in result.quality.issues}
    assert not cp.saved
