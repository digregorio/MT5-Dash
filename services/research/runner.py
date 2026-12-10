"""Continuous offline replay by physical instrument, never by year or cost.

This runner consumes an already frozen dataset. It never acquires history,
constructs operational stores, classifies performance or starts a campaign.
"""
from collections.abc import Mapping
from concurrent.futures import ProcessPoolExecutor, wait, FIRST_COMPLETED
from dataclasses import fields, is_dataclass, replace
from importlib import import_module
import json
import multiprocessing
from pathlib import Path
import sys
import time

from .contracts import (
    AdapterInput, CodeFingerprint, DatasetSpec, InstrumentKey, JobCoverage, JobResult, QualityIndex,
    QualityIssue, QualityScope, ResearchError, RunResult, RunSpec, SeriesKey,
    SourceDescriptor, canonical_json, fingerprint, from_dict,
)
from .costs import apply_costs, _validate_profile
from .datasets import load_series, open_dataset
from .fingerprints import (
    capture_code, job_fingerprint, resource_guard, run_fingerprint, verify_code, verify_implementation,
)

_REPOSITORY = Path(__file__).resolve().parents[2]
# Public repository resources observed by the conservative approved superset.
# No environment, credentials, recent-bar cache or operational database is read.
_RESOURCES = tuple(_REPOSITORY/n for n in ('README.md','.env.example','shared-contracts/instrument_aliases.v1.json',
                   '.opencode/skills/ui-ux-pro-max/scripts/tests/fixtures/catalogs/google-existing.csv',
                   '.opencode/skills/ui-ux-pro-max/scripts/tests/fixtures/catalogs/icons-curated.csv')
                   if (_REPOSITORY/n).is_file())


def _footprint(rows,variants):
    # Conservative policy, not a fitted RSS prediction: interpreter/adapter room,
    # Python bars/native inputs and retained variant outputs. Never tail bars.
    return 16*1024*1024 + variants*1024*1024 + rows*(1024+256*variants)


def _estimated_rows(dataset,dependencies):
    counts={from_dict(SeriesKey,e['key']):e['coverage']['bars']
            for e in dataset.manifest.semantic['series']}
    values=[counts.get(key,0) for key in dependencies]
    if any(type(n) is not int or n<0 for n in values):
        raise ResearchError('invalid_dataset_bar_count')
    return sum(values)


def estimate_job_bytes(dataset,requirements):
    """Estimate the largest whole instrument using metadata only (one variant).

    run_research refines this by physical dependencies and number of variants.
    Counts cover the entire dataset interval, including context and exit tail.
    """
    tfs=set((*requirements.required,*requirements.optional))
    groups={}
    for entry in dataset.manifest.semantic['series']:
        key=from_dict(SeriesKey,entry['key'])
        if key.timeframe in tfs:
            groups.setdefault((key.source_uid,key.broker_symbol),[]).append(key)
    return max((_footprint(_estimated_rows(dataset,keys),1) for keys in groups.values()),
               default=_footprint(0,1))


def _python_bytes(value,seen=None):
    seen=set() if seen is None else seen
    if id(value) in seen:
        return 0
    seen.add(id(value))
    total=sys.getsizeof(value)
    if is_dataclass(value):
        total+=sum(_python_bytes(getattr(value,f.name),seen) for f in fields(value))
    elif isinstance(value,Mapping):
        total+=sum(_python_bytes(k,seen)+_python_bytes(v,seen) for k,v in value.items())
    elif isinstance(value,(tuple,list)):
        total+=sum(_python_bytes(v,seen) for v in value)
    return total


