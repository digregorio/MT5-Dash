"""Catch HEAD-only and root-only identities without changing real engines."""
from dataclasses import replace
import importlib
import importlib.util
import json
import os
from pathlib import Path
import py_compile
import subprocess
import sys
import types

import pytest

from services.research.contracts import CodeBaseline, ResearchError, fingerprint


def api():
    assert importlib.util.find_spec('services.research.fingerprints'), 'fingerprint module absent'
    return importlib.import_module('services.research.fingerprints')


@pytest.mark.parametrize('name', [
    'conftest',
    'config', 'services', 'services.storage', 'services.storage.sqlite_store',
    'services.research', 'services.research.contracts',
])
def test_pytest_bootstrap_attests_project_imports_before_collection(name):
    # Root conftest and collection import these before any test body can install
    # attestation. Evidence must come from their original execution, not a reload.
    from services.research import provenance
    import hashlib

    module = importlib.import_module(name)
    expected = hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest()
    assert provenance.source_digest(module) == expected


def project(tmp_path):
    for name,text in {'adapter.py':'import engine\n','engine.py':'if False:\n import helper\n',
                      'helper.py':'VALUE = 1\n'}.items():
        (tmp_path/name).write_text(text,encoding='utf-8')
    return CodeBaseline('same-head',{name:'approved-scope' for name in ('adapter.py','engine.py','helper.py')},(), 'synthetic approved fixture')


def test_transitive_helper_change_invalidates_job_with_same_head(tmp_path):
    f = api()
    base = project(tmp_path)
    first = f.capture_code(base,repository=tmp_path,resources=())
    (tmp_path/'helper.py').write_text('VALUE = 2\n',encoding='utf-8')
    second = f.capture_code(base,repository=tmp_path,resources=())
    assert fingerprint(first) != fingerprint(second)
    assert first.baseline.commit == second.baseline.commit


@pytest.mark.parametrize('where,text',[
    ('engine.py','if False:\n import surprise\n'),
    ('engine.py','import importlib\nimportlib.import_module("surprise")\n'),
    ('engine.py','import pkg.child\n'),
])
def test_unmanifested_local_dependency_blocks_run(tmp_path,where,text):
    f = api()
    base = project(tmp_path)
    (tmp_path/'surprise.py').write_text('x=1',encoding='utf-8')
    (tmp_path/'pkg').mkdir()
    (tmp_path/'pkg/__init__.py').write_text('',encoding='utf-8')
    (tmp_path/'pkg/child.py').write_text('',encoding='utf-8')
    (tmp_path/where).write_text(text,encoding='utf-8')
    with pytest.raises(ResearchError,match='unfingerprinted_dependency'):
        f.capture_code(base,repository=tmp_path,resources=())


def test_code_change_invalidates_checkpoint(tmp_path):
    f = api()
    expected = f.capture_code(project(tmp_path),repository=tmp_path,resources=())
    f.verify_code(expected)
    (tmp_path/'helper.py').write_text('VALUE = 9\n',encoding='utf-8')
    with pytest.raises(ResearchError,match='code_changed_during_run'):
        f.verify_code(expected)


def test_loaded_local_module_is_second_barrier(tmp_path,monkeypatch):
    f = api()
    expected = f.capture_code(project(tmp_path),repository=tmp_path,resources=())
    (tmp_path/'dynamic.py').write_text('x=1',encoding='utf-8')
    module = types.ModuleType('fixture_dynamic')
    module.__file__ = str(tmp_path/'dynamic.py')
    monkeypatch.setitem(sys.modules,'fixture_dynamic',module)
    with pytest.raises(ResearchError,match='code_changed_during_run'):
        f.verify_code(expected)


def test_spawn_main_alias_does_not_bypass_loaded_dependency_barrier(tmp_path,monkeypatch):
    f=api()
    base=project(tmp_path)
    main=types.ModuleType('__main__')
    main.__file__=str(tmp_path/'verification_launcher.py')
    monkeypatch.setitem(sys.modules,'__main__',main)
    monkeypatch.setitem(sys.modules,'__mp_main__',main)
    f.capture_code(base,repository=tmp_path,resources=())
    # Only the actual entrypoint alias is exempt, not any module with that name.
    other=types.ModuleType('__mp_main__')
    other.__file__=str(tmp_path/'undeclared.py')
    monkeypatch.setitem(sys.modules,'__mp_main__',other)
    with pytest.raises(ResearchError,match='unfingerprinted_dependency'):
        f.capture_code(base,repository=tmp_path,resources=())


