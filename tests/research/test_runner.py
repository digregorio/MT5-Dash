"""Catch repeated replay per cost, lost zero-trade jobs and unsafe reuse."""
from dataclasses import replace
import importlib
import importlib.util

import pytest

from services.research.contracts import ResearchError, QualityIssue, QualityScope, canonical_json
from .runner_fixture import frozen_case, Checkpoints, registry
from .test_extension_contract import FixtureAdapter


def api():
    assert importlib.util.find_spec('services.research.runner'), 'runner absent'
    return importlib.import_module('services.research.runner')


class CountingAdapter(FixtureAdapter):
    calls=0

    def run(self,data,config):
        type(self).calls+=1
        return super().run(data,config)


class PathIssueAdapter(FixtureAdapter):
    def requirements(self,config):
        return replace(super().requirements(config),paths=('main','other'))

    def run(self,data,config):
        return replace(super().run(data,config),quality=(QualityIssue('only_other','blocking',{},
            QualityScope(series=data.series['M15'].key,path='other')),))


def test_cost_scenarios_do_not_repeat_simulation(tmp_path,monkeypatch):
    r=api()
    spec,ds,_=frozen_case(tmp_path,variants=2)
    calls=[]
    real=r.load_series
    def counted(*args):
        calls.append(args[1])
        return real(*args)
    monkeypatch.setattr(r,'load_series',counted)
    CountingAdapter.calls=0
    result=r.run_research(spec,ds,registry(CountingAdapter))
    assert result.status=='complete'
    assert len(calls)==1 and CountingAdapter.calls==2
    assert len(result.jobs[0].records)==4
    assert {t.trade.gross_r for t in result.jobs[0].records}=={1}
    assert {t.net_r for t in result.jobs[0].records}=={.95}


def test_gross_only_reaches_cost_api_and_quality(tmp_path,monkeypatch):
    r=api()
    spec,ds,reg=frozen_case(tmp_path)
    spec=replace(spec,cost_mode='gross_only',cost_profile=None)
    seen=[]
    real=r.apply_costs
    def counted(*args,**kwargs):
        seen.append(kwargs['mode'])
        return real(*args,**kwargs)
    monkeypatch.setattr(r,'apply_costs',counted)
    result=r.run_research(spec,ds,reg)
    assert seen==['gross_only']
    assert result.jobs[0].records[0].net_r is None
    assert any(q.code=='gross_only' and q.severity=='blocking' for q in result.quality.issues)


def test_same_symbol_in_two_sources_has_distinct_jobs(tmp_path):
    r=api()
    spec,ds,reg=frozen_case(tmp_path,sources=('A','B'))
    checkpoint=Checkpoints()
    result=r.run_research(spec,ds,reg,checkpoint=checkpoint)
    assert len(result.jobs)==len(result.quality.jobs)==2
    assert len(set(checkpoint.saved))==2
    assert len({j.records[0].trade.record_id for j in result.jobs})==2
    assert len({j.instrument.source_uid for j in result.quality.jobs})==2


def test_failed_zero_trade_job_is_not_lost_from_quality(tmp_path):
    r=api()
    spec,ds,reg=frozen_case(tmp_path,symbols=('A','B'),parameters={'fail_symbol':'B'})
    result=r.run_research(spec,ds,reg)
    assert result.status=='partial'
    assert len(result.jobs)==len(result.quality.jobs)==2
    assert sorted(len(j.records) for j in result.jobs)==[0,2]
    failed=next(j for j in result.quality.jobs if j.instrument.broker_symbol=='B')
    assert failed.status=='error'
    assert any(q.code=='fixture_job_failure' and q.scope.job_id==failed.job_id for q in result.quality.issues)


def test_checkpoint_reuse_does_not_replay_and_checks_identity(tmp_path):
    r=api()
    spec,ds,_=frozen_case(tmp_path)
    reg=registry(CountingAdapter)
    cp=Checkpoints()
    CountingAdapter.calls=0
    first=r.run_research(spec,ds,reg,checkpoint=cp)
    again=r.run_research(spec,ds,reg,checkpoint=cp)
    assert first.fingerprint==again.fingerprint
    assert first.jobs==again.jobs and CountingAdapter.calls==1
    key=next(iter(cp.values))
    cp.values[key]=replace(cp.values[key],fingerprint='wrong')
    with pytest.raises(ResearchError,match='checkpoint_fingerprint_mismatch'):
        r.run_research(spec,ds,reg,checkpoint=cp)


def test_quality_scope_is_preserved_for_paths(tmp_path):
    r=api()
    spec,ds,_=frozen_case(tmp_path)
    result=r.run_research(spec,ds,registry(PathIssueAdapter))
    issue=next(q for q in result.quality.issues if q.code=='only_other')
    assert issue.scope.path=='other' and issue.scope.job_id
    assert not any(q.code=='only_other' and q.scope.path=='main' for q in result.quality.issues)


def test_partial_dataset_quality_survives_no_signals(tmp_path):
    r=api()
    spec,ds,reg=frozen_case(tmp_path,partial=True,parameters={'no_trades':True})
    result=r.run_research(spec,ds,reg)
    assert len(result.quality.jobs)==1 and not result.jobs[0].records
    assert any(q.code=='dataset_coverage' and q.severity=='blocking' for q in result.quality.issues)


def test_runner_rejects_mismatched_dataset_and_duplicate_variants(tmp_path):
    r=api()
    spec,ds,reg=frozen_case(tmp_path)
    with pytest.raises(ResearchError,match='dataset_id_mismatch'):
        r.run_research(replace(spec,dataset_id='other'),ds,reg)
    with pytest.raises(ResearchError,match='invalid_variants'):
        r.run_research(replace(spec,variants=spec.variants*2),ds,reg)
