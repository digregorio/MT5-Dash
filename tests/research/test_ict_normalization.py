"""Normalization exercises real lifecycle output, not replacement replay mocks."""
from dataclasses import replace
from datetime import datetime, timezone

import pytest

from services.ict import ideas
from services.research.adapters.ict import ICTAdapter
from services.research.clock import ICTClockPolicy
from services.research.contracts import Bar, EventTime, OffsetPeriod, ResearchError, TimeRange
from .ict_fixture import ict_input, ict_config


def lifecycle(data, *, prices=((100, 103, 98, 100),), now=None):
    t = data.evaluation.start
    label = datetime.fromtimestamp(t, timezone.utc).replace(tzinfo=None)
    idea = ideas.idea_from_setup(dict(setup_id='test', symbol='TEST', timeframe='M15',
        direction='long', bias='bullish', entry=100, sl=99, tp1=102),
        source='replay', detected_at=label.isoformat())
    rows = [dict(time=datetime.fromtimestamp(t + i*900, timezone.utc).replace(tzinfo=None).isoformat(),
                 open=o, high=h, low=l, close=c) for i, (o,h,l,c) in enumerate(prices)]
    ideas.apply(idea, ideas.evaluate(idea, rows, [], now=now))
    return idea, {'M15': rows}


def normalized(data, idea, rows):
    s = data.series['M15']
    p = ICTClockPolicy(s.clock, 'native_input_parity', calendar=s.calendar)
    return ICTAdapter()._normalize(idea, data, p, rows)


def test_ict_adapter_keeps_alternative_paths_separate(ict_input, ict_config):
    result = ICTAdapter().run(ict_input, ict_config)
    assert result.records, 'native fixture must normalize nonempty ideas'
    for idea in result.diagnostics['native']['ideas']:
        pair = [r for r in result.records if r.native_reference == idea['idea_id']]
        assert {r.path for r in pair} == {'limit', 'm5'}
        assert len({r.opportunity_id for r in pair}) == 1
        assert len({r.record_id for r in pair}) == 2
    changed = ICTAdapter().run(replace(ict_input, variant_id='other'), ict_config)
    assert {r.opportunity_id for r in result.records} == {r.opportunity_id for r in changed.records}
    assert {r.record_id for r in result.records}.isdisjoint(r.record_id for r in changed.records)


def test_ict_tail_includes_safety_horizon():
    req = ICTAdapter().requirements({})
    assert req.required == ('H4', 'H1', 'M15')
    assert req.optional == ('M5',)
    assert req.paths == ('limit', 'm5')
    assert dict(req.min_context_bars) == {'H4':400, 'H1':400, 'M15':400, 'M5':40}
    assert req.context_seconds >= 14*86400
    # H4 = 7d zone + 8h confirmation + 12d hold, times 2, plus 3d.
    assert req.tail_seconds == 3600000


def test_missing_m5_quality_only_blocks_dependent_path(ict_input, ict_config):
    result = ICTAdapter().run(ict_input, ict_config)
    issues = [i for i in result.quality if i.code == 'missing_m5']
    assert issues and all(i.scope.path == 'm5' for i in issues)
    assert any(r.path == 'm5' and r.status == 'no_data' and r.gross_r is None for r in result.records)
    assert any(r.path == 'limit' and r.status == 'open' and r.entry is not None for r in result.records)


def test_stop_first_is_closed_with_interval_and_derived_price(ict_input):
    idea, rows = lifecycle(ict_input)
    limit, m5 = normalized(ict_input, idea, rows)
    t = ict_input.evaluation.start
    assert limit.native_status == 'stop' and limit.status == 'closed'
    assert limit.gross_r == -1 and limit.exit == 99
    assert limit.entry_event == EventTime(t,t+900)
    assert limit.exit_event == EventTime(t,t+900)
    assert limit.entry_time_utc is None and limit.exit_time_utc is None
    assert limit.tags['exit_price_source'] == 'derived_from_native_r'
    assert m5.gross_r is None and m5.status == 'no_data'


