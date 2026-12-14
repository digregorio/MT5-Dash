"""Offline publication above the runner: immutable bundles, attempts and jobs.

Checksums detect corruption, not a malicious publisher who can re-sign files.
OS locks serialize cooperative writers; consumers never see a staging bundle.
"""
from contextlib import contextmanager
from dataclasses import replace
import hashlib
import errno
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import time

from .contracts import (
    ArtifactPaths, CodeFingerprint, CostedTrade, EvaluationResult, JobResult,
    MetricsReport, ResearchError, RunResult, RunSpec, canonical_json, fingerprint,
    from_dict, to_jsonable,
)
from .datasets import _rename_without_overwrite
from .evaluation import evaluate
from .fingerprints import capture_code, resource_guard, run_fingerprint, verify_code, verify_implementation
from .metrics import summarize
from .runner import _REPOSITORY, _RESOURCES, _requirements, run_research

_DIGEST = re.compile(r'[0-9a-f]{64}\Z')
_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,95}\Z')
_RESERVED = {'con','prn','aux','nul',*(f'com{i}' for i in range(10)),*(f'lpt{i}' for i in range(10))}
_FULL = {'run.json','trades.jsonl','metrics.json','evaluation.json','diagnostics.json','report.md'}
_PARTIAL = {'run.json','diagnostics.json','report.md'}


def _path_components(path):
    for part in path.parts:
        # A real Windows drive separator is the sole permitted colon. Split
        # UNC anchors too, so share/server components get the same checks.
        if part == path.anchor and re.fullmatch(r'[A-Za-z]:',path.drive):
            part = part[len(path.drive):]
        for name in re.split(r'[\\/]+',part):
            if (name.endswith(('.', ' ')) or ':' in name
                    or name.casefold() in {'ops.sqlite','ops.sqlite-wal','ops.sqlite-shm','.env'}):
                raise ResearchError('unsafe_path')


def _without_extended_drive(path):
    if (os.name == 'nt' and path.drive.startswith('\\\\?\\')
            and re.fullmatch(r'[A-Za-z]:', path.drive[4:])):
        return Path(str(path)[4:])
    return path


def research_path(path):
    """Refuse aliases and repository destinations other than data/research.

    External research roots are explicit caller choices, not inferred live paths.
    Recheck every generated child too. Hostile concurrent filesystem replacement
    is outside the cooperative-writer threat model.
    """
    path = Path(path).absolute()
    _path_components(path)
    for candidate in (path, *path.parents):
        if candidate.is_symlink() or candidate.is_junction():
            raise ResearchError('unsafe_path')
        if candidate.is_file() and candidate.stat().st_nlink != 1:
            raise ResearchError('unsafe_path')
    # Concurrent Windows resolution may return an extended drive prefix. The
    # repository boundary must use the same representation as the target.
    resolved = _without_extended_drive(path.resolve())
    repository = _without_extended_drive(_REPOSITORY)
    research_root = _without_extended_drive(_REPOSITORY/'data/research')
    _path_components(resolved)
    if resolved.is_relative_to(repository) and not resolved.is_relative_to(research_root):
        raise ResearchError('unsafe_path', 'repository writes are restricted to data/research')
    return resolved


def _identifier(value, *, digest=False):
    if not isinstance(value,str) or not (_DIGEST if digest else _ID).fullmatch(value) or value.casefold() in _RESERVED:
        raise ResearchError('unsafe_path')
    return value


def _safe(value):
    """Reject structured secrets or raw bar arrays instead of silently deleting evidence."""
    value = to_jsonable(value)
    if isinstance(value,dict):
        for key, item in value.items():
            separated = re.sub(r'([A-Z]+)([A-Z][a-z])',r'\1_\2',key)
            separated = re.sub(r'([a-z0-9])([A-Z])',r'\1_\2',separated)
            words = set(re.findall(r'[a-z]+',separated.casefold()))
            # A Python source path mapped to a SHA-256 is fingerprint evidence,
            # not a credential field (e.g. scripts/html-token-validator.py).
            source_hash = '/' in key and key.endswith('.py') and isinstance(item,str) and _DIGEST.fullmatch(item)
            if ((not source_hash and words & {'password','passwd','secret','token','credentials','login','terminal'})
                    or key.casefold() in {'source_time_raw','tick_volume','real_volume'}
                    or (key.casefold() in {'bars','ohlc','rates'} and isinstance(item,list))):
                raise ResearchError('sensitive_artifact')
            _safe(item)
    elif isinstance(value,list):
        for item in value:
            _safe(item)
    return value


