"""Reports expose complete quality denominators and regenerate without replay."""
from dataclasses import replace
import importlib
import importlib.util
import shutil

import pytest

from services.research.contracts import CohortSpec, ResearchError
from .runner_fixture import frozen_case


def api():
    assert importlib.util.find_spec('services.research.reporting'), 'reporting absent'
    return importlib.import_module('services.research.reporting')


def test_report_is_regenerated_without_replay_or_mt5(tmp_path, monkeypatch):
    r = api()
    from services.research import artifacts as a
    spec, dataset, reg = frozen_case(tmp_path/'case')
    paths = a.execute_run(spec, dataset, reg, tmp_path/'results')
    text = (paths.root/'report.md').read_bytes()
    shutil.rmtree(dataset.path)
    (paths.root/'report.md').unlink()
    def blocked(*args, **kwargs):
        pytest.fail('regeneration must not access dataset/replay/MT5')
    monkeypatch.setattr(a, 'run_research', blocked)
    assert r.regenerate_report(paths.root).read_bytes() == text
    (paths.root/'metrics.json').write_text('{}', encoding='utf-8')
    with pytest.raises(ResearchError, match='artifact_hash_mismatch'):
        r.regenerate_report(paths.root)


def test_report_preserves_quality_for_failed_empty_jobs(tmp_path):
    api()
    from services.research.artifacts import execute_run
    spec, dataset, reg = frozen_case(tmp_path/'case', symbols=('GOLD','SILVER'))
    keys = spec.protocol.primary_series
    cohorts = tuple(CohortSpec(k.broker_symbol, 'fixture','v0','main',(k,),{}) for k in keys)
    paths = execute_run(replace(spec, cohorts=cohorts, memory_budget_mb=1), dataset, reg, tmp_path/'results')
    text = (paths.root/'report.md').read_text(encoding='utf-8')
    for expected in ('PARTIAL','GOLD','SILVER','memory_budget_exceeded','inconclusive','denominators',
                     'entry_locked','coverage','context','tail','not_claimed','survival','funded portfolio'):
        assert expected in text


def test_report_keeps_all_variants_and_scenarios_not_only_best(tmp_path):
    api()
    from services.research.artifacts import execute_run
    spec, dataset, reg = frozen_case(tmp_path/'case', variants=2)
    paths = execute_run(spec, dataset, reg, tmp_path/'results')
    text = (paths.root/'report.md').read_text(encoding='utf-8')
    for expected in ('v0','v1','baseline','stress','gross','net','entry_utc','resamples','code_baseline','source_manifest'):
        assert expected in text
