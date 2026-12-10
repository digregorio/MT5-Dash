"""Hand-valued cost contracts: Monday 12:00 to Wednesday 00:00 UTC."""
from services.research.contracts import (
    CostRule, CostProfile, EventTime, InstrumentSpec, SeriesKey, TimeRange, TradeRecord,
)

MON = 1772452800  # 2026-03-02 12:00 UTC
TUE = 1772496000
WED = 1772582400
KEY = SeriesKey('cost-source','TEST','M15')


def instrument(**changes):
    return InstrumentSpec(**(dict(point_size=.01,tick_size=.01,digits=2,price_basis='bid',
        metadata_asof=MON,historical_assumption='synthetic',effective_range=TimeRange(MON-86400,WED+86400))|changes))


def rule(**changes):
    return CostRule(**(dict(rule_id='A',series=KEY,effective_range=TimeRange(MON-86400,TUE),
        scenario='baseline',price_basis='bid',point_size=.01,spread_roundtrip_points=2,
        slippage_side_points=1,commission_roundtrip_points=1,financing_points_per_day=0,
        provenance='explicit synthetic scenario')|changes))


def profile():
    return CostProfile('test-v1',(rule(),rule(rule_id='B',effective_range=TimeRange(TUE,WED+86400),
        spread_roundtrip_points=20,financing_points_per_day=10)))


def trade(**changes):
    return TradeRecord(**(dict(record_id='r',opportunity_id='o',strategy_id='fixture',variant_id='base',
        path='main',series=KEY,direction='long',decision_time_utc=MON,entry_time_utc=MON,exit_time_utc=WED,
        decision_event=EventTime(MON,MON),entry_event=EventTime(MON,MON),exit_event=EventTime(WED,WED),
        entry=100,initial_stop=99,exit=102,status='closed',native_status='target',sample_status='eligible',
        reason=None,gross_r=2)|changes))
