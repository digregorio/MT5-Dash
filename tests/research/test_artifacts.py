"""Publication must not hide attempts, reuse corrupt jobs or overwrite a winner."""
from dataclasses import replace
import importlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from services.research.contracts import CohortSpec, ResearchError, VariantSpec, fingerprint
from services.research.fingerprints import capture_code, run_fingerprint
from .runner_fixture import frozen_case, registry
from .test_extension_contract import FixtureAdapter
from .test_fingerprints import project


def api():
    assert importlib.util.find_spec('services.research.artifacts'), 'artifact persistence absent'
    return importlib.import_module('services.research.artifacts')


def test_run_identity_covers_clock_cost_mode_and_source_manifest(tmp_path):
    api()
    spec, _, _ = frozen_case(tmp_path/'case')
    a, b = tmp_path/'a', tmp_path/'b'
    a.mkdir(); b.mkdir()
    base = project(a)
    code = capture_code(base, repository=a)
    other = capture_code(project(b), repository=b)
    assert code == other
    first = run_fingerprint(spec, code)
    assert first == run_fingerprint(replace(spec, workers=2, memory_budget_mb=99), other)
    (a/'helper.py').write_text('VALUE=3\n', encoding='utf-8')
    dirty = capture_code(base, repository=a)
    assert dirty.baseline.commit == code.baseline.commit
    assert first != run_fingerprint(spec, dirty)
    for changed in (replace(spec, cost_mode='gross_only'),
                    replace(spec, cost_profile=replace(spec.cost_profile, version='revised')),
                    replace(spec, protocol=replace(spec.protocol, embargo_seconds=1)),
                    replace(spec, variants=(VariantSpec('v0', {'clock_mode':'historical_verified'}),))):
        assert first != run_fingerprint(changed, code)


def test_completed_run_is_hash_checked_and_reused_without_replay(tmp_path, monkeypatch):
    a = api()
    spec, dataset, reg = frozen_case(tmp_path/'case')
    paths = a.execute_run(spec, dataset, reg, tmp_path/'results')
    before = {p.name:p.read_bytes() for p in paths.root.iterdir()}
    def forbidden(*args, **kwargs):
        pytest.fail('a verified completed run must not replay')
    monkeypatch.setattr(a, 'run_research', forbidden)
    assert a.execute_run(spec, dataset, reg, tmp_path/'results') == paths
    assert before == {p.name:p.read_bytes() for p in paths.root.iterdir()}
    assert {'run.json','trades.jsonl','metrics.json','evaluation.json','diagnostics.json','report.md','manifest.json'} == set(before)
    text = b'\n'.join(before.values()).decode()
    assert 'source_time_raw' not in text and 'tick_volume' not in text
    assert 'entry_locked' in text and str(dataset.path) not in text
    (paths.root/'trades.jsonl').write_text('corrupted\n', encoding='utf-8')
    with pytest.raises(ResearchError, match='artifact_hash_mismatch'):
        a.execute_run(spec, dataset, reg, tmp_path/'results')


def test_campaign_is_immutable_and_failed_attempt_precedes_replay(tmp_path, monkeypatch):
    a = api()
    spec, dataset, reg = frozen_case(tmp_path/'case', variants=2)
    root = tmp_path/'results'
    def crash(*args, **kwargs):
        state = a.read_campaign(root, spec.campaign_id)
        assert state['attempts'][-1]['status'] == 'started'
        assert state['protocol']['variants'][1]['variant_id'] == 'v1'
        raise RuntimeError('secret exception must not persist')
    monkeypatch.setattr(a, 'run_research', crash)
    with pytest.raises(RuntimeError):
        a.execute_run(spec, dataset, reg, root)
    state = a.read_campaign(root, spec.campaign_id)
    assert state['attempts'][0]['status'] == 'failed'
    assert 'secret exception' not in json.dumps(state)
    changed = replace(spec, variants=(VariantSpec('best-only', {}),))
    with pytest.raises(ResearchError, match='campaign_protocol_changed'):
        a.execute_run(changed, dataset, reg, root)
    assert len(a.read_campaign(root, spec.campaign_id)['attempts']) == 1