def test_horizon_stops_tracking_without_fabricating_close(ict_input):
    idea, rows = lifecycle(ict_input, prices=((100,101,99.5,100),),
        now=datetime.fromtimestamp(ict_input.evaluation.start+2000000, timezone.utc).replace(tzinfo=None))
    assert idea['tracking'] is False
    limit, _ = normalized(ict_input, idea, rows)
    assert limit.status == 'open' and limit.gross_r is None and limit.exit is None
    assert limit.tags['tracking'] is False


@pytest.mark.parametrize('start,end,want', [(0,900,'censored'),(-900,0,'outside'),(900,1800,'carry_in')])
def test_inclusive_entry_boundary_keeps_native_status(ict_input, start, end, want):
    idea, rows = lifecycle(ict_input)
    t = ict_input.evaluation.start
    data = replace(ict_input, evaluation=TimeRange(t+start,t+end))
    limit, _ = normalized(data, idea, rows)
    assert limit.sample_status == want and limit.native_status == 'stop'


def test_ict_clock_issue_scope_is_preserved(ict_input, ict_config):
    result = ICTAdapter().run(ict_input, ict_config)
    issue = next(i for i in result.quality if i.code == 'historical_clock_approximation')
    assert issue.scope.path is None and issue.interval is None
    assert issue.evidence['mode'] == 'native_input_parity'
    assert result.clock_assessment.historical_fidelity == 'unverified'
    assert result.records and result.diagnostics['native']['ideas']


def test_ict_context_requires_window_closed_bars(ict_input, ict_config):
    with pytest.raises(ResearchError, match='insufficient_context'):
        ICTAdapter().run(replace(ict_input, evaluation=TimeRange(
            ict_input.series['M15'].bars[0].open_time_utc+39*900, ict_input.evaluation.end)), ict_config)


def test_prefix_keeps_decisions_context_and_entries(ict_input, ict_config):
    a = ICTAdapter()
    full = a.run(ict_input, {**ict_config, 'include_context':True})
    cut = ict_input.data_end_utc-1800
    s = ict_input.series['M15']
    prefix = a.run(replace(ict_input, series={'M15':replace(s, bars=s.bars[:-2])},
        data_end_utc=cut, evaluation=TimeRange(ict_input.evaluation.start,cut)),
        {**ict_config,'include_context':True})
    assert prefix.records
    expected = {i['idea_id']:i for i in full.diagnostics['native']['ideas']}
    for i in prefix.diagnostics['native']['ideas']:
        assert i['detected_at'] == expected[i['idea_id']]['detected_at']
        assert i['features'] == expected[i['idea_id']]['features']
        zone = expected[i['idea_id']]['zone_entry']
        if zone and datetime.fromisoformat(zone['at']).replace(tzinfo=timezone.utc).timestamp()+zone['bar_minutes']*60 <= cut:
            assert i['zone_entry'] == zone
        elif i['zone_entry'] is not None:
            assert i['zone_entry'] == zone


def test_incomplete_supplied_m5_reports_both_merge_dependencies(ict_input, ict_config):
    s = ict_input.series['M15']
    b = s.bars[0]
    m5 = replace(s, key=replace(s.key,timeframe='M5'), bars=(b,),
        coverage=replace(s.coverage,key=replace(s.key,timeframe='M5'),status='partial'))
    result = ICTAdapter().run(replace(ict_input,series={'M15':s,'M5':m5}),ict_config)
    issue = next(i for i in result.quality if i.code == 'incomplete_m5')
    assert issue.scope.path is None
    assert set(issue.evidence['dependent_paths']) == {'limit','m5'}


def test_confirmed_m5_keeps_exact_entry_and_intrabar_exit(ict_input):
    from tests.test_ict_ideas import APPROACH, drift, m5_rows, to_h1, make_idea
    m5 = m5_rows(APPROACH + drift(101.2,104.5,24))
    idea = make_idea()
    coarse = to_h1(m5)
    ideas.apply(idea, ideas.evaluate(idea,coarse,m5))
    s = ict_input.series['M15']
    clock = replace(s.clock,broker_offset_schedule=(OffsetPeriod(TimeRange(0,2000000000),0),))
    data = replace(ict_input, series={'H1':replace(s,key=replace(s.key,timeframe='H1'),clock=clock)})
    _, record = normalized_for_h1(data,idea,{'H1':coarse,'M5':m5})
    assert record.path == 'm5' and record.status == 'closed'
    assert record.native_status == 'alvo'
    assert record.gross_r == idea['trade']['r']
    assert record.entry_time_utc == int(datetime(2026,10,20,10,55,tzinfo=timezone.utc).timestamp())
    assert record.entry_event.lower_utc == record.entry_event.upper_utc
    assert record.exit_time_utc is None
    assert record.exit_event.upper_utc-record.exit_event.lower_utc == 300


