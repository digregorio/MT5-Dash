"""Pure causal holdout evaluation; no replay, registry, terminal or storage I/O.

Partitions are observation assignments, never rewrites of native/sample status.
Research conclusions do not authorize live use or claim funded portfolio equity.
"""
from collections.abc import Sequence
import math

from .clock import event_in_range
from .contracts import (
    CostedTrade, EvaluationProtocol, EventTime, RecordPartitions, ResearchError,
    SeriesKey, TimeRange, canonical_json,
)

_PARTITIONS = ('development', 'holdout', 'purged', 'carry_in', 'censored', 'outside')


def _finite(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _validate_protocol(protocol):
    if not isinstance(protocol, EvaluationProtocol):
        raise ResearchError('invalid_evaluation_protocol')
    if (not isinstance(protocol.development, TimeRange) or not isinstance(protocol.holdout, TimeRange)
            or protocol.development.end > protocol.holdout.start
            or type(protocol.embargo_seconds) is not int or protocol.embargo_seconds < 0
            or type(protocol.seed) is not int
            or any(type(v) is not int or v <= 0 for v in
                   (protocol.resamples, protocol.min_closed, protocol.min_nonempty_weeks))
            or not _finite(protocol.min_valid_resample_fraction)
            or not 0 < protocol.min_valid_resample_fraction <= 1
            or protocol.week_assignment != 'entry_utc'
            or protocol.cost_regime_policy != 'entry_locked'
            or any(not isinstance(s, SeriesKey) for s in protocol.primary_series)
            or len(set(protocol.primary_series)) != len(protocol.primary_series)):
        raise ResearchError('invalid_evaluation_protocol')


def _event(trade, name):
    event = getattr(trade, name+'_event')
    scalar = getattr(trade, name+'_time_utc')
    if scalar is not None and type(scalar) is not int:
        raise ResearchError('inconsistent_event_time')
    if event is None:
        return EventTime(scalar, scalar) if scalar is not None else None
    if not isinstance(event, EventTime) or (scalar is not None and
            (event.lower_utc != scalar or event.upper_utc != scalar)):
        raise ResearchError('inconsistent_event_time')
    return event


def _rows(records):
    seen, native = set(), {}
    for row in records:
        trade = row.trade
        if (any(not isinstance(v, str) or not v.strip() for v in
                (row.scenario, trade.record_id, trade.strategy_id, trade.variant_id, trade.path))
                or trade.path.strip().lower() in ('all', '*')):
            raise ResearchError('invalid_record')
        identity = (row.scenario, trade.record_id)
        if identity in seen:
            raise ResearchError('duplicate_record')
        seen.add(identity)
        if trade.record_id in native and native[trade.record_id] != trade:
            raise ResearchError('inconsistent_scenario_records')
        native[trade.record_id] = trade
        for name in ('decision', 'entry', 'exit'):
            _event(trade, name)
    return sorted(records, key=lambda row: (row.scenario, row.trade.record_id))


def _intersects(event, start, end):
    return event is not None and event.lower_utc < end and event.upper_utc >= start


def _partition(row, protocol):
    trade = row.trade
    decision, entry, exit_ = (_event(trade, name) for name in ('decision', 'entry', 'exit'))
    dev, hold = protocol.development, protocol.holdout
    entered = entry is not None or trade.status in ('closed', 'open')
    # Context-only precedes carry-in, and carry-in precedes development purge.
    if ((decision is not None and decision.upper_utc < dev.start) or
            (entry is not None and entry.upper_utc < dev.start)):
        if not entered or (exit_ is not None and exit_.upper_utc < dev.start):
            return 'outside', 'context_only'
        return 'carry_in', 'carry_in'
    if decision is not None and decision.lower_utc >= hold.end:
        return 'outside', 'tail_decision'
    dev_origin = event_in_range(decision, dev)
    if dev_origin and entered and (entry is None or entry.upper_utc >= hold.start or
                                  exit_ is None or exit_.upper_utc >= hold.start):
        return 'purged', 'development_lifetime_reaches_holdout'
    if (dev_origin or event_in_range(entry, dev)) and any(
            _intersects(event, hold.start-protocol.embargo_seconds, hold.start)
            for event in (decision, entry)):
        return 'purged', 'development_embargo'
    if decision is None:
        return 'censored', 'unknown_decision_time'
    for name, span in (('development', dev), ('holdout', hold)):
        if not event_in_range(decision, span):
            continue
        if not entered:
            return name, name
        if entry is None:
            return 'censored', 'unknown_entry_time'
        if event_in_range(entry, span):
            return name, name
        if entry.lower_utc >= span.end:
            return 'outside', 'boundary_crossing'
        if entry.upper_utc < span.start:
            return 'carry_in', 'carry_in'
        return 'censored', 'uncertain_split_membership'
    boundaries = (dev.start, dev.end, hold.start, hold.end)
    if any(decision.lower_utc < boundary <= decision.upper_utc for boundary in boundaries):
        return 'censored', 'uncertain_split_membership'
    return 'outside', 'outside_splits'


def partition_records(records: Sequence[CostedTrade], protocol: EvaluationProtocol) -> RecordPartitions:
    """Assign every scenario observation exactly once without consulting future R."""
    _validate_protocol(protocol)
    groups = {name: [] for name in _PARTITIONS}
    reasons = {}
    for row in _rows(records):
        name, reason = _partition(row, protocol)
        groups[name].append(row)
        reasons[canonical_json([row.scenario, row.trade.record_id])] = reason
    return RecordPartitions(**{name: tuple(rows) for name, rows in groups.items()}, reasons=reasons)
