"""MT5-free dashboard boundary. No research implementation imports in the API."""
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import threading
from uuid import uuid4

REPOSITORY = Path(__file__).resolve().parents[1]
MAX_JOBS = 100
MAX_OUTPUT_BYTES = 4 * 1024 * 1024
TIMEOUT_SECONDS = 3600
OPERATIONS = {
    'g5-prepare': ('config',),
    'acquire-plan': ('config',),
    'audit': ('config', 'archive'),
    'freeze': ('config', 'archive'),
    'run': ('config', 'dataset'),
    'report': ('bundle',),
}
_PROTECTED = {'.env', 'ops.sqlite', 'ops.sqlite-wal', 'ops.sqlite-shm'}
_RESERVED = re.compile(r'(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?$', re.I)


class DashboardError(Exception):
    def __init__(self, code, status=422):
        self.code, self.status = code, status
        super().__init__(code)


def checked_path(path):
    """Reject aliases even on ancestors; never create directories on reads."""
    path = Path(path).absolute()
    try:
        for candidate in (path, *path.parents):
            if candidate.is_symlink() or candidate.is_junction():
                raise DashboardError('invalid_selection')
            if candidate.is_file() and candidate.stat().st_nlink != 1:
                raise DashboardError('invalid_selection')
            name = candidate.name
            if (name.endswith(('.', ' ')) or name.casefold() in _PROTECTED
                    or _RESERVED.fullmatch(name)
                    or any(ord(c) < 32 or c in ':*?"<>|' for c in name)):
                raise DashboardError('invalid_selection')
        return path.resolve()
    except OSError:
        raise DashboardError('invalid_selection') from None


def selected_path(root, value, *, kind):
    if (type(value) is not str or not value or len(value) > 512
            or any(ord(c) < 32 for c in value) or any(c in value for c in '\\:*?"<>|')
            or value.startswith(('/', '-'))
            or any(p in ('', '.', '..') for p in value.split('/'))):
        raise DashboardError('invalid_selection')
    root = checked_path(root)
    path = checked_path(root / value)
    if not path.is_relative_to(root):
        raise DashboardError('invalid_selection')
    if kind == 'config':
        valid = value.startswith('configs/') and path.suffix == '.toml' and path.is_file()
    elif kind == 'archive':
        valid = path.suffix == '.sqlite' and path.is_file()
    else:
        valid = path.is_dir() and checked_path(path/'manifest.json').is_file()
    if not valid:
        raise DashboardError('invalid_selection')
    return path


def validate_payload(root, payload):
    if (type(payload) is not dict or type(payload.get('operation')) is not str
            or payload['operation'] not in OPERATIONS):
        raise DashboardError('invalid_operation')
    fields = OPERATIONS[payload['operation']]
    if set(payload) != {'operation', *fields}:
        raise DashboardError('invalid_arguments')
    return {key: selected_path(root, payload[key], kind=key) for key in fields}


def _now():
    return datetime.now(timezone.utc).isoformat()


def run_worker(command, *, timeout, **kwargs):
    """Keep the parent alive until its tree is terminated on timeout."""
    if os.name == 'nt':
        kwargs['creationflags'] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs['start_new_session'] = True
    with subprocess.Popen(command, **kwargs) as process:
        try:
            return subprocess.CompletedProcess(command, process.wait(timeout=timeout))
        except subprocess.TimeoutExpired:
            if os.name == 'nt':
                # subprocess.run(timeout=...) kills the parent too early for /T
                # to identify spawned pool workers. Kill the live tree first.
                subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
            else:
                os.killpg(process.pid, signal.SIGKILL)
            process.kill()
            process.wait()
            raise