def test_reused_period_lists_previous_campaign_references(tmp_path):
    a = api()
    spec, dataset, reg = frozen_case(tmp_path/'case')
    a.execute_run(spec, dataset, reg, tmp_path/'results')
    later = replace(spec, campaign_id='another', previous_campaigns=(spec.campaign_id, 'declared-external'))
    paths = a.execute_run(later, dataset, reg, tmp_path/'results')
    text = (paths.root/'report.md').read_text(encoding='utf-8')
    assert 'declared-external' in text and spec.campaign_id in text
    assert a.read_campaign(tmp_path/'results', 'another')['prior_period_campaigns'] == [spec.campaign_id]


def test_crash_before_rename_leaves_checkpoint_but_no_complete_run(tmp_path, monkeypatch):
    a = api()
    spec, dataset, reg = frozen_case(tmp_path/'case')
    root = tmp_path/'results'
    rename = a._rename_without_overwrite
    def crash(source, dest):
        if dest.parent.name == 'runs':
            assert source.parent == dest.parent
            assert (source/'manifest.json').is_file()
            raise OSError('simulated interruption')
        return rename(source, dest)
    monkeypatch.setattr(a, '_rename_without_overwrite', crash)
    with pytest.raises(OSError):
        a.execute_run(spec, dataset, reg, root)
    assert not list((root/'runs').glob('[!.]*'))
    assert list((root/'checkpoints').glob('*.json'))
    monkeypatch.setattr(a, '_rename_without_overwrite', rename)
    def no_replay(self, data, config):
        pytest.fail('completed job was not resumed')
    monkeypatch.setattr(FixtureAdapter, 'run', no_replay)
    paths = a.execute_run(spec, dataset, reg, root)
    assert (paths.root/'report.md').is_file()
    assert [x['status'] for x in a.read_campaign(root, spec.campaign_id)['attempts']] == ['failed','complete']


def test_checkpoint_tampering_and_incomplete_results_fail_closed(tmp_path):
    a = api()
    from services.research.runner import run_research
    spec, dataset, reg = frozen_case(tmp_path/'case')
    store = a.FileCheckpointStore(tmp_path/'checkpoints')
    job = run_research(spec, dataset, reg).jobs[0]
    store.save(job.fingerprint, job)
    assert store.load(job.fingerprint) == job
    with pytest.raises(ResearchError, match='incomplete_checkpoint'):
        store.save(job.fingerprint, replace(job, status='error'))
    file = tmp_path/'checkpoints'/f'{job.fingerprint}.json'
    file.write_text('{}', encoding='utf-8')
    with pytest.raises(ResearchError, match='checkpoint_hash_mismatch'):
        store.load(job.fingerprint)


@pytest.mark.parametrize('identifier', ['../escape','CON','name:stream','trailing.','x/y'])
def test_campaign_paths_reject_traversal_and_windows_aliases(tmp_path, identifier):
    a = api()
    spec, dataset, reg = frozen_case(tmp_path/'case')
    with pytest.raises(ResearchError, match='unsafe_path'):
        a.execute_run(replace(spec, campaign_id=identifier), dataset, reg, tmp_path/'results')
    assert not (tmp_path/'results').exists()


def test_sensitive_config_is_rejected_before_any_attempt_is_written(tmp_path):
    a = api()
    spec, dataset, reg = frozen_case(tmp_path/'case', parameters={'password':'do-not-save'})
    with pytest.raises(ResearchError, match='sensitive_artifact'):
        a.execute_run(spec, dataset, reg, tmp_path/'results')
    assert not (tmp_path/'results').exists()


@pytest.mark.parametrize('relative', [
    'ops.sqlite.', 'ops.sqlite ', 'ops.sqlite:review', '.env:review',
    'ordinary.', 'ordinary ', 'ordinary:review', 'parent./child',
    'parent /child', 'parent:review/child', 'ops.sqlite-wal./child',
])
def test_research_path_rejects_windows_alias_components(tmp_path, relative):
    # Missing alias normalization must not turn an explicit research write into
    # a protected-file/stream write, even when the unsafe component is a parent.
    with pytest.raises(ResearchError, match='unsafe_path'):
        api().research_path(tmp_path/relative)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('suffix', ['.', ' ', ':review'])
