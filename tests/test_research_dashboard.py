"""Breaks caught: command injection, data escape and misleading task outcomes."""
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading

import pytest

ROOT = Path(__file__).resolve().parents[1]


def service():
    assert importlib.util.find_spec('services.research_dashboard'), 'dashboard task service missing'
    return importlib.import_module('services.research_dashboard')


def workspace(tmp_path):
    (tmp_path/'configs').mkdir()
    (tmp_path/'configs'/'acquire.toml').write_text('schema_version = 1\n', encoding='utf-8')
    (tmp_path/'history.sqlite').touch()
    (tmp_path/'datasets'/'sample').mkdir(parents=True)
    (tmp_path/'datasets'/'sample'/'manifest.json').write_text('{}')
    (tmp_path/'datasets'/'sample'/'bars.sqlite').touch()
    (tmp_path/'results'/'runs'/'example').mkdir(parents=True)
    (tmp_path/'results'/'runs'/'example'/'manifest.json').write_text('{}')
    (tmp_path/'results'/'runs'/'example'/'run.json').write_text('{}')
    return tmp_path


def test_catalog_is_relative_and_does_not_create_workspace(tmp_path):
    module = service()
    empty = module.ResearchDashboard(tmp_path/'missing')
    assert empty.catalog()['configs'] == []
    assert not (tmp_path/'missing').exists()
    manager = module.ResearchDashboard(workspace(tmp_path))
    catalog = manager.catalog()
    assert catalog['configs'] == ['configs/acquire.toml']
    assert catalog['archives'] == ['history.sqlite']
    assert catalog['datasets'] == ['datasets/sample']
    assert catalog['bundles'] == ['results/runs/example']
    assert catalog['authorization'] == 'not_granted'
    assert str(tmp_path) not in json.dumps(catalog)


@pytest.mark.parametrize('value', ['../secret.toml', '/etc/passwd', 'C:\\secret.toml',
    '\\\\host\\share\\secret.toml', 'configs/a.toml:stream', 'configs/../a.toml',
    'configs/a.toml.', 'configs/a.toml ', '--allow-mt5', '.env', 'ops.sqlite'])
def test_client_paths_fail_closed(tmp_path, value):
    module = service()
    manager = module.ResearchDashboard(workspace(tmp_path))
    with pytest.raises(module.DashboardError) as error:
        manager.submit({'operation':'g5-prepare', 'config':value})
    assert error.value.code == 'invalid_selection'
    assert manager.jobs() == []


@pytest.mark.parametrize('payload', [
    {'operation':'acquire', 'config':'configs/acquire.toml'},
    {'operation':'g5-prepare', 'config':'configs/acquire.toml', 'allow_mt5':True},
    {'operation':'run', 'config':'configs/acquire.toml'},
    {'operation':'report', 'bundle':'results/runs/example', 'config':'configs/acquire.toml'},
])
def test_operation_arguments_are_allowlisted(tmp_path, payload):
    module = service()
    manager = module.ResearchDashboard(workspace(tmp_path))
    with pytest.raises(module.DashboardError):
        manager.submit(payload)
    assert manager.jobs() == []


def test_hardlink_configs_are_not_listed_or_executed(tmp_path):
    module = service()
    root = workspace(tmp_path)
    os.link(root/'configs'/'acquire.toml', root/'configs'/'alias.toml')
    manager = module.ResearchDashboard(root)
    assert manager.catalog()['configs'] == []
    with pytest.raises(module.DashboardError):
        manager.submit({'operation':'g5-prepare', 'config':'configs/alias.toml'})


@pytest.mark.parametrize(('code','output','expected','error'), [
    (0, '{"status":"prepared","authorization":"not_granted"}', 'succeeded', None),
    (3, '{"status":"partial"}', 'partial', None),
    (2, '', 'failed', 'validation_failed'),
    (2, '{"status":"complete","path":"results/runs/blocked"}', 'failed', 'validation_failed'),
    (4, 'secret exception', 'failed', 'execution_failed'),
    (0, 'not JSON secret', 'failed', 'invalid_worker_output'),
    (0, '[]', 'failed', 'invalid_worker_output'),
])
def test_worker_exit_states_and_output_are_sanitized(tmp_path, monkeypatch, code, output, expected, error):
    module = service()
    manager = module.ResearchDashboard(workspace(tmp_path))
    def run(command, **kwargs):
        assert command[:3] == [sys.executable, '-B', str(ROOT/'scripts'/'research_dashboard.py')]
        assert kwargs.get('shell', False) is False
        kwargs['stdout'].write(output.encode())
        return subprocess.CompletedProcess(command, code)
    monkeypatch.setattr(module, 'run_worker', run)
    job = manager.submit({'operation':'g5-prepare','config':'configs/acquire.toml'})
    manager._thread.join(5)
    result = manager.job(job['id'])
    assert result['state'] == expected
    assert result['error'] == error
    if code == 2 and output:
        assert result['result']['path'] == 'results/runs/blocked'
    assert 'secret' not in json.dumps(result)