def _process_peak_rss():
    # Optional process high-water mark, NOT per-job allocation or an OS limit.
    try:
        if sys.platform=='win32':
            import ctypes
            from ctypes import wintypes
            class Counters(ctypes.Structure):
                _fields_=[('cb',wintypes.DWORD),('faults',wintypes.DWORD),
                    ('peak',ctypes.c_size_t),('working',ctypes.c_size_t),
                    ('peak_paged',ctypes.c_size_t),('paged',ctypes.c_size_t),
                    ('peak_nonpaged',ctypes.c_size_t),('nonpaged',ctypes.c_size_t),
                    ('pagefile',ctypes.c_size_t),('peak_pagefile',ctypes.c_size_t)]
            kernel=ctypes.WinDLL('kernel32',use_last_error=True)
            psapi=ctypes.WinDLL('psapi',use_last_error=True)
            kernel.GetCurrentProcess.restype=wintypes.HANDLE
            psapi.GetProcessMemoryInfo.argtypes=[wintypes.HANDLE,ctypes.POINTER(Counters),wintypes.DWORD]
            counter=Counters()
            counter.cb=ctypes.sizeof(counter)
            if not psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(),ctypes.byref(counter),counter.cb):
                return None
            return int(counter.peak)
        import resource
        peak=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(peak if sys.platform=='darwin' else peak*1024)
    except (ImportError,OSError,AttributeError):
        return None


def _issue(code,job,*,variant=None,series=None,path=None,evidence=None,severity='blocking'):
    return QualityIssue(code,severity,evidence or {},QualityScope(
        job_id=job.job_id,series=series,strategy_id=None,variant_id=variant,path=path))


def _requirements(adapter,spec):
    requirements={v.variant_id:adapter.requirements(v.parameters) for v in spec.variants}
    for req in requirements.values():
        if not req.required or not req.paths or len(set(req.paths)) != len(req.paths):
            raise ResearchError('invalid_data_requirements')
    return requirements


def _inventory(spec,selection,requirements,code):
    instruments={InstrumentKey(k.source_uid,k.broker_symbol) for k in selection.series}
    # An explicitly expected but missing physical instrument cannot disappear.
    instruments.update(InstrumentKey(k.source_uid,k.broker_symbol) for c in spec.cohorts for k in c.series)
    tfs=sorted({tf for r in requirements.values() for tf in (*r.required,*r.optional)})
    paths=tuple(sorted({p for r in requirements.values() for p in r.paths}))
    return tuple(JobCoverage(job_fingerprint(spec,code,instrument=k),k,
        tuple(SeriesKey(k.source_uid,k.broker_symbol,tf) for tf in tfs),paths,'pending',
        (selection.interval,)) for k in sorted(instruments,key=lambda k:(k.source_uid,k.broker_symbol)))


