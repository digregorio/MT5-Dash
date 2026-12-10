"""Breaks caught: accidental SDK use, permissive TOML and misleading process status."""
from dataclasses import replace
import importlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from services.research.contracts import ResearchError, to_jsonable
from .cli_fixture import config
from .runner_fixture import frozen_case

ROOT = Path(__file__).resolve().parents[2]


def api():
    assert importlib.util.find_spec('services.research.cli'), 'CLI absent'
    return importlib.import_module('services.research.cli')


def command(tmp_path, *args, network_guard=False):
    # This path is inherited by the clean launcher child too: an SDK import is
    # an observable test failure, not a dependency missing on this workstation.
    guard = tmp_path/'guard'
    guard.mkdir(exist_ok=True)
    (guard/'MetaTrader5.py').write_text("raise RuntimeError('SDK_IMPORT_FORBIDDEN')\n", encoding='utf-8')
    if network_guard:
        (guard/'sitecustomize.py').write_text(
            "import sys\n"
            "def _deny(event, args):\n"
            "    if event in ('socket.__new__', 'socket.connect', 'socket.getaddrinfo'):\n"
            "        raise RuntimeError('NETWORK_ACCESS_FORBIDDEN')\n"
            "    if event == 'import' and args and args[0] in ('MetaTrader5', 'services.research.providers.mt5'):\n"
            "        raise RuntimeError('PROVIDER_IMPORT_FORBIDDEN')\n"
            "sys.addaudithook(_deny)\n",
            encoding='utf-8',
        )
    env = dict(os.environ, PYTHONPATH=str(guard)+os.pathsep+str(ROOT))
    env.pop('RESEARCH_TEST_ROOT', None)
    return subprocess.run([sys.executable,'-B','-m','services.research',*map(str,args)],
                          cwd=tmp_path, env=env, text=True, capture_output=True, timeout=480)


def g5_wrapper(tmp_path, **changes):
    from services.research.configuration import load_config

    tmp_path.mkdir(parents=True, exist_ok=True)
    example = load_config(ROOT/'docs/research/examples/acquire.toml', kind='acquire')
    spec = to_jsonable(example['spec'])
    spec['terminal'] = {
        'executable': str(tmp_path/'missing-terminal'/'terminal64.exe'),
        'expected_data_directory': str(tmp_path/'missing-research-data'),
        'forbidden_executables': [str(tmp_path/'operations'/'terminal64.exe')],
        'forbidden_data_directories': [str(tmp_path/'operations-data')],
        'exclusive_research_ack': True,
        'policy_exception_reference': 'POLICY-EXCEPTION-2026',
        'provisioning_approval_reference': 'PROVISIONING-2026',
    }
    config(
        tmp_path/'acquire.toml', schema_version=1,
        root=str(tmp_path/'research'), archive=str(tmp_path/'research'/'archive.sqlite'),
        spec=spec,
    )
    wrapper = {
        'schema_version': 1,
        'acquire_config': 'acquire.toml',
        'g4_acceptance_reference': 'G4-ACCEPTANCE-2026',
        'human_approval_reference': 'G5-HUMAN-REVIEW-2026',
        'clock_mode': 'native_input_parity',
        'cost_mode': 'gross_only',
        'split_id': 'SPLIT-2026',
        'baseline_id': 'BASELINE-2026',
        'memory_budget_mb': 512,
        'workers': 1,
    }
    wrapper.update(changes)
    return config(tmp_path/'g5.toml', **wrapper)


def test_help_lists_exact_commands_without_sdk_or_runtime_writes(tmp_path):
    api()
    result = command(tmp_path, '--help')
    assert result.returncode == 0, result.stderr
    assert '{acquire,audit,freeze,run,report,g5-prepare}' in result.stdout
    assert set(p.name for p in tmp_path.iterdir()) == {'guard'}
    for name in ('acquire','audit','freeze','run','report','g5-prepare'):
        assert command(tmp_path,name,'--help').returncode == 0


def test_g5_prepare_cli_emits_one_receipt_and_sanitizes_invalid_input(tmp_path):
    wrapper = g5_wrapper(tmp_path)

    result = command(tmp_path, 'g5-prepare', '--config', wrapper)

    assert result.returncode == 0, result.stderr
    assert len(result.stdout.splitlines()) == 1
    receipt = json.loads(result.stdout)
    assert receipt['status'] == 'prepared'
    assert receipt['authorization'] == 'not_granted'
    help_result = command(tmp_path, 'g5-prepare', '--help')
    assert help_result.returncode == 0, help_result.stderr
    assert '--config CONFIG' in help_result.stdout

    invalid = g5_wrapper(tmp_path/'invalid', human_approval_reference='G5-TOKEN-NEVER-LEAK')
    denied = command(tmp_path/'invalid', 'g5-prepare', '--config', invalid)
    assert denied.returncode == 2
    assert 'G5-TOKEN-NEVER-LEAK' not in denied.stdout + denied.stderr
    assert str(invalid) not in denied.stdout + denied.stderr