def test_timeout_and_oversized_output_are_failures(tmp_path, monkeypatch):
    module = service()
    manager = module.ResearchDashboard(workspace(tmp_path))
    def run(command, **kwargs):
        raise subprocess.TimeoutExpired(command, 3600)
    monkeypatch.setattr(module, 'run_worker', run)
    first = manager.submit({'operation':'g5-prepare','config':'configs/acquire.toml'})
    manager._thread.join(5)
    assert manager.job(first['id'])['error'] == 'execution_timeout'
    def huge(command, **kwargs):
        kwargs['stdout'].write(b'x' * (module.MAX_OUTPUT_BYTES + 1))
        return subprocess.CompletedProcess(command, 0)
    monkeypatch.setattr(module, 'run_worker', huge)
    second = manager.submit({'operation':'g5-prepare','config':'configs/acquire.toml'})
    manager._thread.join(5)
    assert manager.job(second['id'])['error'] == 'invalid_worker_output'


def test_single_active_job_and_history_eviction(tmp_path, monkeypatch):
    module = service()
    manager = module.ResearchDashboard(workspace(tmp_path))
    gate = threading.Event()
    def run(command, **kwargs):
        gate.wait(5)
        kwargs['stdout'].write(b'{"status":"prepared"}')
        return subprocess.CompletedProcess(command, 0)
    monkeypatch.setattr(module, 'run_worker', run)
    first = manager.submit({'operation':'g5-prepare','config':'configs/acquire.toml'})
    try:
        with pytest.raises(module.DashboardError) as error:
            manager.submit({'operation':'g5-prepare','config':'configs/acquire.toml'})
        assert error.value.code == 'research_busy'
    finally:
        gate.set()
        manager._thread.join(5)
    monkeypatch.setattr(module, 'MAX_JOBS', 1)
    second = manager.submit({'operation':'g5-prepare','config':'configs/acquire.toml'})
    manager._thread.join(5)
    assert [job['id'] for job in manager.jobs()] == [second['id']]
    with pytest.raises(module.DashboardError):
        manager.job(first['id'])


def child(root, payload, env=None):
    return subprocess.run([sys.executable, '-B', str(ROOT/'scripts/research_dashboard.py'),
        str(root), json.dumps(payload)], cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)


def test_real_child_prepares_g5_offline_without_leaking_paths(tmp_path):
    service()
    from tests.research.test_cli import g5_wrapper
    wrapper = g5_wrapper(tmp_path/'configs')
    guard = tmp_path/'guard'
    guard.mkdir()
    (guard/'sitecustomize.py').write_text(
        "import sys\n"
        "def deny(event, args):\n"
        "    if event.startswith('socket.') or (event == 'import' and args[0] in "
        "('MetaTrader5','services.research.providers.mt5')):\n"
        "        raise RuntimeError('OFFLINE_BOUNDARY_BROKEN')\n"
        "sys.addaudithook(deny)\n", encoding='utf-8')
    result = child(tmp_path, {'operation':'g5-prepare','config':'configs/g5.toml'},
                   dict(os.environ, PYTHONPATH=str(guard)))
    assert result.returncode == 0, result.stderr
    receipt = json.loads(result.stdout)
    assert receipt['status'] == 'prepared'
    assert receipt['authorization'] == 'not_granted'
    assert str(tmp_path) not in result.stdout + result.stderr
    assert not (wrapper.parent/'missing-terminal').exists()
    assert not (wrapper.parent/'research').exists()


def test_real_child_refuses_nested_config_escape_and_live_operation(tmp_path):
    service()
    from tests.research.test_cli import g5_wrapper
    g5_wrapper(tmp_path/'configs', acquire_config=str(tmp_path.parent/'external.toml'))
    result = child(tmp_path, {'operation':'g5-prepare','config':'configs/g5.toml'})
    assert result.returncode == 2
    assert str(tmp_path) not in result.stdout + result.stderr
    result = child(tmp_path, {'operation':'acquire','config':'configs/acquire.toml'})
    assert result.returncode == 2


def test_nested_g5_ads_is_rejected_before_loading_config(tmp_path, monkeypatch):
    from services.research import dashboard, configuration
    (tmp_path/'configs').mkdir()
    (tmp_path/'configs/g5.toml').write_text('acquire_config = "acquire.toml:stream"\n')
    reads = []
    monkeypatch.setattr(configuration, 'load_config', lambda *a, **k: reads.append(a) or {})
    with pytest.raises(service().DashboardError):
        dashboard.dispatch(tmp_path, {'operation':'g5-prepare','config':'configs/g5.toml'})
    assert reads == [], 'ADS reached the config loader'


@pytest.mark.parametrize('part', ['name:stream', 'name?wild', 'name\x01control'])
def test_nested_path_components_reject_alias_syntax(tmp_path, part):
    with pytest.raises(service().DashboardError):
        service().checked_path(tmp_path/part)


def test_real_child_dry_run_preserves_no_authorization(tmp_path):
    service()
    from tests.research.test_cli import g5_wrapper
    g5_wrapper(tmp_path/'configs')
    result = child(tmp_path, {'operation':'acquire-plan','config':'configs/acquire.toml'})
    assert result.returncode == 0, result.stderr
    output = json.loads(result.stdout)
    assert output['status'] == 'dry_run'
    assert output['allow_mt5'] is False
    assert output['archive'] == 'configs/research/archive.sqlite'
    assert not (tmp_path/'configs/research').exists()