def _job(spec,dataset,adapter,requirements,code,job,*,budget,estimate):
    records,issues=[],[]
    counters={'series_loads':0,'replays':0,'bars':0}
    variant_diagnostics={}
    started=time.perf_counter()
    selection=from_dict(DatasetSpec,dataset.manifest.semantic['spec'])
    series={}
    failures={}
    verify_code(code)
    for key in job.dependencies:
        if key not in selection.series:
            continue
        try:
            series[key.timeframe]=load_series(dataset,key,selection.interval)
            counters['series_loads']+=1
            counters['bars']+=len(series[key.timeframe].bars)
        except ResearchError as exc:
            failures[key.timeframe]=exc.code
    loaded_bytes=_python_bytes(series)
    loaded_estimate=max(_footprint(counters['bars'],len(spec.variants)),
                        16*1024*1024+loaded_bytes*(2+len(spec.variants)))
    if loaded_estimate>budget:
        raise ResearchError('memory_budget_exceeded',details={
            'stage':'after_load','estimated_job_bytes':loaded_estimate,
            'budget_bytes':budget,'bars_truncated':0})
    read_seconds=time.perf_counter()-started
    had_error=False
    replay_seconds=0.0
    for variant in spec.variants:
        req=requirements[variant.variant_id]
        try:
            available={tf:series[tf] for tf in (*req.required,*req.optional) if tf in series}
            for tf in req.required:
                key=SeriesKey(job.instrument.source_uid,job.instrument.broker_symbol,tf)
                if tf not in available:
                    raise ResearchError(failures.get(tf,'missing_series'),details={'series':key})
                value=available[tf]
                if value.coverage.status != 'complete' or value.coverage.errors or value.coverage.reasons:
                    issues.append(_issue('dataset_coverage',job,variant=variant.variant_id,series=key,
                        evidence={'status':value.coverage.status,'errors':value.coverage.errors,'reasons':value.coverage.reasons}))
                if value.clock.source_epoch_basis != 'UTC' or not value.clock.evidence:
                    issues.append(_issue('dataset_clock_unverified',job,variant=variant.variant_id,series=key))
            for tf,reason in failures.items():
                if tf in req.optional:
                    # Failed optional input is not silently converted to missing.
                    issues.append(_issue(reason,job,variant=variant.variant_id,
                        series=SeriesKey(job.instrument.source_uid,job.instrument.broker_symbol,tf)))
            aliases={}
            for entry in dataset.manifest.semantic['series']:
                key=from_dict(SeriesKey,entry['key'])
                if key.source_uid==job.instrument.source_uid and key.broker_symbol==job.instrument.broker_symbol:
                    for desc in entry['descriptors'].values():
                        aliases.update(from_dict(SourceDescriptor,desc).aliases)
            data=AdapterInput(job.instrument,job.instrument.broker_symbol,variant.variant_id,available,
                spec.evaluation,selection.closed_at_utc,configurations=variant.parameters,aliases=aliases)
            verify_code(code)
            tick=time.perf_counter()
            with resource_guard(code):
                native=adapter.run(data,variant.parameters)
            replay_seconds+=time.perf_counter()-tick
            counters['replays']+=1
            verify_code(code)
            for issue in native.quality:
                if issue.scope.job_id not in (None,job.job_id):
                    raise ResearchError('adapter_quality_identity_mismatch')
                issues.append(replace(issue,scope=replace(issue.scope,job_id=job.job_id,
                    strategy_id=issue.scope.strategy_id or spec.strategy_id,
                    variant_id=issue.scope.variant_id or variant.variant_id)))
            variant_diagnostics[variant.variant_id]={'diagnostics':native.diagnostics,'counters':native.counters,
                'clock_assessment':native.clock_assessment}
            if spec.cost_mode=='gross_only':
                scenarios=('gross_only',)
                issues.append(_issue('gross_only',job,variant=variant.variant_id))
            else:
                if spec.cost_profile is not None:
                    _validate_profile(spec.cost_profile)
                scenarios=('baseline','stress')
                for scenario in scenarios:
                    for tf in req.required:
                        key=available[tf].key
                        if spec.cost_profile is None or not any(r.series==key and r.scenario==scenario for r in spec.cost_profile.rules):
                            issues.append(_issue('missing_cost_rule',job,variant=variant.variant_id,series=key,
                                evidence={'scenario':scenario}))
            seen=set()
            for record in native.records:
                if (record.strategy_id!=spec.strategy_id or record.variant_id!=variant.variant_id
                        or record.path not in req.paths or record.series.timeframe not in available
                        or record.series != available[record.series.timeframe].key or record.record_id in seen):
                    raise ResearchError('adapter_record_identity_mismatch')
                seen.add(record.record_id)
                for scenario in scenarios:
                    costed=apply_costs(record,spec.cost_profile,available[record.series.timeframe].instrument,
                        mode=spec.cost_mode,scenario=scenario)
                    records.append(costed)
                    if costed.cost_reason and costed.cost_reason!='gross_only':
                        issues.append(_issue(costed.cost_reason,job,variant=variant.variant_id,
                            series=record.series,path=record.path,evidence={'scenario':scenario,'record_id':record.record_id}))
        except (ResearchError,MemoryError) as exc:
            if isinstance(exc,ResearchError) and exc.code=='code_changed_during_run':
                raise
            had_error=True
            issues.append(_issue(exc.code if isinstance(exc,ResearchError) else 'memory_error',job,
                variant=variant.variant_id,evidence={'details':exc.details if isinstance(exc,ResearchError) else {}}))
        except Exception as exc:
            had_error=True
            # Class only: exception messages can contain secrets or host paths.
            issues.append(_issue('adapter_failure',job,variant=variant.variant_id,evidence={'exception_type':type(exc).__name__}))
    verify_code(code)
    status=('partial' if records else 'error') if had_error else 'complete'
    return JobResult(job.job_id,status,tuple(sorted(records,key=lambda r:(r.trade.record_id,r.scenario))),
        {'counters':counters,'variants':variant_diagnostics,
         'memory':{'estimated_job_bytes':estimate,'estimated_loaded_job_bytes':loaded_estimate,
                   'measured_loaded_python_bytes':loaded_bytes,'budget_bytes':budget,
                   'measured_process_peak_rss_bytes':_process_peak_rss(),
                   'measurement_scope':'process_high_water_not_job_delta'},
         'telemetry':{'read_seconds':read_seconds,'replay_seconds':replay_seconds}},
        QualityIndex((replace(job,status=status),),tuple(issues)))


