"""Pure causal holdout evaluation; no replay, registry, terminal or storage I/O.

Partitions are observation assignments, never rewrites of native/sample status.
Research conclusions do not authorize live use or claim funded portfolio equity.
"""
from collections import Counter
from collections.abc import Mapping, Sequence
from fractions import Fraction
import math
import random

import numpy as np

from .clock import event_in_range
from .contracts import (
    BootstrapResult, CostedTrade, EvaluationProtocol, EventTime, RecordPartitions, ResearchError,
    SeriesKey, TimeRange, WeeklyBlocks, canonical_json, from_dict, to_jsonable,
)
from .metrics import _cost_reason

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


_WEEK = 604800
_MONDAY = 345600  # 1970-01-05 00:00:00 UTC
_DIMENSIONS = ('strategy_id', 'variant_id', 'path', 'scenario')
_LEAF_FIELDS = frozenset(('closed_count', 'assigned_count', 'nonempty_weeks', 'counts',
                          'net_sums_r', 'net_observed_counts', 'ambiguous_record_ids', 'reasons'))


def _week(second):
    return _MONDAY + ((second-_MONDAY)//_WEEK)*_WEEK


def _weeks(protocol):
    return tuple(range(_week(protocol.holdout.start), _week(protocol.holdout.end-1)+_WEEK, _WEEK))


def _number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except OverflowError:
        return None


def _closed_reason(row):
    trade = row.trade
    if trade.sample_status != 'eligible':
        return 'invalid_closed_sample'
    if (not _finite(trade.entry) or not _finite(trade.initial_stop)
            or not _finite(abs(trade.entry-trade.initial_stop))
            or abs(trade.entry-trade.initial_stop) <= 0):
        return 'invalid_initial_risk'
    return _cost_reason(row)


def _make_leaf(rows, weeks):
    closed = [row for row in rows if row.trade.status == 'closed']
    counts, observed = [0]*len(weeks), [0]*len(weeks)
    sums = [Fraction(0) for _ in weeks]
    reasons, ambiguous = set(), []
    for row in closed:
        event = _event(row.trade, 'entry')
        reason = _closed_reason(row)
        if reason:
            reasons.add(reason)
        if event is None or _week(event.lower_utc) != _week(event.upper_utc):
            ambiguous.append(row.trade.record_id)
            reasons.add('ambiguous_entry_week')
            continue
        index = (_week(event.lower_utc)-weeks[0])//_WEEK
        counts[index] += 1
        if reason is None:
            observed[index] += 1
            sums[index] += Fraction(str(row.net_r))
    net_sums = []
    for count, known, value in zip(counts, observed, sums, strict=True):
        number = _number(value)
        if number is None:
            reasons.add('numeric_overflow')
        net_sums.append(number if known == count else None)
    return dict(closed_count=len(closed), assigned_count=sum(counts),
                nonempty_weeks=sum(c > 0 for c in counts), counts=counts,
                net_sums_r=net_sums, net_observed_counts=observed,
                ambiguous_record_ids=sorted(ambiguous), reasons=sorted(reasons))


def _pool_leaves(leaves, width):
    leaves = list(leaves)
    counts = [sum(leaf['counts'][i] for leaf in leaves) for i in range(width)]
    observed = [sum(leaf['net_observed_counts'][i] for leaf in leaves) for i in range(width)]
    reasons = {r for leaf in leaves for r in leaf['reasons']}
    sums = []
    for i in range(width):
        values = [leaf['net_sums_r'][i] for leaf in leaves]
        number = None if any(v is None for v in values) else _number(sum(
            (Fraction(str(v)) for v in values), Fraction(0)))
        if number is None and all(v is not None for v in values):
            reasons.add('numeric_overflow')
        sums.append(number)
    return dict(closed_count=sum(leaf['closed_count'] for leaf in leaves),
                assigned_count=sum(counts), nonempty_weeks=sum(c > 0 for c in counts),
                counts=counts, net_sums_r=sums, net_observed_counts=observed,
                ambiguous_record_ids=sorted(r for leaf in leaves for r in leaf['ambiguous_record_ids']),
                reasons=sorted(reasons))


def weekly_blocks(records: Sequence[CostedTrade], protocol: EvaluationProtocol) -> WeeklyBlocks:
    """Keep every intersecting UTC week, assigning a trade's entire R at entry."""
    parts = partition_records(records, protocol)
    weeks = _weeks(protocol)
    grouped = {}
    for row in parts.holdout:
        trade = row.trade
        dimensions = dict(zip(_DIMENSIONS, (trade.strategy_id, trade.variant_id, trade.path, row.scenario)))
        group = grouped.setdefault(canonical_json(list(dimensions.values())), (dimensions, {}))
        group[1].setdefault(trade.series, []).append(row)
    groups, ambiguous = {}, set()
    for key, (dimensions, series) in sorted(grouped.items()):
        by_series = {}
        for series_key, rows in sorted(series.items(), key=lambda item: canonical_json(item[0])):
            leaf = _make_leaf(rows, weeks)
            ambiguous.update(leaf['ambiguous_record_ids'])
            by_series[canonical_json(series_key)] = dict(leaf, series=to_jsonable(series_key))
        groups[key] = dict(dimensions=dimensions, by_series=by_series,
                           pooled_trade_diagnostic=_pool_leaves(by_series.values(), len(weeks)))
    return WeeklyBlocks(weeks, groups, tuple(sorted(ambiguous)))


def _validate_leaf(leaf, width, *, series=False):
    expected = _LEAF_FIELDS | ({'series'} if series else set())
    if not isinstance(leaf, Mapping) or set(leaf) != expected:
        raise ResearchError('invalid_weekly_blocks')
    for name in ('closed_count', 'assigned_count', 'nonempty_weeks'):
        if type(leaf[name]) is not int or leaf[name] < 0:
            raise ResearchError('invalid_weekly_blocks')
    for name in ('counts', 'net_sums_r', 'net_observed_counts'):
        if not isinstance(leaf[name], (tuple, list)) or len(leaf[name]) != width:
            raise ResearchError('invalid_weekly_blocks')
    counts, known, values = (leaf[name] for name in ('counts', 'net_observed_counts', 'net_sums_r'))
    if any(type(n) is not int or n < 0 for n in (*counts, *known)):
        raise ResearchError('invalid_weekly_blocks')
    for count, observed, value in zip(counts, known, values, strict=True):
        if (observed > count or (value is not None and not _finite(value))
                or (count == 0 and value != 0) or (observed != count and value is not None)):
            raise ResearchError('invalid_weekly_blocks')
    for name in ('ambiguous_record_ids', 'reasons'):
        items = leaf[name]
        if (not isinstance(items, (tuple, list)) or any(not isinstance(v, str) or not v for v in items)
                or tuple(items) != tuple(sorted(set(items)))):
            raise ResearchError('invalid_weekly_blocks')
    if (sum(counts) != leaf['assigned_count'] or leaf['closed_count'] != sum(counts)+len(leaf['ambiguous_record_ids'])
            or leaf['nonempty_weeks'] != sum(n > 0 for n in counts)
            or (leaf['ambiguous_record_ids'] and 'ambiguous_entry_week' not in leaf['reasons'])
            or (any(v is None for v in values) and not leaf['reasons'])):
        raise ResearchError('invalid_weekly_blocks')


def _validate_blocks(blocks, protocol):
    try:
        if (not isinstance(blocks, WeeklyBlocks) or blocks.weeks != _weeks(protocol)
                or not isinstance(blocks.groups, Mapping)):
            raise ResearchError('invalid_weekly_blocks')
        ambiguous = set()
        for group_key, group in blocks.groups.items():
            if not isinstance(group, Mapping) or set(group) != {'dimensions', 'by_series', 'pooled_trade_diagnostic'}:
                raise ResearchError('invalid_weekly_blocks')
            dimensions = group['dimensions']
            if (not isinstance(dimensions, Mapping) or set(dimensions) != set(_DIMENSIONS)
                    or any(not isinstance(v, str) or not v.strip() for v in dimensions.values())
                    or dimensions['path'].strip().lower() in ('all', '*')
                    or canonical_json([dimensions[n] for n in _DIMENSIONS]) != group_key
                    or not isinstance(group['by_series'], Mapping) or not group['by_series']):
                raise ResearchError('invalid_weekly_blocks')
            for series_key, leaf in group['by_series'].items():
                _validate_leaf(leaf, len(blocks.weeks), series=True)
                series = from_dict(SeriesKey, leaf['series'])
                if canonical_json(series) != series_key:
                    raise ResearchError('invalid_weekly_blocks')
                ambiguous.update(leaf['ambiguous_record_ids'])
            _validate_leaf(group['pooled_trade_diagnostic'], len(blocks.weeks))
            if to_jsonable(_pool_leaves(group['by_series'].values(), len(blocks.weeks))) != to_jsonable(group['pooled_trade_diagnostic']):
                raise ResearchError('invalid_weekly_blocks')
        if blocks.ambiguous_record_ids != tuple(sorted(ambiguous)):
            raise ResearchError('invalid_weekly_blocks')
    except (TypeError, ValueError, KeyError, AttributeError, ResearchError) as exc:
        raise ResearchError('invalid_weekly_blocks') from exc


def _minimum_valid(protocol):
    threshold = Fraction(str(protocol.min_valid_resample_fraction))*protocol.resamples
    return (threshold.numerator+threshold.denominator-1)//threshold.denominator


def _bootstrap_leaf(leaf, draws, protocol):
    interval = dict(lower_r=None, upper_r=None, expectancy_r=None)
    reasons = set(leaf['reasons'])
    if leaf['closed_count'] == 0:
        reasons.add('no_closed_trades')
    if (sum(leaf['net_observed_counts']) != leaf['closed_count']
            or any(v is None for v in leaf['net_sums_r'])):
        reasons.add('incomplete_net_coverage')
    if reasons:
        return interval, 0, protocol.resamples, sorted(reasons)
    sums = [Fraction(str(v)) for v in leaf['net_sums_r']]
    expectancy = _number(sum(sums)/leaf['closed_count'])
    if expectancy is None:
        return interval, 0, protocol.resamples, ['numeric_overflow']
    interval['expectancy_r'] = expectancy
    samples = []
    for draw in draws:
        count = sum(leaf['counts'][i]*n for i, n in draw.items())
        if not count:
            continue
        value = _number(sum((sums[i]*n for i, n in draw.items()), Fraction(0))/count)
        if value is None:
            reasons.add('numeric_overflow')
        else:
            samples.append(value)
    if len(samples) < _minimum_valid(protocol):
        reasons.add('insufficient_valid_resamples')
    else:
        # Scaling avoids NumPy's intermediate high-low overflow at extreme finite R.
        scale = max(abs(v) for v in samples) or 1
        bounds = np.quantile(np.asarray(samples)/scale, [.025, .975], method='linear')*scale
        if all(_finite(float(v)) for v in bounds):
            interval.update(lower_r=float(bounds[0]), upper_r=float(bounds[1]))
        else:
            reasons.add('numeric_overflow')
    return interval, len(samples), protocol.resamples-len(samples), sorted(reasons)


def bootstrap_expectancy(blocks: WeeklyBlocks, protocol: EvaluationProtocol) -> BootstrapResult:
    """Use one local row-major week-index matrix for every series and scenario."""
    _validate_protocol(protocol)
    _validate_blocks(blocks, protocol)
    rng = random.Random(protocol.seed)
    indices = tuple(tuple(rng.randrange(len(blocks.weeks)) for _ in blocks.weeks)
                    for _ in range(protocol.resamples))
    draws = [Counter(row) for row in indices]
    outputs = [{} for _ in range(4)]
    for group_key, group in sorted(blocks.groups.items()):
        nested = [dict(by_series={}) for _ in range(4)]
        for series_key, leaf in sorted(group['by_series'].items()):
            for target, value in zip(nested, _bootstrap_leaf(leaf, draws, protocol), strict=True):
                target['by_series'][series_key] = value
        for target, value in zip(nested, _bootstrap_leaf(group['pooled_trade_diagnostic'], draws, protocol), strict=True):
            target['pooled_trade_diagnostic'] = value
        for target, value in zip(outputs, nested, strict=True):
            target[group_key] = value
    return BootstrapResult(outputs[0], indices, outputs[1], outputs[2], outputs[3])
