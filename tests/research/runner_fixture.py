"""Real archive/dataset fixtures and a research-only checkpoint implementation."""
from dataclasses import replace
import hashlib
import json
from pathlib import Path

from services.research.archive import HistoryArchive
from services.research.contracts import (
    Bar, CodeBaseline, CostProfile, DatasetSpec, EvaluationProtocol, RunSpec,
    TimeRange, VariantSpec, from_dict,
)
from services.research.datasets import freeze_dataset
from services.research.registry import AdapterRegistry
from .cost_fixture import MON,WED,rule
from .helpers import descriptor,request,coverage
from .test_extension_contract import FixtureAdapter

ROOT = Path(__file__).resolve().parents[2]


def baseline():
    original = json.loads((ROOT/'docs/research/baselines/2026-12-01.json').read_text(encoding='utf-8'))
    names = set(original['source_manifest'])
    for d in ('services/research','tests/research'):
        names.update(p.relative_to(ROOT).as_posix() for p in (ROOT/d).rglob('*.py'))
    names.update(('services/ict/replay.py','scripts/benchmark_research.py',
                  'api/research.py','services/research_dashboard.py',
                  'scripts/research_dashboard.py','tests/test_research_dashboard.py',
                  'tests/test_research_api.py'))
    return CodeBaseline(original['commit'],{n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in sorted(names)},(), 'synthetic-test-scope-only')


def registry(factory=FixtureAdapter):
    reg = AdapterRegistry()
    reg.register('fixture',factory)
    return reg


def frozen_case(tmp_path,*,symbols=('GOLD',),sources=('A',),parameters=None,variants=1,partial=False,
                metadata_note=None,context_bars=0):
    keys = []
    start = MON-context_bars*900
    end = MON+1800
    archive=HistoryArchive(tmp_path/'archive.sqlite',root=tmp_path,forbidden=[])
    try:
        for source in sources:
            desc = descriptor(server=source)
            if metadata_note is not None:
                desc = replace(desc,instrument=replace(desc.instrument,historical_assumption=metadata_note))
            for symbol in symbols:
                req = request(desc,start=start,end=end,symbol=symbol,timeframe='M15',chunk_id=source+symbol)
                bars = tuple(Bar(t,100,101,99,100,1,None,0,t) for t in range(start,end,900))
                if partial:
                    bars=bars[:1]
                archive.commit_chunk(req,bars,coverage(req,bars=len(bars)),descriptor=desc,attempts=())
                keys.append(req.series)
        ds = DatasetSpec(tuple(keys),TimeRange(MON,end),end,
                         context=TimeRange(start,MON) if context_bars else None)
        dataset=freeze_dataset(archive,ds,tmp_path/'snapshot',allow_partial=partial)
    finally:
        archive.close()
    costs = CostProfile('synthetic',tuple(rule(rule_id=str(i)+scenario,series=k,scenario=scenario,
        effective_range=TimeRange(MON-86400,WED+86400)) for i,k in enumerate(keys) for scenario in ('baseline','stress')))
    spec = RunSpec(campaign_id='synthetic-only',dataset_id=dataset.manifest.dataset_id,strategy_id='fixture',
        variants=tuple(VariantSpec('v'+str(i),parameters or {}) for i in range(variants)),
        evaluation=ds.evaluation,cost_mode='net_scenarios',cost_profile=costs,cohorts=(),
        protocol=EvaluationProtocol(TimeRange(MON,MON+900),TimeRange(MON+900,end),0,tuple(keys)),
        memory_budget_mb=1024,code_baseline=baseline())
    return spec,dataset,registry()


class Checkpoints:
    def __init__(self):
        self.values={}
        self.saved=[]

    def load(self,key):
        return self.values.get(key)

    def save(self,key,result):
        self.values[key]=result
        self.saved.append(key)