def test_atomic_rejects_protected_alias_before_touching_sentinel(tmp_path, suffix):
    sentinel = tmp_path/'ops.sqlite'
    sentinel.write_bytes(b'fixture operational sentinel')
    with pytest.raises(ResearchError, match='unsafe_path'):
        api()._atomic(tmp_path/('ops.sqlite'+suffix), b'forbidden replacement')
    assert sentinel.read_bytes() == b'fixture operational sentinel'
    assert [p.name for p in tmp_path.iterdir()] == ['ops.sqlite']


def test_research_path_allows_real_drive_and_ordinary_components(tmp_path):
    assert api().research_path(tmp_path/'ordinary'/'result.json') == (tmp_path/'ordinary'/'result.json').resolve()


@pytest.mark.skipif(os.name != 'nt', reason='extended drive resolution is Windows-specific')
def test_research_path_handles_extended_drive_returned_by_resolve(tmp_path, monkeypatch):
    target = tmp_path/'results'/'campaigns'/'.catalog.lock'
    extended = Path('\\\\?\\' + str(target))
    original = Path.resolve
    calls = []

    def resolve(path, *args, **kwargs):
        if path == target:
            calls.append(path)
            return extended
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'resolve', resolve)

    assert api().research_path(target) == target
    assert calls == [target]


@pytest.mark.skipif(os.name != 'nt', reason='extended drive resolution is Windows-specific')
@pytest.mark.parametrize('extend_resolved_target', [False, True])
def test_research_path_extended_repository_preserves_write_boundary(
        tmp_path, monkeypatch, extend_resolved_target):
    module = api()
    repository = tmp_path/'repo'
    forbidden = repository/'services'/'research'/'runner.py'
    allowed = repository/'data'/'research'/'results'
    monkeypatch.setattr(module, '_REPOSITORY', Path('\\\\?\\' + str(repository)))
    if extend_resolved_target:
        original = Path.resolve

        def resolve(path, *args, **kwargs):
            if path in (forbidden, allowed):
                return Path('\\\\?\\' + str(path))
            return original(path, *args, **kwargs)

        monkeypatch.setattr(Path, 'resolve', resolve)

    with pytest.raises(ResearchError, match='unsafe_path'):
        module.research_path(forbidden)
    assert module.research_path(allowed) == allowed


@pytest.mark.skipif(os.name != 'nt', reason='extended drive resolution is Windows-specific')
@pytest.mark.parametrize('leaf', ['ops.sqlite', 'ordinary:review', 'trailing.'])
def test_extended_drive_resolution_keeps_hostile_components_rejected(tmp_path, monkeypatch, leaf):
    target = tmp_path/'results'/'ordinary'
    extended = Path('\\\\?\\' + str(tmp_path/'results'/leaf))
    original = Path.resolve
    calls = []

    def resolve(path, *args, **kwargs):
        if path == target:
            calls.append(path)
            return extended
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'resolve', resolve)

    with pytest.raises(ResearchError, match='unsafe_path'):
        api().research_path(target)
    assert calls == [target]


@pytest.mark.skipif(os.name != 'nt', reason='extended UNC resolution is Windows-specific')
def test_extended_unc_resolution_is_preserved_without_drive_strip(tmp_path, monkeypatch):
    target = tmp_path/'results'/'ordinary'
    extended = Path('//?/UNC/server/share/results/ordinary')
    original = Path.resolve
    calls = []

    def resolve(path, *args, **kwargs):
        if path == target:
            calls.append(path)
            return extended
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'resolve', resolve)

    assert api().research_path(target) == extended
    assert calls == [target]


@pytest.mark.parametrize('key', [
    'terminalPassword', 'terminal.password', 'apiToken', 'APIToken',
    'apiTOKEN', 'api/token', 'api token', 'api:token', 'nested-password',
])
def test_sensitive_key_spellings_are_rejected_in_nested_artifacts(key):
    with pytest.raises(ResearchError, match='sensitive_artifact'):
        api()._safe({'variants':[{'parameters':{key:'DUMMY-NOT-A-CREDENTIAL'}}]})