def offline_flow(tmp_path):
    from tests.research.runner_fixture import frozen_case, baseline
    from tests.research.cli_fixture import config
    from services.research.contracts import to_jsonable
    spec, dataset, _ = frozen_case(tmp_path/'case', context_bars=1)
    (tmp_path/'configs').mkdir()
    selection = dataset.manifest.semantic['spec']
    config(tmp_path/'configs/dataset.toml', schema_version=1, root=str(tmp_path/'case'),
           destination=str(tmp_path/'case/frozen-dashboard'), spec=selection)
    value = to_jsonable(spec)
    value['strategy_id'] = 'dst'
    value['code_baseline'] = to_jsonable(baseline())
    # Synthetic fixture only: explicitly attest the dashboard entrypoints too.
    import hashlib
    for name in ('services/research_dashboard.py', 'scripts/research_dashboard.py'):
        value['code_baseline']['source_manifest'][name] = hashlib.sha256((ROOT/name).read_bytes()).hexdigest()
    value['variants'][0]['parameters'] = {'dema_length':1, 'atr_period':1}
    value['cohorts'] = [{'cohort_id':'empty-native','strategy_id':'dst','variant_id':'v0',
                        'path':'native','series':selection['series'],'causal_filters':{}}]
    config(tmp_path/'configs/run.toml', schema_version=1, root=str(tmp_path/'results'), spec=value)
    return value


def test_real_child_audit_freeze_run_and_verified_report(tmp_path):
    service()
    value = offline_flow(tmp_path)
    for operation in ('audit', 'freeze'):
        result = child(tmp_path, {'operation':operation,'config':'configs/dataset.toml','archive':'case/archive.sqlite'})
        assert result.returncode == 0, result.stderr
        if operation == 'audit': assert json.loads(result.stdout)['reports'][0]['status'] == 'complete'
        else: assert json.loads(result.stdout)['path'] == 'case/frozen-dashboard'
    run = child(tmp_path, {'operation':'run','config':'configs/run.toml','dataset':'case/frozen-dashboard'})
    assert run.returncode == 0, run.stderr
    bundle = json.loads(run.stdout)['path']
    report_file = tmp_path/bundle/'report.md'
    before = report_file.read_bytes()
    report = child(tmp_path, {'operation':'report','bundle':bundle})
    assert report.returncode == 0, report.stderr
    result = json.loads(report.stdout)
    assert result['verified'] is True
    assert 'inconclusive' in result['report']
    assert report_file.read_bytes() == before
    # Inspection refuses a corrupted bundle, not a successful preview of bad data.
    report_file.write_text('corrupt', encoding='utf-8')
    assert child(tmp_path, {'operation':'report','bundle':bundle}).returncode == 2


@pytest.mark.parametrize('operation', ['freeze','run'])
def test_real_child_rejects_nested_output_escape(tmp_path, operation):
    service()
    value = offline_flow(tmp_path)
    from tests.research.cli_fixture import config
    if operation == 'run':
        config(tmp_path/'configs/run.toml', schema_version=1, root=str(tmp_path.parent/'escaped-results'), spec=value)
        payload = {'operation':'run','config':'configs/run.toml','dataset':'case/snapshot'}
    else:
        from services.research.datasets import open_dataset
        selection = open_dataset(tmp_path/'case/snapshot').manifest.semantic['spec']
        config(tmp_path/'configs/dataset.toml', schema_version=1, root=str(tmp_path.parent),
               destination=str(tmp_path.parent/'escaped-dataset'), spec=selection)
        payload = {'operation':'freeze','config':'configs/dataset.toml','archive':'case/archive.sqlite'}
    result = child(tmp_path, payload)
    assert result.returncode == 2
    assert str(tmp_path) not in result.stdout + result.stderr


@pytest.mark.skipif(os.name != 'nt', reason='Windows process-tree regression')
def test_worker_timeout_terminates_spawned_descendant(tmp_path):
    module = service()
    assert hasattr(module, 'run_worker'), 'tree-aware worker launcher missing'
    import ctypes
    pidfile = tmp_path/'descendant.txt'
    source = ("import subprocess,sys,time; from pathlib import Path; "
              "p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(90)']); "
              f"Path({str(pidfile)!r}).write_text(str(p.pid)); time.sleep(90)")
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    try:
        with pytest.raises(subprocess.TimeoutExpired):
            module.run_worker([sys.executable, '-c', source], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=3, cwd=tmp_path, shell=False)
        assert pidfile.exists(), 'parent did not get far enough to spawn'
        handle = kernel.OpenProcess(0x00100000, False, int(pidfile.read_text()))
        if handle:
            try:
                assert kernel.WaitForSingleObject(handle, 0) == 0, 'descendant survived timeout'
            finally:
                kernel.CloseHandle(handle)
    finally:
        if pidfile.exists():
            subprocess.run(['taskkill', '/PID', pidfile.read_text(), '/F'], capture_output=True)
