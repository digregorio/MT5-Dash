"""Offline-only child dispatcher. Never imported by the web API process."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
import tomllib

from services.research_dashboard import DashboardError, checked_path, validate_payload
from .contracts import ResearchError, canonical_json


def _inside(root, path):
    path = checked_path(path)
    if not path.is_relative_to(root):
        raise DashboardError('invalid_selection')
    return path


def _config(root, path, kind):
    from .configuration import load_config
    data = load_config(path, kind=kind)
    for key in ('root', 'archive', 'destination'):
        if key in data:
            _inside(root, data[key])
    return data


def dispatch(root, payload):
    root = checked_path(root)
    paths = validate_payload(root, payload)
    operation = payload['operation']
    if operation == 'g5-prepare':
        # Check the reference BEFORE loading the acquisition config. Terminal/data
        # targets are not filesystem-inspected; prepare retains lexical semantics.
        with paths['config'].open('rb') as stream:
            raw = tomllib.load(stream)
        reference = raw.get('acquire_config')
        if type(reference) is not str or not reference.strip():
            raise DashboardError('invalid_selection')
        acquisition = _inside(root, Path(os.path.abspath(paths['config'].parent/reference)))
        _config(root, acquisition, 'acquire')
        from .g5_preparation import prepare
        return prepare(paths['config']), 0
    if operation == 'report':
        from .artifacts import read_bundle
        from .reporting import render_report
        bundle = read_bundle(paths['bundle'])
        return {'run_id':bundle['run'].fingerprint, 'status':bundle['run'].status,
                'verified':True, 'report':render_report(bundle['run'], bundle['metrics'],
                    bundle['evaluation'], job_diagnostics=bundle['job_diagnostics'])}, 0
    kind = 'acquire' if operation == 'acquire-plan' else 'run' if operation == 'run' else 'dataset'
    _config(root, paths['config'], kind)
    arguments = ['acquire' if operation == 'acquire-plan' else operation,
                 '--config', str(paths['config'])]
    if operation == 'acquire-plan':
        arguments.append('--dry-run')
    for key in ('archive', 'dataset'):
        if key in paths:
            arguments.extend([f'--{key}', str(paths[key])])
    from .cli import main as cli
    stream = io.StringIO()
    with redirect_stdout(stream):
        code = cli(arguments)
    if code not in (0, 2, 3):
        return None, code
    # A blocked run can still publish a verified diagnostic bundle. Keep its
    # structured output, rather than claiming it succeeded or discarding evidence.
    output = stream.getvalue()
    result = json.loads(output) if output.strip() else None
    if result:
        for key in ('path', 'archive', 'root'):
            if key in result:
                result[key] = _inside(root, result[key]).relative_to(root).as_posix()
    return result, code


def main(argv):
    try:
        if len(argv) != 2:
            raise DashboardError('invalid_arguments')
        result, code = dispatch(Path(argv[0]), json.loads(argv[1]))
        if result is not None:
            print(canonical_json(result))
        return code
    except (DashboardError, ResearchError, ValueError, OSError):
        print('research: validation_failed', file=sys.stderr)
        return 2
    except Exception:
        print('research: execution_failed', file=sys.stderr)
        return 4