def test_g5_prepare_subprocess_is_offline_and_has_no_operational_writes(tmp_path):
    wrapper = g5_wrapper(tmp_path)
    acquire_path = tmp_path/'acquire.toml'
    terminal_targets = (
        tmp_path/'missing-terminal'/'terminal64.exe',
        tmp_path/'missing-research-data',
        tmp_path/'operations'/'terminal64.exe',
        tmp_path/'operations-data',
        tmp_path/'research',
        tmp_path/'research'/'archive.sqlite',
    )
    references = (
        'G4-ACCEPTANCE-2026', 'G5-HUMAN-REVIEW-2026',
        'POLICY-EXCEPTION-2026', 'PROVISIONING-2026',
    )

    result = command(tmp_path, 'g5-prepare', '--config', wrapper, network_guard=True)

    assert result.returncode == 0, result.stderr
    assert len(result.stdout.splitlines()) == 1
    receipt = json.loads(result.stdout)
    assert receipt['status'] == 'prepared'
    assert receipt['authorization'] == 'not_granted'
    assert {
        'filesystem_existence_and_identity',
        'runtime_terminal_and_data_directory_identity_after_initialize',
        'external_approval_authenticity',
    } == set(receipt['pending_checks'])
    output = result.stdout + result.stderr
    assert 'NETWORK_ACCESS_FORBIDDEN' not in output
    assert 'PROVIDER_IMPORT_FORBIDDEN' not in output
    assert all(reference not in output for reference in references)
    assert all(str(path) not in output for path in terminal_targets)
    assert not any(path.exists() for path in terminal_targets)
    assert acquire_path.exists()


def test_examples_parse_through_strict_schemas_and_dry_run_is_read_only(tmp_path):
    c = api()
    examples = ROOT/'docs/research/examples'
    for name,kind in [('acquire','acquire'),('dataset','dataset'),('run-dst','run'),('run-ict','run')]:
        loaded = c.load_config(examples/f'{name}.toml',kind=kind)
        assert loaded['schema_version'] == 1
    data = c.load_config(examples/'acquire.toml',kind='acquire')
    spec = data['spec']
    assert spec.terminal['exclusive_research_ack'] is False
    assert spec.terminal['policy_exception_reference'] == ''
    cfg = config(tmp_path/'acquire.toml',schema_version=1,root=str(tmp_path/'research'),
                 archive=str(tmp_path/'research/archive.sqlite'),spec=spec)
    result = command(tmp_path,'acquire','--config',cfg,'--allow-mt5','--dry-run','--refresh')
    assert result.returncode == 0, result.stderr
    plan = json.loads(result.stdout)
    assert plan['status'] == 'dry_run' and plan['planned']
    assert 'policy_exception_reference' in plan['pending_approvals']
    assert not (tmp_path/'research').exists()
    denied = command(tmp_path,'acquire','--config',cfg,'--allow-mt5')
    assert denied.returncode == 2 and 'SDK_IMPORT_FORBIDDEN' not in denied.stderr
    assert not (tmp_path/'research').exists()


@pytest.mark.parametrize('change', ['unknown','schema','naive','bool_int','string_int','nested_unknown','missing_mode','clock_missing'])
def test_configs_reject_coercions_and_missing_explicit_modes(tmp_path, change):
    c = api()
    spec, _, _ = frozen_case(tmp_path/'case')
    value = {'schema_version':1,'root':str(tmp_path/'research'),'spec':to_jsonable(spec)}
    if change == 'unknown': value['surprise'] = 1
    if change == 'schema': value['schema_version'] = 2
    if change == 'naive': value['spec']['evaluation']['start'] = '2026-01-01T00:00:00'
    if change == 'bool_int': value['spec']['workers'] = True
    if change == 'string_int': value['spec']['memory_budget_mb'] = '512'
    if change == 'nested_unknown': value['spec']['protocol']['typo'] = 3
    if change == 'missing_mode': value['spec'].pop('cost_mode')
    if change == 'clock_missing':
        value['spec']['strategy_id'] = 'ict'
        value['spec']['variants'][0]['parameters'] = {}
    cfg = config(tmp_path/'run.toml',**value)
    with pytest.raises(ResearchError): c.load_config(cfg,kind='run')


def test_aware_dates_convert_to_epochs_and_protected_paths_fail_before_io(tmp_path):
    c = api()
    spec, _, _ = frozen_case(tmp_path/'case')
    value = to_jsonable(spec)
    value['evaluation'] = {'start':'2026-01-05T00:00:00Z','end':'2026-01-06T01:00:00+01:00'}
    cfg = config(tmp_path/'run.toml',schema_version=1,root=str(tmp_path/'research'),spec=value)
    assert c.load_config(cfg,kind='run')['spec'].evaluation.end == 1767657600
    protected = config(tmp_path/'protected.toml',schema_version=1,root=str(ROOT/'services'),spec=spec)
    assert command(tmp_path,'run','--dataset',tmp_path/'absent','--config',protected).returncode == 2
    assert command(tmp_path,'run','--dataset',tmp_path/'absent').returncode == 2
    assert command(tmp_path,'report','--run',tmp_path/'absent','--refresh').returncode == 2