def test_absolute_root_does_not_change_identity(tmp_path):
    f = api()
    a,b = tmp_path/'a', tmp_path/'b'
    a.mkdir(); b.mkdir()
    ca = f.capture_code(project(a),repository=a,resources=())
    cb = f.capture_code(project(b),repository=b,resources=())
    assert fingerprint(ca) == fingerprint(cb)
    assert str(tmp_path) not in str(ca)


def test_declared_resource_and_runtime_versions_invalidate(tmp_path,monkeypatch):
    f = api()
    baseline = project(tmp_path)
    p = tmp_path/'calendar.json'
    p.write_text('{}',encoding='utf-8')
    a = f.capture_code(baseline,repository=tmp_path,resources=(p,))
    p.write_text('{"revision":2}',encoding='utf-8')
    b = f.capture_code(baseline,repository=tmp_path,resources=(p,))
    assert fingerprint(a) != fingerprint(b)
    assert a.python_version and a.dependencies
    assert any(k.startswith('tzdata:') for k in a.resources)


def test_literal_resource_requires_declaration(tmp_path):
    f = api()
    baseline = project(tmp_path)
    (tmp_path/'adapter.py').write_text('from pathlib import Path\nx = Path("calendar.json").read_text()\n',encoding='utf-8')
    p = tmp_path/'calendar.json'
    p.write_text('{}',encoding='utf-8')
    with pytest.raises(ResearchError,match='unfingerprinted_dependency'):
        f.capture_code(baseline,repository=tmp_path,resources=())
    f.capture_code(baseline,repository=tmp_path,resources=(p,))


@pytest.mark.parametrize("bad", ["../escape.py", "C:/secret.py", ".env"])
def test_source_manifest_does_not_read_secret_or_escaping_paths(tmp_path,bad):
    f = api()
    with pytest.raises(ResearchError,match='unsafe_code_path'):
        f.capture_code(CodeBaseline('x',{bad:'x'},(),'test'),repository=tmp_path,resources=())


def test_run_and_job_identity_semantics(tmp_path):
    from services.research.contracts import (
        RunSpec, VariantSpec, TimeRange, EvaluationProtocol, InstrumentKey,
    )
    f = api()
    base = project(tmp_path)
    code = f.capture_code(base,repository=tmp_path,resources=())
    spec = RunSpec(campaign_id='synthetic',dataset_id='data',strategy_id='fixture',
        variants=(VariantSpec('a',{'x':1,'y':2}),),evaluation=TimeRange(1,100),
        cost_mode='gross_only',cost_profile=None,cohorts=(),
        protocol=EvaluationProtocol(TimeRange(1,50),TimeRange(50,100),0,()),
        memory_budget_mb=100,code_baseline=base)
    identity = f.run_fingerprint(spec,code)
    assert f.run_fingerprint(replace(spec,workers=2,memory_budget_mb=999),code) == identity
    assert f.run_fingerprint(replace(spec,variants=(VariantSpec('a',{'y':2,'x':1}),)),code) == identity
    for changed in (replace(spec,cost_mode='net_scenarios'),replace(spec,seed=3),
                    replace(spec,protocol=replace(spec.protocol,cost_regime_policy='different')),
                    replace(spec,variants=(VariantSpec('a',{'clock_mode':'historical_verified'}),))):
        assert f.run_fingerprint(changed,code) != identity
    assert f.job_fingerprint(spec,code,instrument=InstrumentKey('A','TEST')) != f.job_fingerprint(spec,code,instrument=InstrumentKey('B','TEST'))
    assert f.run_fingerprint(spec,replace(code,python_version='different')) != identity
    assert f.run_fingerprint(spec,replace(code,dependencies={'tzdata':'different'})) != identity


def test_explicit_public_env_example_is_not_a_secret_file(tmp_path):
    f = api()
    base = project(tmp_path)
    example = tmp_path/'.env.example'
    example.write_text('EXAMPLE_ONLY=\n',encoding='utf-8')
    (tmp_path/'adapter.py').write_text('open(".env.example")\n',encoding='utf-8')
    code = f.capture_code(base,repository=tmp_path,resources=(example,))
    assert '.env.example' in code.resources