def _failed_job(job,reason,*,evidence=None,estimate=None,budget=None):
    return JobResult(job.job_id,'error',(),
        {'memory':{'estimated_job_bytes':estimate,'budget_bytes':budget,
                   'measured_process_peak_rss_bytes':None}},
        QualityIndex((replace(job,status='error'),),(_issue(reason,job,evidence=evidence),)))


def _safe_job(spec,dataset,adapter,requirements,code,job,*,budget,estimate):
    try:
        result=_job(spec,dataset,adapter,requirements,code,job,budget=budget,estimate=estimate)
        # Config evidence can contain nested models; both execution paths expose
        # the same JSON contract, rather than a model only in the inline path.
        return from_dict(JobResult,json.loads(canonical_json(result)))
    except (ResearchError,MemoryError) as exc:
        if isinstance(exc,ResearchError) and exc.code=='code_changed_during_run':
            raise
        return _failed_job(job,exc.code if isinstance(exc,ResearchError) else 'memory_error',
            evidence=exc.details if isinstance(exc,ResearchError) else {},estimate=estimate,budget=budget)


def _resolve_factory(reference):
    factory=import_module(reference['module'])
    for part in reference['qualname'].split('.'):
        factory=getattr(factory,part)
    return factory


def _factory_reference(factory,code):
    module=getattr(factory,'__module__','')
    name=getattr(factory,'__qualname__','')
    reference={'module':module,'qualname':name}
    try:
        if not module or module in ('__main__','__mp_main__') or not name or '<' in name:
            raise ValueError('factory must be importable')
        if _resolve_factory(reference) is not factory:
            raise ValueError('factory identity differs')
        verify_implementation(code,(Path(import_module(module).__file__),))
    except (ImportError,AttributeError,TypeError,ValueError) as exc:
        raise ResearchError('nonimportable_adapter_factory') from exc
    return reference


def _worker(payload):
    """Importable spawn entry. Callers launching processes need a __main__ guard.

    Only JSON crosses the process boundary, including structured failures; no
    MappingProxyType contracts, registry objects or exceptions are pickled.
    """
    data=json.loads(payload)
    spec=from_dict(RunSpec,data['spec'])
    job=from_dict(JobCoverage,data['job'])
    expected=from_dict(CodeFingerprint,data['code'])
    try:
        code=capture_code(spec.code_baseline,repository=_REPOSITORY,resources=data['resources'])
        if code!=expected:
            raise ResearchError('code_changed_during_run')
        dataset=open_dataset(Path(data['dataset_path']),verify=False)
        if dataset.manifest.dataset_id!=spec.dataset_id:
            raise ResearchError('dataset_id_mismatch')
        from .registry import AdapterRegistry
        registry=AdapterRegistry()
        with resource_guard(code):
            registry.register(spec.strategy_id,_resolve_factory(data['factory']),resources=data['resources'])
            adapter=registry.create(spec.strategy_id)
            implementation=adapter.implementation_files()
            requirements=_requirements(adapter,spec)
        verify_implementation(code,implementation)
        selection=from_dict(DatasetSpec,dataset.manifest.semantic['spec'])
        if job not in _inventory(spec,selection,requirements,code):
            raise ResearchError('worker_job_identity_mismatch')
        result=_safe_job(spec,dataset,adapter,requirements,code,job,
            budget=data['budget'],estimate=data['estimate'])
        verify_code(code)
        return canonical_json({'result':result})
    except (ResearchError,MemoryError) as exc:
        if isinstance(exc,ResearchError) and exc.code=='code_changed_during_run':
            return canonical_json({'fatal_code':exc.code})
        return canonical_json({'result':_failed_job(job,
            exc.code if isinstance(exc,ResearchError) else 'memory_error',
            estimate=data['estimate'],budget=data['budget'])})


