from pathlib import Path
import importlib
import importlib.util

import pytest

from services.research.contracts import AdapterResult, DataRequirements, ResearchError


class FixtureAdapter:
    strategy_id = 'fixture'
    version = '1'

    def requirements(self,config):
        return DataRequirements(('M15',),(),{'M15':0},0,0,('main',))

    def implementation_files(self):
        return (Path(__file__).resolve(),)

    def run(self,data,config):
        from dataclasses import replace
        from .cost_fixture import trade
        from services.research.contracts import fingerprint
        if config.get('raise_memory'):
            raise MemoryError('synthetic capturable memory error')
        if data.symbol == config.get('fail_symbol'):
            raise ResearchError('fixture_job_failure')
        if config.get('no_trades'):
            return AdapterResult((),{}, {},())
        key = data.series['M15'].key
        record = trade(series=key,record_id=fingerprint([key,data.variant_id,'main']),
            opportunity_id=fingerprint([key,'opportunity']),variant_id=data.variant_id,
            gross_r=1,exit=101)
        return AdapterResult((record,),{'fixture':'known 1R'}, {'replays':1},())


def registry():
    assert importlib.util.find_spec('services.research.registry'), 'registry absent'
    return importlib.import_module('services.research.registry')


def test_new_strategy_needs_no_core_changes():
    reg = registry().default_registry()
    reg.register('fixture',FixtureAdapter)
    assert reg.create('fixture').strategy_id == 'fixture'
    assert reg.create('ict').strategy_id == 'ict'
    assert reg.create('dst').strategy_id == 'dst'
    with pytest.raises(ResearchError,match='unknown_strategy'):
        reg.create('invented')


def test_registry_refuses_duplicate_and_identity_mismatch():
    reg = registry().AdapterRegistry()
    reg.register('fixture',FixtureAdapter)
    with pytest.raises(ResearchError,match='duplicate_strategy'):
        reg.register('fixture',FixtureAdapter)
    reg.register('wrong',FixtureAdapter)
    with pytest.raises(ResearchError,match='adapter_identity_mismatch'):
        reg.create('wrong')
