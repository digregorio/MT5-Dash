"""Continuous offline replay by physical instrument, never by year or cost.

This runner consumes an already frozen dataset. It never acquires history,
constructs operational stores, classifies performance or starts a campaign.
"""
from dataclasses import replace
from pathlib import Path
import time

from .contracts import (
    AdapterInput, DatasetSpec, InstrumentKey, JobCoverage, JobResult, QualityIndex,
    QualityIssue, QualityScope, ResearchError, RunResult, SeriesKey,
    SourceDescriptor, fingerprint, from_dict,
)
from .costs import apply_costs, _validate_profile
from .datasets import load_series, open_dataset
from .fingerprints import (
    capture_code, job_fingerprint, run_fingerprint, verify_code, verify_implementation,
)

_REPOSITORY = Path(__file__).resolve().parents[2]
# Public repository resources observed by the conservative approved superset.
# No environment, credentials, recent-bar cache or operational database is read.
_RESOURCES = tuple(_REPOSITORY/n for n in ('README.md','.env.example','shared-contracts/instrument_aliases.v1.json')
                   if (_REPOSITORY/n).is_file())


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


def _job(spec,dataset,adapter,requirements,code,job):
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
         'telemetry':{'read_seconds':read_seconds,'replay_seconds':replay_seconds}},
        QualityIndex((replace(job,status=status),),tuple(issues)))


def run_research(spec,dataset,registry,*,checkpoint=None):
    """Run each physical instrument once; cost scenarios never trigger replay."""
    if type(spec.workers) is not int or spec.workers!=1:
        raise ResearchError('unsupported_workers','sequential runner requires workers=1')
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
    code=capture_code(spec.code_baseline,repository=_REPOSITORY,resources=_RESOURCES)
    adapter=registry.create(spec.strategy_id)
    verify_implementation(code,adapter.implementation_files())
    verify_code(code)
    requirements=_requirements(adapter,spec)
    inventory=_inventory(spec,selection,requirements,code)
    jobs=[]
    for job in inventory:
        verify_code(code)
        cached=checkpoint.load(job.job_id) if checkpoint is not None else None
        if cached is not None:
            if (cached.fingerprint!=job.job_id or len(cached.quality.jobs)!=1
                    or cached.quality.jobs[0].instrument!=job.instrument):
                raise ResearchError('checkpoint_fingerprint_mismatch')
            jobs.append(cached)
            continue
        result=_job(spec,dataset,adapter,requirements,code,job)
        verify_code(code)
        jobs.append(result)
        if checkpoint is not None and result.status=='complete':
            checkpoint.save(job.job_id,result)
    verify_code(code)
    quality=QualityIndex(tuple(j for result in jobs for j in result.quality.jobs),
        tuple(issue for result in jobs for issue in result.quality.issues))
    return RunResult(run_fingerprint(spec,code),
        'complete' if all(j.status=='complete' for j in jobs) else 'partial',tuple(jobs),quality,
        {'jobs_expected':len(inventory),'jobs_completed':sum(j.status=='complete' for j in jobs),
         'workers':1,'code_fingerprint':fingerprint(code)})