def _parallel(spec,dataset,requirements,code,pending,factory,budget,publish):
    queue=list(pending)
    active={}
    reserved=peak_reserved=peak_jobs=0
    broken=False
    # The initializer must be a builtin: unpickling a project initializer would
    # import services before it can install evidence. Tasks are unpickled only
    # after this stdlib-only bootstrap, so their package imports are observed.
    bootstrap='''
import importlib.util
import sys
name='services.research.provenance'
module=sys.modules.get(name)
if module is None:
    spec=importlib.util.spec_from_file_location(name,PROVENANCE_PATH)
    module=importlib.util.module_from_spec(spec)
    sys.modules[name]=module
    spec.loader.exec_module(module)
module.install()
'''.replace('PROVENANCE_PATH',repr(str(_REPOSITORY/'services/research/provenance.py')))
    with ProcessPoolExecutor(max_workers=spec.workers,mp_context=multiprocessing.get_context('spawn'),
                             initializer=exec,initargs=(bootstrap,)) as pool:
        while queue or active:
            while queue and not broken and len(active)<spec.workers:
                job,estimate=queue[0]
                if reserved+estimate>budget:
                    break
                queue.pop(0)
                payload=canonical_json({'spec':spec,'dataset_path':dataset.path,'code':code,
                    'job':job,'factory':factory,'budget':estimate,'estimate':estimate,
                    'resources':tuple(n for n in code.resources if not n.startswith('tzdata:'))})
                try:
                    future=pool.submit(_worker,payload)
                except Exception as exc:
                    publish(_failed_job(job,'worker_failure',evidence={'exception_type':type(exc).__name__}))
                    broken=True
                    break
                active[future]=(job,estimate)
                reserved+=estimate
                peak_reserved=max(peak_reserved,reserved)
                peak_jobs=max(peak_jobs,len(active))
            if broken and queue:
                for job,estimate in queue:
                    publish(_failed_job(job,'worker_failure',evidence={'stage':'pool_unavailable'},estimate=estimate,budget=budget))
                queue.clear()
            if not active:
                continue
            done,_=wait(tuple(active),return_when=FIRST_COMPLETED)
            for future in sorted(done,key=lambda f:active[f][0].job_id):
                job,estimate=active.pop(future)
                reserved-=estimate
                try:
                    response=json.loads(future.result())
                    if response.get('fatal_code'):
                        raise ResearchError(response['fatal_code'])
                    result=from_dict(JobResult,response['result'])
                    if result.fingerprint!=job.job_id or len(result.quality.jobs)!=1 or result.quality.jobs[0].instrument!=job.instrument:
                        raise ResearchError('worker_job_identity_mismatch')
                except ResearchError as exc:
                    if exc.code=='code_changed_during_run':
                        raise
                    result=_failed_job(job,exc.code)
                except Exception as exc:
                    result=_failed_job(job,'worker_failure',evidence={'exception_type':type(exc).__name__})
                    broken=True
                # A reservation is an estimate, not a stricter worker budget.
                # The worker has returned (and released its loaded data), so a
                # larger attempt can be admitted under aggregate accounting.
                growth=next((q.evidence.get('estimated_job_bytes')
                    for q in result.quality.issues if q.code=='memory_budget_exceeded'
                    and q.evidence.get('stage')=='after_load'),None)
                if type(growth) is int and estimate<growth<=budget:
                    queue.append((job,growth))
                    continue
                publish(result)
    return peak_reserved,peak_jobs