def normalized_for_h1(data,idea,rows):
    s = data.series['H1']
    return ICTAdapter()._normalize(idea,data,ICTClockPolicy(s.clock,'native_input_parity',calendar=s.calendar),rows)


def test_htf_close_at_cut_is_available_but_not_one_second_earlier():
    from datetime import timedelta
    from services.ict.engine import _htf_bias_at_time
    cut = datetime(2026,3,2,16)
    results = [(cut-timedelta(hours=4),'bearish'),(cut,'bullish'),(cut+timedelta(hours=4),'bearish')]
    assert _htf_bias_at_time([],cut,results) == 'bullish'
    assert _htf_bias_at_time([],cut-timedelta(seconds=1),results) == 'bearish'


def test_late_watermark_cannot_certify_absent_tail(ict_input, ict_config):
    # A closed-data watermark is not supplied history (I3).
    data = replace(ict_input, data_end_utc=ict_input.evaluation.end+10000000)
    result = ICTAdapter().run(data, ict_config)
    issue = next((i for i in result.quality if i.code == 'insufficient_tail'), None)
    assert issue is not None, 'zero supplied tail must remain blocking'
    assert issue.severity == 'blocking'
    assert result.records, 'retain descriptive native replay despite missing history'


def test_short_complete_m5_report_does_not_certify_dependency(ict_input, ict_config):
    s = ict_input.series['M15']
    b = s.bars[-1]
    key = replace(s.key, timeframe='M5')
    m5 = replace(s, key=key, bars=(b,), coverage=replace(s.coverage, key=key,
        requested=TimeRange(b.open_time_utc,b.open_time_utc+300), bars=1,
        first_utc=b.open_time_utc,last_utc=b.open_time_utc))
    result = ICTAdapter().run(replace(ict_input, series={'M15':s,'M5':m5},
        data_end_utc=ict_input.evaluation.end+10000000), ict_config)
    issues = [i for i in result.quality if i.code == 'incomplete_m5']
    assert issues, 'complete subwindow is not the whole M5 dependency'
    assert issues[0].severity == 'blocking' and issues[0].scope.path is None
    assert set(issues[0].evidence['dependent_paths']) == {'limit','m5'}


def test_complete_report_cannot_hide_missing_evaluation_bar(ict_input, ict_config):
    s = ict_input.series['M15']
    # Remove an interior evaluation bar, leaving endpoints and report unchanged.
    s = replace(s, bars=s.bars[:70]+s.bars[71:])
    result = ICTAdapter().run(replace(ict_input,series={'M15':s}),ict_config)
    issues = [i for i in result.quality if i.code == 'incomplete_coverage']
    assert issues, 'audit actual observations, not the report status'
    assert 'unexpected' in issues[0].evidence['audit'].reasons


def test_declared_closures_are_not_missing_reference_or_tail(ict_input, ict_config):
    s = ict_input.series['M15']
    # No observation is expected before this synthetic listing or after closure.
    calendar = replace(s.calendar, dated_closures=(
        TimeRange(ict_input.evaluation.start-14*86400,s.bars[0].open_time_utc),
        TimeRange(ict_input.evaluation.end,ict_input.evaluation.end+792000)))
    result = ICTAdapter().run(replace(ict_input,series={'M15':replace(s,calendar=calendar)},
        data_end_utc=ict_input.evaluation.end+10000000),ict_config)
    codes = {i.code for i in result.quality}
    assert not codes & {'incomplete_reference_context','insufficient_tail','incomplete_coverage'}
