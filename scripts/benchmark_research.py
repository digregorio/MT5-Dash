"""Fixture-only, continuous-history benchmark of the real research APIs.

No broker, SDK, cache or operational registry is used. The clean launcher
installs the same source attestation as the public offline CLI.
"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
SEED = 20261201
START = 1772409600  # Monday 2026-03-02 00:00 UTC, aligned on all fixture TFs.


def _baseline():
    import hashlib
    import json
    from services.research.contracts import CodeBaseline
    original = json.loads((ROOT/'docs/research/baselines/2026-12-01.json').read_text(encoding='utf-8'))
    names = set(original['source_manifest'])
    for folder in ('services/research','tests/research'):
        names.update(p.relative_to(ROOT).as_posix() for p in (ROOT/folder).rglob('*.py'))
    names.update(('services/ict/replay.py','scripts/benchmark_research.py',
                  'api/research.py','services/research_dashboard.py',
                  'scripts/research_dashboard.py','tests/test_research_dashboard.py',
                  'tests/test_research_api.py'))
    return CodeBaseline(original['commit'],
        {n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in sorted(names)},(),
        'synthetic-test-scope-only; NOT approval for a real campaign')


def _prices():
    # Two existing nonempty shapes: DST reversal trends, followed by an ICT
    # liquidity sweep/displacement motif. Repeating PRICE inputs is synthetic;
    # timestamps never repeat and the actual native replay is never restarted.
    trend = [100.]*420+[100-3*i for i in range(1,9)]+[76+5*i for i in range(1,30)]
    trend += [221-7*i for i in range(1,25)]+[53+9*i for i in range(1,15)]
    rows = [(p,p+.4,p-.4,p) for p in trend]
    wave = (0,.6,1,.6,0,-.6,-1,-.6)
    for i in range(64):
        o,c = 100+wave[i%8],100+wave[(i+1)%8]
        rows.append((o,max(o,c)+.15,min(o,c)-.15,c))
    rows += [(99.4,99.5,98.2,99.3),(99.3,99.9,99.2,99.8),
             (99.8,99.85,99.5,99.55),(99.55,102.4,99.5,102.3),(102.3,103,101.2,102.8)]
    for k in range(12):
        o = 102.8-k*.24
        rows.append((o,o+.1,o-.34,o-.24))
    return tuple(rows)


def build_fixture(root,*,bars,symbols=('GOLD',),timeframes=('M15',),missing_context=False):
    """Acquire a fake source through the production archive, then freeze it."""
    from dataclasses import replace
    from services.research.acquisition import acquire
    from services.research.archive import HistoryArchive
    from services.research.artifacts import research_path
    from services.research.contracts import (
        AcquisitionSpec,AssetClassEntry,AssetClassMap,Bar,CalendarProfile,ClockProfile,DatasetSpec,
        FetchResult,InstrumentKey,InstrumentSpec,OffsetPeriod,SeriesKey,
        SourceDescriptor,SourceIdentity,TimeRange,WeeklyOpenInterval,
    )
    from services.research.datasets import freeze_dataset
    from services.research.identity import source_uid
    if type(bars) is not int or bars < 576:
        from services.research.contracts import ResearchError
        raise ResearchError('fixture_requires_at_least_576_bars')
    root = research_path(root)
    source = SourceIdentity(source_uid('fixture-benchmark','synthetic'), 'fixture-benchmark','synthetic')
    end = START+bars*900
    domain = TimeRange(START-86400,end+86400)
    clock = ClockProfile('synthetic-utc-zero','UTC',(OffsetPeriod(domain,0),),
                         'fixture-only-zone-resource',('synthetic UTC epochs and zero offset, not broker evidence',))
    calendar = CalendarProfile('synthetic-247',tuple(WeeklyOpenInterval(d,0,86400) for d in range(7)),
                               'UTC',(),('synthetic 24x7, not a broker calendar',))
    instrument = InstrumentSpec(.01,.01,2,'bid',START,'synthetic metadata only',domain)
    keys = tuple(SeriesKey(source.source_uid,symbol,tf) for symbol in symbols for tf in timeframes)
    descriptors = tuple(SourceDescriptor(source,instrument,clock,calendar,
        {symbol:'XAUUSD' if symbol=='GOLD' else 'GBPUSD'},
        AssetClassMap('synthetic-v1',(AssetClassEntry(source.source_uid,symbol,
                                     'metals' if symbol=='GOLD' else 'forex'),)),
        ('fixture-only',),InstrumentKey(source.source_uid,symbol)) for symbol in symbols)
    prices = _prices()
    class Provider:
        real_provider_calls = 0
        fetch_calls = 0
        def fetch(self,request):
            from services.research.contracts import TIMEFRAME_SECONDS
            self.fetch_calls += 1
            step = TIMEFRAME_SECONDS[request.series.timeframe]
            rows = tuple(Bar(t,*prices[((t-START)//900)%len(prices)],100,None,0,t)
                for t in range(request.requested.start,request.requested.end,step)
                if not missing_context or t >= START+420*900)
            # One genuine revised row in the response; acquisition keeps last
            # authority and its revision audit. No fake trades or counters.
            return FetchResult((replace(rows[0],tick_volume=1),*rows) if rows else ())
    provider = Provider()
    spec = AcquisitionSpec(source,keys,TimeRange(START,end),end,descriptors,
                           other_chunk_days=30,m5_chunk_days=7)
    archive = HistoryArchive(root/'archive.sqlite',root=root,forbidden=())
    try:
        acquired = acquire(spec,provider,archive,sleep=lambda _:None)
        selection = DatasetSpec(keys,TimeRange(START+420*900,end-12*900),end,
            context=TimeRange(START,START+420*900),tail=TimeRange(end-12*900,end),
            coverage_policy='allow_partial' if missing_context else 'require_complete')
        dataset = freeze_dataset(archive,selection,root/'dataset',allow_partial=missing_context)
    finally:
        archive.close()
    return dataset,acquired,provider


def fixture_spec(dataset,*,strategy,clock_mode=None,workers=1,memory_budget_mb=512):
    from services.research.contracts import (
        CohortSpec,CostProfile,CostRule,DatasetSpec,EvaluationProtocol,RunSpec,TimeRange,VariantSpec,from_dict,
    )
    selection = from_dict(DatasetSpec,dataset.manifest.semantic['spec'])
    if strategy=='ict':
        parameters = dict(timeframes=['M15'],htf='M15',window=40,min_score=0,
                          include_context=False,clock_mode=clock_mode or 'historical_verified')
        paths = ('limit','m5')
    elif strategy=='dst':
        parameters,paths = {'timeframe':'M15','dema_length':4},('native',)
    else:
        parameters,paths = {},('main',)
    rules = tuple(CostRule(f'{i}-{scenario}',key,selection.interval,scenario,'bid',.01,
                  2 if scenario=='baseline' else 4,1,1,0,'explicit synthetic scenario, not broker costs')
                  for i,key in enumerate(selection.series) for scenario in ('baseline','stress'))
    primary = tuple(k for k in selection.series if k.timeframe=='M15')
    cohorts = tuple(CohortSpec(f'{key.broker_symbol}-{path}',strategy,'v0',path,(key,),{})
                    for key in primary for path in paths)
    middle = (selection.evaluation.start+selection.evaluation.end)//2
    protocol = EvaluationProtocol(TimeRange(selection.evaluation.start,middle),
        TimeRange(middle,selection.evaluation.end),0,primary)
    return RunSpec(campaign_id=f'fixture-{strategy}-{clock_mode or "default"}',
        dataset_id=dataset.manifest.dataset_id,strategy_id=strategy,variants=(VariantSpec('v0',parameters),),
        evaluation=selection.evaluation,cost_mode='net_scenarios',cost_profile=CostProfile('fixture-v1',rules),
        cohorts=cohorts,protocol=protocol,memory_budget_mb=memory_budget_mb,code_baseline=_baseline(),
        seed=SEED,workers=workers)


def run_benchmark(*,strategy,bars,workers,memory_budget_mb,output):
    import time
    from services.research.artifacts import execute_run,read_bundle,research_path
    from services.research.contracts import ResearchError,canonical_json,fingerprint
    from services.research.costs import apply_costs
    from services.research.registry import default_registry
    from services.research.reporting import render_report
    from services.research.runner import _process_peak_rss
    if strategy not in ('dst','ict') or workers!=1 or type(memory_budget_mb) is not int or memory_budget_mb<1:
        raise ResearchError('invalid_benchmark_policy')
    output = research_path(output)
    root = output.parent/(output.stem+'-fixture')
    if output.exists() or root.exists(): raise ResearchError('benchmark_destination_exists')
    started = time.perf_counter()
    dataset,acquisition,provider = build_fixture(root/'inputs',bars=bars)
    acquisition_seconds = time.perf_counter()-started
    spec = fixture_spec(dataset,strategy=strategy,workers=workers,memory_budget_mb=memory_budget_mb)
    # Observe only two actual production code objects, without replacing them
    # or changing their sources. Cost/report timings include profiler overhead;
    # read/replay timings are the existing runner's perf_counter telemetry.
    observed = {'costs':0.,'report':0.}
    codes = {apply_costs.__code__:'costs',render_report.__code__:'report'}
    active = {}
    def profile(frame,event,arg):
        name = codes.get(frame.f_code)
        if name is None: return
        if event=='call': active[id(frame)] = time.perf_counter()
        elif event=='return':
            tick = active.pop(id(frame),None)
            if tick is not None: observed[name] += time.perf_counter()-tick
    previous = sys.getprofile()
    try:
        sys.setprofile(profile)
        tick = time.perf_counter()
        paths = execute_run(spec,dataset,default_registry(),root/'results')
        execution_seconds = time.perf_counter()-tick
    finally:
        sys.setprofile(previous)
    bundle = read_bundle(paths.root)
    run = bundle['run']
    records = tuple(r for j in run.jobs for r in j.records)
    unique = {r.trade.record_id:r.trade for r in records}
    replay_count = sum(j.diagnostics.get('counters',{}).get('replays',0) for j in run.jobs)
    if run.status!='complete' or not records or not unique or replay_count!=1:
        raise ResearchError('benchmark_requires_complete_nonempty_replay',details={'status':run.status})
    seconds = {'acquisition':acquisition_seconds,'execution':execution_seconds,
        'read':sum(j.diagnostics['telemetry']['read_seconds'] for j in run.jobs),
        'replay':sum(j.diagnostics['telemetry']['replay_seconds'] for j in run.jobs),**observed}
    result = {'schema_version':1,'source':'fixture','strategy':strategy,'status':run.status,'seed':SEED,
        'bars_requested':bars,'workers':workers,'memory_budget_mb':memory_budget_mb,
        'real_provider_calls':provider.real_provider_calls,'seconds':seconds,
        'timing_scope':'acquisition includes synthetic construction/archive/freeze; cost/report observed with sys.setprofile; read/replay runner telemetry; phases overlap execution',
        'counts':{'bars_read':sum(j.diagnostics['counters']['bars'] for j in run.jobs),
                  'records':len(records),'unique_records':len(unique),'opportunities':len({t.opportunity_id for t in unique.values()}),
                  'closed':sum(t.status=='closed' for t in unique.values()),'replays':replay_count,
                  'provider_fetches':provider.fetch_calls},
        'hashes':{'dataset':dataset.manifest.dataset_id,'records':fingerprint(records),
                  'metrics':fingerprint(bundle['metrics']),'evaluation':fingerprint(bundle['evaluation'])},
        'memory':{'estimated_reserved_bytes':run.diagnostics['memory']['peak_estimated_reserved_bytes'],
                  'measured_process_peak_rss_bytes':_process_peak_rss(),
                  'measurement_scope':'whole-process high-water mark, not job delta; includes fixture construction',
                  'hard_rss_limit':False},
        'artifact_bytes':sum(p.stat().st_size for p in paths.root.iterdir() if p.is_file()),
        'fixture_tree_bytes':sum(p.stat().st_size for p in root.rglob('*') if p.is_file()),
        'bundle_path':str(paths.root),
        'limitations':['synthetic repeated price motif, not independent market observations',
                        'workers=1 required for in-process phase attribution','no funded-equity or real-feed validation']}
    output.write_text(canonical_json(result)+'\n',encoding='utf-8')
    return result


def main(argv=None):
    import argparse
    from services.research.contracts import ResearchError,canonical_json
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--strategy',choices=('dst','ict'),required=True)
    parser.add_argument('--bars',type=int,required=True)
    parser.add_argument('--workers',type=int,default=1)
    parser.add_argument('--memory-budget-mb',type=int,default=512)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args(argv)
    try:
        result = run_benchmark(strategy=args.strategy,bars=args.bars,workers=args.workers,
                               memory_budget_mb=args.memory_budget_mb,output=args.output)
        print(canonical_json(result))
        return 0
    except ResearchError as exc:
        print('benchmark: '+exc.code,file=sys.stderr)
        return 2


def _launch():
    import subprocess
    bootstrap = '''
import importlib.util
from pathlib import Path
import sys
root=Path(ROOT_VALUE)
sys.path.insert(0,str(root))
name='services.research.provenance'
module=sys.modules.get(name)
if module is None:
    spec=importlib.util.spec_from_file_location(name,root/'services/research/provenance.py')
    module=importlib.util.module_from_spec(spec)
    sys.modules[name]=module
    spec.loader.exec_module(module)
module.install()
from scripts.benchmark_research import main
raise SystemExit(main(sys.argv[1:]))
'''.replace('ROOT_VALUE',repr(str(ROOT)))
    return subprocess.call([sys.executable,'-B','-c',bootstrap,*sys.argv[1:]])


if __name__=='__main__':
    raise SystemExit(_launch())