@contextmanager
def _lock(path):
    path = research_path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('a+b') as stream:
        stream.seek(0,2)
        if not stream.tell():
            stream.write(b'0'); stream.flush()
        stream.seek(0)
        if os.name == 'nt':
            import msvcrt
            # LK_LOCK gives up after ten one-second retries, shorter than a
            # real replay. Use the nonblocking primitive with a bounded wait.
            deadline = time.monotonic()+600
            while True:
                try:
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as exc:
                    if exc.errno not in (errno.EACCES,errno.EAGAIN,errno.EDEADLK) or time.monotonic() >= deadline:
                        raise ResearchError('artifact_writer_busy') from exc
                    time.sleep(0.05)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == 'nt':
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def _atomic(path, payload):
    path = research_path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f'.{path.name}.', dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as stream:
            stream.write(payload); stream.flush(); os.fsync(stream.fileno())
        os.replace(name,path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def _write_model(path, value):
    content = _safe(value)
    _atomic(path, (canonical_json({'payload':content,'sha256':fingerprint(content)})+'\n').encode())


def _read_model(path, error):
    try:
        path = research_path(path)
        data = json.loads(path.read_text(encoding='utf-8'))
        if set(data) != {'payload','sha256'} or fingerprint(data['payload']) != data['sha256']:
            raise ValueError('checksum')
        return data['payload']
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ResearchError(error) from exc


def _semantic(value):
    """Only execution observations vary when an immutable job is recomputed."""
    value = to_jsonable(value)
    if isinstance(value,dict):
        return {k:_semantic(v) for k,v in value.items() if k not in {'telemetry','memory','workers'}}
    if isinstance(value,list):
        return [_semantic(v) for v in value]
    return value


class FileCheckpointStore:
    def __init__(self,root:Path):
        self.root = research_path(root)

    def load(self,job_fingerprint):
        path = research_path(self.root/f'{_identifier(job_fingerprint,digest=True)}.json')
        if not path.exists():
            return None
        try:
            result = from_dict(JobResult,_read_model(path,'checkpoint_hash_mismatch'))
            if result.fingerprint != job_fingerprint or result.status != 'complete':
                raise ValueError('identity/status')
            return result
        except (ValueError, TypeError, KeyError, ResearchError) as exc:
            raise ResearchError('checkpoint_hash_mismatch') from exc

    def save(self,job_fingerprint,result):
        _identifier(job_fingerprint,digest=True)
        if result.status != 'complete':
            raise ResearchError('incomplete_checkpoint')
        if result.fingerprint != job_fingerprint:
            raise ResearchError('checkpoint_fingerprint_mismatch')
        _safe(result)
        with _lock(self.root/f'.{job_fingerprint}.lock'):
            old = self.load(job_fingerprint)
            if old is not None:
                if _semantic(old) != _semantic(result):
                    raise ResearchError('checkpoint_conflict')
                return
            _write_model(self.root/f'{job_fingerprint}.json',result)


def read_campaign(root,campaign_id):
    return _read_model(Path(root)/'campaigns'/f'{_identifier(campaign_id)}.json','campaign_hash_mismatch')


def _protocol(spec):
    return {k:v for k,v in to_jsonable(spec).items() if k not in {'memory_budget_mb','workers'}}


def _begin(root,spec,run_id):
    _safe(spec)
    path = root/'campaigns'/f'{spec.campaign_id}.json'
    with _lock(root/'campaigns'/'.catalog.lock'):
        protocol = _protocol(spec)
        if path.exists():
            state = read_campaign(root,spec.campaign_id)
            if state['protocol'] != protocol:
                raise ResearchError('campaign_protocol_changed')
        else:
            prior = []
            for old in sorted((root/'campaigns').glob('*.json')):
                existing = _read_model(old,'campaign_hash_mismatch')
                interval = existing['protocol']['evaluation']
                if interval['start'] < spec.evaluation.end and interval['end'] > spec.evaluation.start:
                    prior.append(existing['protocol']['campaign_id'])
            state = {'schema_version':1,'protocol':protocol,'prior_period_campaigns':prior,'attempts':[]}
        ordinal = len(state['attempts'])+1
        state['attempts'].append({'ordinal':ordinal,'run_id':run_id,'status':'started',
                                 'variants':[v.variant_id for v in spec.variants]})
        _write_model(path,state)
        return state,ordinal


def _finish(root,campaign_id,ordinal,status,*,error=None):
    with _lock(root/'campaigns'/'.catalog.lock'):
        state = read_campaign(root,campaign_id)
        item = state['attempts'][ordinal-1]
        item['status'] = status
        if error:
            item['error_type'] = error  # type only; exception text can contain credentials
        _write_model(root/'campaigns'/f'{campaign_id}.json',state)


def _paths(path):
    return ArtifactPaths(path,{name:name for name in sorted(p.name for p in path.iterdir())})


def read_bundle(directory,*,missing_report=False):
    """Read only a strict, hash-checked bundle; no dataset, replay or provider I/O."""
    directory = research_path(directory)
    try:
        manifest = _read_model(directory/'manifest.json','artifact_hash_mismatch')
        expected = _FULL if manifest['status']=='complete' else _PARTIAL
        if manifest['schema_version'] != 1 or set(manifest['files']) != expected:
            raise ValueError('manifest schema')
        actual = {p.name for p in directory.iterdir()}
        allowed = expected|{'manifest.json'}
        if actual != allowed and not (missing_report and actual == allowed-{'report.md'}):
            raise ValueError('bundle members')
        for name, digest in manifest['files'].items():
            file = research_path(directory/name)
            if missing_report and name=='report.md' and not file.exists():
                continue
            if hashlib.sha256(file.read_bytes()).hexdigest() != digest:
                raise ValueError('file digest')
        run = from_dict(RunResult,json.loads((directory/'run.json').read_text(encoding='utf-8')))
        diagnostics = json.loads((directory/'diagnostics.json').read_text(encoding='utf-8'))
        spec = from_dict(RunSpec,run.diagnostics['publication']['spec'])
        code = from_dict(CodeFingerprint,run.diagnostics['publication']['code'])
        if run.fingerprint != manifest['run_id'] or run_fingerprint(spec,code) != run.fingerprint or run.status != manifest['status']:
            raise ValueError('run identity')
        metrics, evaluation = MetricsReport({}), from_dict(EvaluationResult,diagnostics['evaluation'])
        if run.status == 'complete':
            rows = {j.fingerprint:[] for j in run.jobs}
            for line in (directory/'trades.jsonl').read_text(encoding='utf-8').splitlines():
                entry = json.loads(line)
                rows[entry['job']].append(from_dict(CostedTrade,entry['record']))
            run = replace(run,jobs=tuple(replace(j,records=tuple(rows[j.fingerprint])) for j in run.jobs))
            metrics = from_dict(MetricsReport,json.loads((directory/'metrics.json').read_text(encoding='utf-8')))
            evaluation = from_dict(EvaluationResult,json.loads((directory/'evaluation.json').read_text(encoding='utf-8')))
        return {'run':run,'metrics':metrics,'evaluation':evaluation,'manifest':manifest,
                'job_diagnostics':diagnostics['jobs']}
    except (OSError,ValueError,KeyError,TypeError,AttributeError,ResearchError) as exc:
        raise ResearchError('artifact_hash_mismatch') from exc


def _publish(destination,run,metrics,evaluation):
    from .reporting import render_report
    destination = research_path(destination)
    destination.parent.mkdir(parents=True,exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f'.{destination.name}.staging-',dir=destination.parent))
    try:
        partial = run.status != 'complete'
        stored = replace(run,jobs=() if partial else tuple(replace(j,records=()) for j in run.jobs))
        job_diagnostics = {j.fingerprint:{'status':j.status,'diagnostics':j.diagnostics,'quality':j.quality}
                           for j in run.jobs}
        files = {'run.json':canonical_json(stored)+'\n',
                 'diagnostics.json':canonical_json({'schema_version':1,'evaluation':evaluation,
                      'jobs':job_diagnostics})+'\n',
                 'report.md':render_report(stored if partial else run,metrics,evaluation,
                                           job_diagnostics=job_diagnostics)}
        if not partial:
            files.update({'trades.jsonl':''.join(canonical_json({'job':j.fingerprint,'record':r})+'\n'
                           for j in run.jobs for r in j.records),
                          'metrics.json':canonical_json(metrics)+'\n','evaluation.json':canonical_json(evaluation)+'\n'})
        for name,text in files.items():
            _atomic(staging/name,text.encode('utf-8'))
        manifest = {'schema_version':1,'run_id':run.fingerprint,'status':run.status,
                    'files':{name:hashlib.sha256(text.encode('utf-8')).hexdigest() for name,text in files.items()}}
        _write_model(staging/'manifest.json',manifest)
        read_bundle(staging)
        try:
            _rename_without_overwrite(staging,destination)
        except OSError:
            if not destination.exists():
                raise
            winner = read_bundle(destination)
            if winner['run'].fingerprint != run.fingerprint or _semantic(winner['run']) != _semantic(stored if partial else run):
                raise ResearchError('artifact_destination_conflict')
        return _paths(destination)
    finally:
        if staging.exists():
            shutil.rmtree(staging)  # this call's unique, unpublished staging only


