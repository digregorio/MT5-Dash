"""Catch HEAD-only and root-only identities without changing real engines."""
from dataclasses import replace
import importlib
import importlib.util
from pathlib import Path
import sys
import types

import pytest

from services.research.contracts import CodeBaseline, ResearchError, fingerprint


def api():
    assert importlib.util.find_spec('services.research.fingerprints'), 'fingerprint module absent'
    return importlib.import_module('services.research.fingerprints')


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
