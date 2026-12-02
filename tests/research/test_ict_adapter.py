"""Real, nonempty native replay parity; no operational worker fixtures."""
from dataclasses import replace
import importlib
import importlib.util

import pytest

from services.research.clock import ICTClockPolicy
from services.research.contracts import OffsetPeriod, ResearchError, to_jsonable
from .ict_fixture import ict_input, ict_config


def adapter():
    assert importlib.util.find_spec('services.research.adapters.ict'), 'ICT adapter is absent'
    return importlib.import_module('services.research.adapters.ict').ICTAdapter()


def native_replay(data, config):
    from services.ict import backfill, engine
    series = data.series['M15']
    policy = ICTClockPolicy(series.clock, config.get('clock_mode', 'native_input_parity'), calendar=series.calendar)
    rows = [dict(time=policy.to_engine(b.open_time_utc).isoformat(), open=b.open, high=b.high,
                 low=b.low, close=b.close, volume=b.tick_volume) for b in series.bars]
    return backfill.replay_symbol(data.symbol, {'M15': rows}, [], canonical=data.aliases['TEST'],
        timeframes=['M15'], htf='M15', window=config['window'], engine_config=engine._cfg(config.get('engine_config')),
        min_score=config['min_score'], min_rr_confirmed=config.get('min_rr_confirmed', 1.0),
        offset_for=policy.offset_for_engine, include_context=config['include_context'])


def test_ict_native_fields_match_same_input(ict_input, ict_config):
    subject = adapter()
    expected = native_replay(ict_input, ict_config)
    assert expected['ideas'], 'parity must not be vacuous'
    result = subject.run(ict_input, ict_config)
    actual = to_jsonable(result.diagnostics['native'])
    assert actual == {k: v for k, v in expected.items() if k != 'seconds'}
    assert result.clock_assessment.native_parity == 'pass'
    assert result.clock_assessment.historical_fidelity == 'unverified'
    assert result.clock_assessment.operational_parity == 'not_claimed'
    assert {i['canonical_symbol'] for i in actual['ideas']} == {'EXPLICIT-CANONICAL'}


def test_ict_defaults_freeze_complete_native_configuration():
    from services.ict import engine
    result = adapter().resolve_config({})
    assert result['timeframes'] == ('H4', 'H1', 'M15')
    assert (result['htf'], result['window'], result['min_score'], result['min_rr_confirmed'],
            result['include_context'], result['clock_mode']) == ('H4', 400, 55, 1.0, True, 'native_input_parity')
    assert to_jsonable(result['engine_config']) == engine.DEFAULT_CONFIG
    result['engine_config']['weights']['bias_aligned'] = 999
    assert adapter().resolve_config({})['engine_config']['weights']['bias_aligned'] == 25


@pytest.mark.parametrize('config', [{'unexpected': 1}, {'window': True}, {'clock_mode': 'auto'},
    {'timeframes': ['M1']}, {'engine_config': {'unknown': 1}}, {'min_rr_confirmed': float('nan')}])
def test_ict_bad_configuration_is_not_silently_replaced(config):
    with pytest.raises(ResearchError):
        adapter().resolve_config(config)


def test_ict_consumed_clock_domain_is_not_only_evaluation(ict_input, ict_config):
    series = ict_input.series['M15']
    limited = replace(series.clock, broker_offset_schedule=(OffsetPeriod(ict_input.evaluation, 0),))
    bad = replace(ict_input, series={'M15': replace(series, clock=limited)})
    with pytest.raises(ResearchError, match='unsupported_clock'):
        adapter().run(bad, ict_config)