def test_duplicate_imports_do_not_repeat_filesystem_resolution(tmp_path,monkeypatch):
    f=api()
    base=project(tmp_path)
    (tmp_path/'adapter.py').write_text('import engine\n'*50,encoding='utf-8')
    calls=[]
    real=Path.is_file
    def counted(path,*args,**kwargs):
        if path.is_relative_to(tmp_path) and path.suffix=='.py':
            calls.append(path)
        return real(path,*args,**kwargs)
    monkeypatch.setattr(Path,'is_file',counted)
    f.capture_code(base,repository=tmp_path,resources=())
    assert len(calls)<30


def test_new_local_shadow_is_checked_again_at_verification(tmp_path):
    f=api()
    base=project(tmp_path)
    (tmp_path/'engine.py').write_text('import newly_local\n',encoding='utf-8')
    code=f.capture_code(base,repository=tmp_path,resources=())
    (tmp_path/'newly_local.py').write_text('x=1\n',encoding='utf-8')
    with pytest.raises(ResearchError,match='code_changed_during_run'):
        f.verify_code(code)


@pytest.mark.parametrize('expression',[
    'RESOURCE',
    'Path(__file__).with_name("weights.json")',
    'Path(__file__).parent / "weights.json"',
    'Path(__file__).parent.joinpath("weights.json")',
])
def test_named_and_computed_resources_require_hashes(tmp_path,expression):
    f=api()
    base=project(tmp_path)
    (tmp_path/'adapter.py').write_text('from pathlib import Path\n'
        'RESOURCE = Path(__file__).with_name("weights.json")\n'
        f'def value():\n return ({expression}).read_text()\n',encoding='utf-8')
    resource=tmp_path/'weights.json'
    resource.write_text('one',encoding='utf-8')
    with pytest.raises(ResearchError,match='unfingerprinted_dependency'):
        f.capture_code(base,repository=tmp_path)
    code=f.capture_code(base,repository=tmp_path,resources=('weights.json',))
    resource.write_text('two',encoding='utf-8')
    with pytest.raises(ResearchError,match='code_changed_during_run'):
        f.verify_code(code)
    assert fingerprint(code)!=fingerprint(f.capture_code(base,repository=tmp_path,resources=('weights.json',)))


def test_dynamic_strategy_read_is_fail_closed_but_declared_read_works(tmp_path):
    f=api()
    base=project(tmp_path)
    resource=tmp_path/'weights.json'
    resource.write_text('one',encoding='utf-8')
    code=f.capture_code(base,repository=tmp_path)
    assert hasattr(f,'resource_guard'), 'unresolved resource reads need an execution barrier'
    with pytest.raises(ResearchError,match='unfingerprinted_dependency'):
        with f.resource_guard(code):
            resource.read_text(encoding='utf-8')
    code=f.capture_code(base,repository=tmp_path,resources=('weights.json',))
    with f.resource_guard(code):
        assert resource.read_text(encoding='utf-8')=='one'
    # Legitimate caller dataset/checkpoint I/O is not within this pure boundary.
    (tmp_path/'checkpoint.json').write_text('{}',encoding='utf-8')


def load_helper(path,name,monkeypatch):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules,name,module)
    spec.loader.exec_module(module)
    return module


def test_imported_before_edit_is_rejected_while_fresh_source_is_verifiable(tmp_path,monkeypatch):
    f=api()
    base=project(tmp_path)
    helper=tmp_path/'helper.py'
    helper.write_text('VERSION = 1\n',encoding='utf-8')
    loaded=load_helper(helper,'attested_helper',monkeypatch)
    helper.write_text('VERSION = 222\n',encoding='utf-8')
    assert loaded.VERSION==1
    with pytest.raises(ResearchError,match='stale_implementation|unverifiable_implementation'):
        f.capture_code(base,repository=tmp_path)
    # A real fresh interpreter must not inherit the parent's old module.
    script='''
import importlib.util, json, sys
from services.research.contracts import CodeBaseline, fingerprint
from services.research.fingerprints import capture_code, verify_implementation
from pathlib import Path
root=Path(sys.argv[1])
spec=importlib.util.spec_from_file_location('fresh_helper',root/'helper.py')
module=importlib.util.module_from_spec(spec)
sys.modules[spec.name]=module
spec.loader.exec_module(module)
code=capture_code(CodeBaseline('same-head',{n:'approved-scope' for n in ('adapter.py','engine.py','helper.py')},(),'fixture'),repository=root)
verify_implementation(code,(root/'helper.py',))
print(json.dumps({'version':module.VERSION,'identity':fingerprint(code)}))
'''
    fresh=subprocess.run([sys.executable,'-B','-c',script,str(tmp_path)],text=True,capture_output=True,check=True)
    assert json.loads(fresh.stdout)['version']==222