def test_safe_keeps_source_path_checksums_without_exempting_credential_values():
    manifest = {'source_manifest':{'scripts/html-token-validator.py':'a'*64}}
    assert api()._safe(manifest) == manifest
    with pytest.raises(ResearchError, match='sensitive_artifact'):
        api()._safe({'source_manifest':{'scripts/api-token.py':'DUMMY-NOT-A-CREDENTIAL'}})


@pytest.mark.parametrize('key', ['terminalPassword', 'terminal.password', 'apiToken'])
def test_campaign_begin_rejects_sensitive_protocol_without_artifacts(tmp_path, key):
    spec, _, _ = frozen_case(tmp_path/'case', parameters={key:'DUMMY-NOT-A-CREDENTIAL'})
    root = tmp_path/'results'
    with pytest.raises(ResearchError, match='sensitive_artifact'):
        api()._begin(root, spec, 'a'*64)
    assert not root.exists()


@pytest.mark.parametrize('parameters,error', [
    ({'terminalPassword':'DUMMY-NOT-A-CREDENTIAL'}, 'sensitive_artifact'),
    ({'terminal.password':'DUMMY-NOT-A-CREDENTIAL'}, 'sensitive_artifact'),
    ({'apiToken':'DUMMY-NOT-A-CREDENTIAL'}, 'sensitive_artifact'),
    ({'unrecognized_parameter':17}, 'unknown_fields'),
    ({'dema_length':0}, 'invalid_config'),
])
def test_invalid_native_parameters_leave_no_campaign_or_artifacts(tmp_path, parameters, error):
    from services.research.registry import default_registry
    spec, dataset, _ = frozen_case(tmp_path/'case', parameters=parameters)
    spec = replace(spec, strategy_id='dst')
    root = tmp_path/'results'
    with pytest.raises(ResearchError, match=error):
        api().execute_run(spec, dataset, default_registry(), root)
    assert not root.exists()


def test_partial_has_no_publishable_trade_or_metric_files(tmp_path):
    a = api()
    spec, dataset, reg = frozen_case(tmp_path/'case')
    paths = a.execute_run(replace(spec, memory_budget_mb=1), dataset, reg, tmp_path/'results')
    assert set(p.name for p in paths.root.iterdir()) == {'run.json','diagnostics.json','report.md','manifest.json'}
    data = a.read_bundle(paths.root)
    assert data['run'].status == 'partial'
    assert len(data['run'].quality.jobs) == 1
    assert not data['run'].jobs
    assert 'PARTIAL' in (paths.root/'report.md').read_text(encoding='utf-8')


def test_two_processes_publish_one_verified_result(tmp_path):
    api()
    spec, dataset, _ = frozen_case(tmp_path/'case')
    from services.research.contracts import canonical_json
    config = tmp_path/'spec.json'
    config.write_text(canonical_json(spec), encoding='utf-8')
    script = '''
import importlib.util,json,sys
from pathlib import Path
root = Path(sys.argv[4])
name = 'services.research.provenance'
module = sys.modules.get(name)
if module is None:
    source = importlib.util.spec_from_file_location(name,root/'services/research/provenance.py')
    module = importlib.util.module_from_spec(source)
    sys.modules[name] = module
    source.loader.exec_module(module)
module.install()
from services.research.artifacts import execute_run
from services.research.contracts import RunSpec,from_dict
from services.research.datasets import open_dataset
from tests.research.runner_fixture import registry
p=execute_run(from_dict(RunSpec,json.loads(Path(sys.argv[1]).read_text())),open_dataset(Path(sys.argv[2])),registry(),Path(sys.argv[3]))
print(p.root)
'''
    args = [sys.executable,'-B','-c',script,str(config),str(dataset.path),str(tmp_path/'results'),str(Path(__file__).resolve().parents[2])]
    processes = [subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(2)]
    # execute_run recaptures the full baseline repeatedly per child; on a
    # loaded host each child takes ~300s (diagnosed 2026-12-13), above the old 90s.
    results = [p.communicate(timeout=600) for p in processes]
    assert [p.returncode for p in processes] == [0,0], results
    assert results[0][0] == results[1][0]
    assert len(list((tmp_path/'results'/'runs').glob('[!.]*'))) == 1