class ResearchDashboard:
    def __init__(self, root):
        self.root = Path(root).absolute()
        self._jobs = {}
        self._lock = threading.Lock()
        self._thread = None

    def catalog(self):
        root = checked_path(self.root)
        result = dict(configs=[], archives=[], datasets=[], bundles=[],
                      operations=list(OPERATIONS), authorization='not_granted',
                      history='memory_only', max_active_jobs=1, truncated=False)
        if not root.is_dir():
            return result
        seen = 0
        for directory, dirs, files in os.walk(root, followlinks=False):
            safe_dirs = []
            for name in sorted(dirs):
                try:
                    checked_path(Path(directory)/name)
                    if not name.startswith('.'):
                        safe_dirs.append(name)
                except DashboardError:
                    pass
            dirs[:] = safe_dirs
            for name in sorted(files):
                seen += 1
                if seen > 10000:
                    result['truncated'] = True
                    return result
                path = Path(directory)/name
                relative = path.relative_to(root).as_posix()
                kind = ('configs' if relative.startswith('configs/') and name.endswith('.toml')
                        else 'archives' if name.endswith('.sqlite') and name != 'bars.sqlite'
                        else None)
                try:
                    checked_path(path)
                    if name == 'manifest.json':
                        if (path.parent/'bars.sqlite').is_file():
                            kind = 'datasets'
                        elif (path.parent/'run.json').is_file():
                            kind = 'bundles'
                        relative = path.parent.relative_to(root).as_posix()
                    if kind:
                        if len(result[kind]) < 200:
                            result[kind].append(relative)
                        else:
                            result['truncated'] = True
                except DashboardError:
                    pass
        return result

    def jobs(self):
        with self._lock:
            return [deepcopy({k:v for k,v in job.items() if k != 'result'})
                    for job in reversed(list(self._jobs.values()))]

    def job(self, identifier):
        with self._lock:
            if identifier not in self._jobs:
                raise DashboardError('job_not_found', 404)
            return deepcopy(self._jobs[identifier])

    def submit(self, payload):
        validate_payload(self.root, payload)
        with self._lock:
            if any(j['state'] in ('queued', 'running') for j in self._jobs.values()):
                raise DashboardError('research_busy', 409)
            while len(self._jobs) >= MAX_JOBS:
                del self._jobs[next(iter(self._jobs))]
            job = dict(id=uuid4().hex, operation=payload['operation'], state='queued',
                       created_at=_now(), finished_at=None, exit_code=None,
                       error=None, result=None, inputs=dict(payload))
            self._jobs[job['id']] = job
            self._thread = threading.Thread(target=self._work, args=(job['id'], dict(payload)),
                                            daemon=True, name='offline-research')
            self._thread.start()
            return deepcopy(job)

    def _work(self, identifier, payload):
        with self._lock:
            self._jobs[identifier]['state'] = 'running'
        state, error, result, code = 'failed', None, None, None
        command = [sys.executable, '-B', str(REPOSITORY/'scripts/research_dashboard.py'),
                   str(self.root), json.dumps(payload)]
        try:
            with tempfile.TemporaryFile() as output:
                completed = run_worker(command, cwd=REPOSITORY, stdout=output,
                    stderr=subprocess.DEVNULL, timeout=TIMEOUT_SECONDS, shell=False)
                code = completed.returncode
                if code not in (0, 2, 3):
                    error = 'validation_failed' if code == 2 else 'execution_failed'
                else:
                    if code == 2:
                        error = 'validation_failed'
                    output.seek(0)
                    raw = output.read(MAX_OUTPUT_BYTES + 1)
                    if len(raw) > MAX_OUTPUT_BYTES:
                        raise ValueError('output too large')
                    if raw or code != 2:
                        result = json.loads(raw, parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
                        if not isinstance(result, dict):
                            raise ValueError('output must be an object')
                        # JSON exponent overflow (1e9999) bypasses parse_constant;
                        # reject it before FastAPI attempts strict serialization.
                        json.dumps(result, allow_nan=False)
                    if code != 2:
                        state = 'succeeded' if code == 0 else 'partial'
        except subprocess.TimeoutExpired:
            error = 'execution_timeout'
        except (ValueError, UnicodeError):
            error, result = 'invalid_worker_output', None
        except Exception:
            error = 'execution_failed'
        with self._lock:
            self._jobs[identifier].update(state=state, error=error, result=result,
                                         exit_code=code, finished_at=_now())