def test_preloaded_module_without_import_evidence_is_rejected(tmp_path):
    project(tmp_path)
    script='''
import importlib.util,sys
from pathlib import Path
root=Path(sys.argv[1])
spec=importlib.util.spec_from_file_location('preloaded_helper',root/'helper.py')
module=importlib.util.module_from_spec(spec)
sys.modules[spec.name]=module
spec.loader.exec_module(module)
from services.research.contracts import CodeBaseline,ResearchError
from services.research.fingerprints import capture_code
try:
 capture_code(CodeBaseline('x',{n:'approved' for n in ('adapter.py','engine.py','helper.py')},(),'fixture'),repository=root)
except ResearchError as exc:
 print(exc.code)
else:
 print('ACCEPTED_UNVERIFIED')
'''
    # This negative case must start WITHOUT a test-suite sitecustomize attestor:
    # the helper intentionally loads before research installs source provenance.
    env=dict(os.environ,PYTHONPATH=str(Path(__file__).resolve().parents[2]))
    result=subprocess.run([sys.executable,'-B','-c',script,str(tmp_path)],text=True,capture_output=True,check=True,env=env)
    assert result.stdout.strip()=='unverifiable_implementation'


def test_install_does_not_attest_active_caller_after_comment_change(tmp_path):
    root=Path(__file__).resolve().parents[2]
    script='''
import importlib.util,sys,types
from pathlib import Path
project=Path(sys.argv[2])
name='services.research.provenance'
spec=importlib.util.spec_from_file_location(name,project/'services/research/provenance.py')
provenance=importlib.util.module_from_spec(spec)
sys.modules[name]=provenance
spec.loader.exec_module(provenance)
path=Path(sys.argv[1])/'caller.py'
source='import sys\\nsys.modules[__name__].provenance.install()\\nVALUE=1\\n'
path.write_text(source,encoding='utf-8')
code=compile(source,str(path),'exec',dont_inherit=True,optimize=sys.flags.optimize)
path.write_text(source+'# changed after compilation\\n',encoding='utf-8')
caller=types.ModuleType('active_caller')
caller.__file__=str(path)
caller.provenance=provenance
sys.modules[caller.__name__]=caller
exec(code,caller.__dict__)
print('attested' if provenance.source_digest(caller) is not None else 'unattested')
'''
    result=subprocess.run([sys.executable,'-B','-c',script,str(tmp_path),str(root)],
                          text=True,capture_output=True,check=True)
    assert result.stdout.strip()=='unattested'


def test_timestamp_valid_but_stale_bytecode_cannot_be_attested(tmp_path,monkeypatch):
    f=api()
    base=project(tmp_path)
    helper=tmp_path/'helper.py'
    helper.write_text('VERSION = 1\n',encoding='utf-8')
    stamp=helper.stat()
    py_compile.compile(str(helper),doraise=True)
    helper.write_text('VERSION = 2\n',encoding='utf-8')
    os.utime(helper,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
    loaded=load_helper(helper,'stale_bytecode_helper',monkeypatch)
    assert loaded.VERSION==1, 'exercise the real timestamp-valid stale pyc path'
    with pytest.raises(ResearchError,match='stale_implementation|unverifiable_implementation'):
        f.capture_code(base,repository=tmp_path)


def test_rewritten_code_without_source_attestation_is_not_silently_accepted(tmp_path,monkeypatch,pytestconfig):
    from _pytest.assertion.rewrite import _rewrite_test
    f=api()
    base=project(tmp_path)
    helper=tmp_path/'helper.py'
    helper.write_text('VERSION = 1\nassert VERSION == 1\n',encoding='utf-8')
    _,rewritten=_rewrite_test(helper,pytestconfig)
    module=types.ModuleType('rewritten_helper')
    module.__file__=str(helper)
    monkeypatch.setitem(sys.modules,module.__name__,module)
    exec(rewritten,module.__dict__)
    with pytest.raises(ResearchError,match='unverifiable_implementation'):
        f.capture_code(base,repository=tmp_path)