def run_research(spec,dataset,registry,*,checkpoint=None):
    """Run each physical instrument once; cost scenarios never trigger replay."""
    if type(spec.workers) is not int or spec.workers<1:
        raise ResearchError('invalid_workers')
    if type(spec.memory_budget_mb) is not int or spec.memory_budget_mb<1:
        raise ResearchError('invalid_memory_budget')
    if spec.dataset_id!=dataset.manifest.dataset_id:
        raise ResearchError('dataset_id_mismatch')
    if not spec.variants or len({v.variant_id for v in spec.variants})!=len(spec.variants):
        raise ResearchError('invalid_variants')
    if spec.cost_mode not in ('gross_only','net_scenarios'):
        raise ResearchError('invalid_cost_mode')
    # Manifest integrity is checked without loading bars; load_series revalidates
    # the frozen data before handing any series to an adapter.
    checked=open_dataset(dataset.path,verify=False)
    if checked.manifest!=dataset.manifest or checked.manifest.dataset_id!=fingerprint(checked.manifest.semantic):
        raise ResearchError('dataset_hash_mismatch')
    selection=from_dict(DatasetSpec,dataset.manifest.semantic['spec'])
    if spec.evaluation.start<selection.evaluation.start or spec.evaluation.end>selection.evaluation.end:
        raise ResearchError('evaluation_outside_dataset')
    resources=(*_RESOURCES,*registry.resources(spec.strategy_id))
    code=capture_code(spec.code_baseline,repository=_REPOSITORY,resources=resources)
    with resource_guard(code):
        adapter=registry.create(spec.strategy_id)
        implementation=adapter.implementation_files()
        requirements=_requirements(adapter,spec)
    verify_implementation(code,implementation)
    verify_code(code)
    inventory=_inventory(spec,selection,requirements,code)
    jobs={}
    pending=[]
    budget=spec.memory_budget_mb*1024*1024
    factory=_factory_reference(registry.factory(spec.strategy_id),code) if spec.workers>1 else None
    def publish(result):
        verify_code(code)
        jobs[result.fingerprint]=result
        if checkpoint is not None and result.status=='complete':
            checkpoint.save(result.fingerprint,result)
    for job in inventory:
        verify_code(code)
        cached=checkpoint.load(job.job_id) if checkpoint is not None else None
        if cached is not None:
            if (cached.fingerprint!=job.job_id or len(cached.quality.jobs)!=1
                    or cached.quality.jobs[0].instrument!=job.instrument):
                raise ResearchError('checkpoint_fingerprint_mismatch')
            jobs[job.job_id]=cached
            continue
        estimate=_footprint(_estimated_rows(dataset,job.dependencies),len(spec.variants))
        if estimate>budget:
            jobs[job.job_id]=_failed_job(job,'memory_budget_exceeded',evidence={
                'stage':'before_load','estimated_job_bytes':estimate,'budget_bytes':budget,
                'bars_truncated':0},estimate=estimate,budget=budget)
        else:
            pending.append((job,estimate))
    peak_reserved=peak_jobs=0
    if spec.workers==1:
        for job,estimate in pending:
            publish(_safe_job(spec,dataset,adapter,requirements,code,job,budget=budget,estimate=estimate))
            peak_reserved=max(peak_reserved,estimate)
            peak_jobs=1
    elif pending:
        peak_reserved,peak_jobs=_parallel(spec,dataset,requirements,code,pending,factory,budget,publish)
    verify_code(code)
    jobs=tuple(jobs[j.job_id] for j in inventory)
    quality=QualityIndex(tuple(j for result in jobs for j in result.quality.jobs),
        tuple(issue for result in jobs for issue in result.quality.issues))
    return RunResult(run_fingerprint(spec,code),
        'complete' if all(j.status=='complete' for j in jobs) else 'partial',tuple(jobs),quality,
        {'jobs_expected':len(inventory),'jobs_completed':sum(j.status=='complete' for j in jobs),
         'workers':spec.workers,'code_fingerprint':fingerprint(code),
         'memory':{'budget_bytes':budget,'peak_estimated_reserved_bytes':peak_reserved,
                   'peak_active_jobs':peak_jobs,'hard_rss_limit':False}})