def execute_run(spec,dataset,registry,root:Path)->ArtifactPaths:
    """Record every attempted variant before replay; only complete bundles get trades."""
    _identifier(spec.campaign_id)
    for previous in spec.previous_campaigns:
        _identifier(previous)
    _safe(spec)
    root = research_path(root)
    if spec.dataset_id != dataset.manifest.dataset_id:
        raise ResearchError('dataset_id_mismatch')
    code = capture_code(spec.code_baseline,repository=_REPOSITORY,
                        resources=(*_RESOURCES,*registry.resources(spec.strategy_id)))
    # Reuse the runner's attested requirements validation before persistence.
    # Attempts still precede replay, but malformed parameters are not attempts.
    with resource_guard(code):
        adapter = registry.create(spec.strategy_id)
        implementation = adapter.implementation_files()
        _requirements(adapter,spec)
    verify_implementation(code,implementation)
    verify_code(code)
    run_id = run_fingerprint(spec,code)
    state,ordinal = _begin(root,spec,run_id)
    try:
        with _lock(root/'locks'/f'{run_id}.lock'):
            verify_code(code)
            destination = root/'runs'/run_id
            if destination.exists():
                existing = read_bundle(destination)
                if existing['run'].fingerprint != run_id:
                    raise ResearchError('artifact_destination_conflict')
                _finish(root,spec.campaign_id,ordinal,'complete')
                return _paths(destination)
            run = run_research(spec,dataset,registry,checkpoint=FileCheckpointStore(root/'checkpoints'))
            verify_code(code)
            if run.fingerprint != run_id:
                raise ResearchError('code_changed_during_run')
            _safe(run)
            records = tuple(r for j in run.jobs for r in j.records)
            metrics = summarize(records,group_by=('strategy','variant_id','scenario','path','source','broker_symbol','timeframe','entry_year_utc'))
            evaluation = evaluate(records,spec.protocol,quality=run.quality,cohorts=spec.cohorts)
            metadata = {'spec':spec,'code':code,'campaign':state,
                        'dataset':{'dataset_id':dataset.manifest.dataset_id,'selection':dataset.manifest.semantic['spec'],
                                   'coverage':[{'key':s['key'],'coverage':s['coverage']} for s in dataset.manifest.semantic['series']],
                                   'audit':[{ 'key':a.key,'watermark':a.watermark,'effective_segments':a.effective_segments,
                                              'checkpoint_count':len(a.checkpoints),'attempt_count':len(a.attempts),
                                              'unresolved_errors':a.unresolved_errors} for a in dataset.manifest.audits]}}
            run = replace(run,diagnostics={**run.diagnostics,'publication':to_jsonable(metadata)})
            _safe(run)
            if run.status != 'complete':
                destination = root/'partials'/run_id/str(ordinal)
            verify_code(code)
            paths = _publish(destination,run,metrics,evaluation)
            _finish(root,spec.campaign_id,ordinal,run.status)
            return paths
    except Exception as exc:
        _finish(root,spec.campaign_id,ordinal,'failed',error=type(exc).__name__)
        raise
