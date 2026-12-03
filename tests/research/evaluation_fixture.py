"""Explicit synthetic evaluation inputs; no native-engine expected values."""
from dataclasses import replace

from services.research.contracts import (
    CohortSpec, CostedTrade, EvaluationProtocol, EventTime, InstrumentKey,
    JobCoverage, ResolvedCostRule, TimeRange,
)
from tests.research.cost_fixture import KEY, trade

DAY = 86400
WEEK = 7 * DAY
B = 1751328000  # 2025-07-01 00:00:00 UTC


def protocol(**changes):
    return EvaluationProtocol(**(dict(development=TimeRange(B-30*DAY, B),
        holdout=TimeRange(B, B+30*DAY), embargo_seconds=DAY, primary_series=(KEY,)) | changes))


def record(name, *, decision=B+1, entry=B+2, exit=B+3, scenario='baseline',
           cost_r=0, **changes):
    def event(value):
        return value if isinstance(value, EventTime) else EventTime(value, value) if value is not None else None

    def scalar(value):
        return value if type(value) is int else None

    native = trade(record_id=name, opportunity_id='o-'+name,
        decision_event=event(decision), entry_event=event(entry), exit_event=event(exit),
        decision_time_utc=scalar(decision), entry_time_utc=scalar(entry), exit_time_utc=scalar(exit))
    native = replace(native, **changes)
    rule = ResolvedCostRule('synthetic-'+scenario, scenario, 'entry_locked',
                           'synthetic-instrument', {'provenance': 'explicit synthetic scenario'})
    net = native.gross_r-cost_r if native.gross_r is not None and cost_r is not None else None
    return CostedTrade(native, scenario, cost_r, net, None, rule)


def job(name, series=KEY, *, status='complete', paths=('main',), dependencies=None):
    return JobCoverage(name, InstrumentKey(series.source_uid, series.broker_symbol),
        tuple(dependencies) if dependencies is not None else (series,), tuple(paths), status, ())


def cohort(name='test', series=(KEY,), *, strategy='fixture', variant='base', path='main', filters=None):
    return CohortSpec(name, strategy, variant, path, tuple(series), filters or {})