def test_config_preserves_recursive_json_without_accepting_nonfinite_values(tmp_path):
    c = api()
    spec, _, _ = frozen_case(tmp_path/'case')
    value = to_jsonable(spec)
    parameters = {'nested': [{'flags': [True, 3, 'value', {'last': [1.5]}]}]}
    value['variants'][0]['parameters'] = parameters
    cfg = config(tmp_path/'nested.toml',schema_version=1,root=str(tmp_path/'research'),spec=value)
    loaded = c.load_config(cfg,kind='run')
    assert to_jsonable(loaded['spec'].variants[0].parameters) == parameters
    cfg.write_text(cfg.read_text(encoding='utf-8').replace('1.5', 'nan'),encoding='utf-8')
    with pytest.raises(ResearchError): c.load_config(cfg,kind='run')


def test_run_passes_explicit_gross_and_ict_clock_to_execution(tmp_path, monkeypatch):
    c = api()
    from services.research import artifacts
    spec, dataset, _ = frozen_case(tmp_path/'case')
    for mode in ('native_input_parity','historical_verified'):
        value = to_jsonable(replace(spec,cost_mode='gross_only',cost_profile=None,strategy_id='ict'))
        value['variants'][0]['parameters'] = {'clock_mode':mode}
        cfg = config(tmp_path/'run.toml',schema_version=1,root=str(tmp_path/'research'),spec=value)
        observed = []
        def stop(received, actual_dataset, registry, root):
            observed.append((received.cost_mode,received.variants[0].parameters['clock_mode'],actual_dataset.manifest.dataset_id))
            raise ResearchError('stop_before_replay')
        monkeypatch.setattr(artifacts,'execute_run',stop)
        assert c.main(['run','--dataset',str(dataset.path),'--config',str(cfg)]) == 2
        assert observed == [('gross_only',mode,spec.dataset_id)]


def test_unexpected_exception_is_four_without_exception_text(tmp_path, monkeypatch, capsys):
    c = api()
    from services.research import reporting
    def crash(path): raise RuntimeError('do-not-print-credentials')
    monkeypatch.setattr(reporting,'regenerate_report',crash)
    assert c.main(['report','--run',str(tmp_path/'run')]) == 4
    assert 'do-not-print-credentials' not in capsys.readouterr().err


def test_offline_cli_audit_freeze_run_report_and_partial_status_without_mt5(tmp_path):
    api()
    from services.research.datasets import open_dataset
    from .runner_fixture import baseline
    spec, dataset, _ = frozen_case(tmp_path/'case',context_bars=1)
    # The archive fixture is tiny but actual; a native DST run may be empty and
    # statistically inconclusive. It is still technically complete, not code 2.
    selection = dataset.manifest.semantic['spec']
    cfg = config(tmp_path/'dataset.toml',schema_version=1,root=str(tmp_path/'case'),
                 destination=str(tmp_path/'case/frozen-cli'),spec=selection)
    archive = tmp_path/'case/archive.sqlite'
    audit = command(tmp_path,'audit','--archive',archive,'--config',cfg)
    assert audit.returncode == 0, audit.stderr
    freeze = command(tmp_path,'freeze','--archive',archive,'--config',cfg)
    assert freeze.returncode == 0, freeze.stderr
    assert open_dataset(Path(json.loads(freeze.stdout)['path'])).manifest.dataset_id == spec.dataset_id
    value = to_jsonable(replace(spec,strategy_id='dst',code_baseline=baseline()))
    value['variants'][0]['parameters'] = {'dema_length':1,'atr_period':1}
    value['cohorts'] = [{'cohort_id':'empty-native','strategy_id':'dst','variant_id':'v0',
                         'path':'native','series':selection['series'],'causal_filters':{}}]
    cfg = config(tmp_path/'run.toml',schema_version=1,root=str(tmp_path/'results'),spec=value)
    run = command(tmp_path,'run','--dataset',dataset.path,'--config',cfg)
    assert run.returncode == 0, run.stderr
    run_path = Path(json.loads(run.stdout)['path'])
    assert 'inconclusive' in (run_path/'report.md').read_text(encoding='utf-8')
    report = command(tmp_path,'report','--run',run_path)
    assert report.returncode == 0, report.stderr
    value.update(campaign_id='gross-only',cost_mode='gross_only')
    value.pop('cost_profile')
    cfg = config(tmp_path/'gross.toml',schema_version=1,root=str(tmp_path/'results'),spec=value)
    gross = command(tmp_path,'run','--dataset',dataset.path,'--config',cfg)
    assert gross.returncode == 2, gross.stderr
    assert json.loads(gross.stdout)['status'] == 'complete'
    value['campaign_id'] = 'partial'
    value['memory_budget_mb'] = 1
    cfg = config(tmp_path/'partial.toml',schema_version=1,root=str(tmp_path/'results'),spec=value)
    partial = command(tmp_path,'run','--dataset',dataset.path,'--config',cfg)
    assert partial.returncode == 3, partial.stderr
    assert 'PARTIAL' in (Path(json.loads(partial.stdout)['path'])/'report.md').read_text(encoding='utf-8')
