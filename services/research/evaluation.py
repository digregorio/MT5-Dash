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
    BootstrapResult, CohortSpec, CostedTrade, EvaluationProtocol, EvaluationResult, EventTime, InstrumentKey,
    JobCoverage, QualityIndex, QualityIssue, QualityScope, RecordPartitions, ResearchError,
    SeriesKey, TimeRange, WeeklyBlocks, canonical_json, from_dict, to_jsonable,
)
from .metrics import _cost_reason, _dimensions, summarize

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


def _weekly_number(value, reasons):
    """Do not discard residuals before later week/series cancellation.

    Contracts store finite JSON numbers, not exact rational totals. If their
    decimal roundtrip loses part of an exact intermediate, fail closed instead
    of letting a later aggregation manufacture the opposite sign.
    """
    number = _number(value)
    if number is None:
        reasons.add('numeric_overflow')
    elif Fraction(str(number)) != value:
        reasons.add('numeric_precision_loss')
        number = None
    return number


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
        number = _weekly_number(value, reasons)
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
        number = None if any(v is None for v in values) else _weekly_number(sum(
            (Fraction(str(v)) for v in values), Fraction(0)), reasons)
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


_FILTERS = frozenset(('direction', 'entry_year_utc', 'session', 'killzone', 'canonical_symbol', 'asset_class'))


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _instrument(series):
    return InstrumentKey(series.source_uid, series.broker_symbol)


def _validate_cohort(cohort):
    """Validate explicit declarations, returning only caller-frozen series labels."""
    try:
        if (not isinstance(cohort, CohortSpec)
                or any(not _text(v) or v.strip().lower() in ('all', '*') for v in
                       (cohort.cohort_id, cohort.strategy_id, cohort.variant_id, cohort.path))
                or not cohort.series or any(not isinstance(s, SeriesKey) for s in cohort.series)
                or len(set(cohort.series)) != len(cohort.series)
                or not isinstance(cohort.causal_filters, Mapping)
                or set(cohort.causal_filters)-{'where', 'series_metadata'}):
            raise ResearchError('invalid_cohort')
        where = cohort.causal_filters.get('where', {})
        if not isinstance(where, Mapping) or set(where)-_FILTERS:
            raise ResearchError('invalid_cohort')
        for field, values in where.items():
            if not isinstance(values, (tuple, list)) or not values:
                raise ResearchError('invalid_cohort')
            for value in values:
                if not ((type(value) is int or value == 'unknown') if field == 'entry_year_utc' else _text(value)):
                    raise ResearchError('invalid_cohort')
        metadata = cohort.causal_filters.get('series_metadata', ())
        if not isinstance(metadata, (tuple, list)):
            raise ResearchError('invalid_cohort')
        labels = {}
        for item in metadata:
            if not isinstance(item, Mapping) or set(item) != {'series', 'canonical_symbol', 'asset_class'}:
                raise ResearchError('invalid_cohort')
            series = from_dict(SeriesKey, item['series'])
            if (series not in cohort.series or series in labels
                    or not _text(item['canonical_symbol']) or not _text(item['asset_class'])):
                raise ResearchError('invalid_cohort')
            labels[series] = {name: item[name] for name in ('canonical_symbol', 'asset_class')}
        return labels
    except (TypeError, ValueError, AttributeError, KeyError, ResearchError) as exc:
        raise ResearchError('invalid_cohort') from exc


def _wild(value, actual):
    return value in (None, '*') or value == actual


def _validate_quality(quality):
    try:
        if not isinstance(quality, QualityIndex):
            raise ResearchError('invalid_quality_index')
        jobs = {}
        for job in quality.jobs:
            if (not isinstance(job, JobCoverage) or not _text(job.job_id) or job.job_id == '*'
                    or job.job_id in jobs or not isinstance(job.instrument, InstrumentKey)
                    or any(not isinstance(s, SeriesKey) or _instrument(s) != job.instrument for s in job.dependencies)
                    or len(set(job.dependencies)) != len(job.dependencies)
                    or any(not _text(p) or p.strip().lower() in ('all', '*') for p in job.paths)
                    or len(set(job.paths)) != len(job.paths) or not _text(job.status)):
                raise ResearchError('invalid_quality_index')
            jobs[job.job_id] = job
        for issue in quality.issues:
            if (not isinstance(issue, QualityIssue) or not _text(issue.code)
                    or issue.severity not in ('blocking', 'warning')
                    or not isinstance(issue.scope, QualityScope) or not isinstance(issue.evidence, Mapping)
                    or (issue.interval is not None and not isinstance(issue.interval, TimeRange))):
                raise ResearchError('invalid_quality_index')
            scope = issue.scope
            for field in ('job_id', 'strategy_id', 'variant_id', 'path'):
                value = getattr(scope, field)
                if value is not None and not _text(value):
                    raise ResearchError('invalid_quality_index')
            if scope.series is not None and not isinstance(scope.series, SeriesKey):
                raise ResearchError('invalid_quality_index')
            if scope.job_id not in (None, '*'):
                if scope.job_id not in jobs or (scope.series is not None and scope.series not in jobs[scope.job_id].dependencies):
                    raise ResearchError('invalid_quality_index')
            if 'dependent_paths' in issue.evidence:
                paths = issue.evidence['dependent_paths']
                if not isinstance(paths, (tuple, list)) or not paths or any(not _text(p) for p in paths):
                    raise ResearchError('invalid_quality_index')
            if scope.job_id not in (None, '*'):
                job = jobs[scope.job_id]
                if ((scope.path not in (None, '*') and scope.path not in job.paths)
                        or any(p != '*' and p not in job.paths for p in issue.evidence.get('dependent_paths', ()))):
                    raise ResearchError('invalid_quality_index')
            canonical_json(issue)
        return jobs
    except (TypeError, ValueError, AttributeError, KeyError, ResearchError) as exc:
        raise ResearchError('invalid_quality_index') from exc


def _expected(quality, cohort):
    expected, matched, generated = [], {}, []
    for series in sorted(cohort.series, key=canonical_json):
        candidates = sorted((j for j in quality.jobs if j.instrument == _instrument(series)), key=lambda j: j.job_id)
        matched.update((j.job_id, j) for j in candidates)
        reason = 'missing_expected_job' if not candidates else 'ambiguous_expected_job' if len(candidates) > 1 else None
        if reason:
            expected.append(dict(series=to_jsonable(series), job_id=None, status='missing' if not candidates else 'ambiguous',
                                 dependencies=[], candidate_job_ids=[j.job_id for j in candidates]))
            generated.append(QualityIssue(reason, 'blocking', {'candidate_job_ids': [j.job_id for j in candidates]},
                QualityScope(series=series, strategy_id=cohort.strategy_id, variant_id=cohort.variant_id, path=cohort.path)))
            continue
        job = candidates[0]
        expected.append(dict(series=to_jsonable(series), job_id=job.job_id, status=job.status,
                             dependencies=to_jsonable(job.dependencies), candidate_job_ids=[job.job_id]))
        for condition, code in ((series not in job.dependencies, 'missing_job_dependency'),
                                (cohort.path not in job.paths, 'missing_job_path')):
            if condition:
                generated.append(QualityIssue(code, 'blocking', {}, QualityScope(job_id=job.job_id,
                    series=series, strategy_id=cohort.strategy_id, variant_id=cohort.variant_id, path=cohort.path)))
    return expected, tuple(matched.values()), generated


def _issue_for_job(issue, job):
    paths = issue.evidence.get('dependent_paths')
    return (_wild(issue.scope.job_id, job.job_id)
            and (issue.scope.series is None or issue.scope.series in job.dependencies)
            and (issue.scope.path in (None, '*') or issue.scope.path in job.paths)
            and (paths is None or any(p == '*' or p in job.paths for p in paths)))


def _issue_for_cohort(issue, cohort, jobs):
    scope = issue.scope
    if not _wild(scope.strategy_id, cohort.strategy_id) or not _wild(scope.variant_id, cohort.variant_id):
        return False
    paths = issue.evidence.get('dependent_paths')
    if paths is None:
        path_match = _wild(scope.path, cohort.path)
    elif scope.path not in (None, '*') and scope.path not in paths and '*' not in paths:
        path_match = True  # Contradictory explicit claims cannot certify independence.
    else:
        path_match = cohort.path in paths or '*' in paths
    if not path_match:
        return False
    if scope.job_id not in (None, '*') and not any(j.job_id == scope.job_id for j in jobs):
        return False
    dependencies = set(cohort.series) | {s for j in jobs for s in j.dependencies}
    return scope.series is None or scope.series in dependencies


def quality_for_cohort(quality: QualityIndex, cohort: CohortSpec,
                       protocol: EvaluationProtocol) -> tuple[QualityIssue, ...]:
    """Join complete jobs and conservative dependency scopes, never surviving trades."""
    _validate_protocol(protocol)
    _validate_cohort(cohort)
    _validate_quality(quality)
    _, jobs, issues = _expected(quality, cohort)
    issues.extend(i for i in quality.issues if _issue_for_cohort(i, cohort, jobs))
    for job in jobs:
        reason = None
        if job.status not in ('complete', 'partial'):
            reason = 'failed_expected_job'
        elif job.status == 'partial' and not any(i.severity == 'blocking' and _issue_for_job(i, job) for i in quality.issues):
            reason = 'unexplained_partial_job'
        if reason:
            issues.append(QualityIssue(reason, 'blocking', {'status': job.status}, QualityScope(
                job_id=job.job_id, strategy_id=cohort.strategy_id, variant_id=cohort.variant_id, path=cohort.path)))
    unique = {canonical_json(i): i for i in issues}
    return tuple(unique[key] for key in sorted(unique))


def _matches(row, cohort, metadata):
    trade = row.trade
    if (trade.strategy_id != cohort.strategy_id or trade.variant_id != cohort.variant_id
            or trade.path != cohort.path or trade.series not in cohort.series):
        return False
    dimensions = _dimensions(row)
    dimensions.update(metadata.get(trade.series, dict(canonical_symbol='unknown', asset_class='unknown')))
    return all(dimensions[field] in values for field, values in cohort.causal_filters.get('where', {}).items())


def _primaries_ready(cohort, metadata, protocol):
    if len(cohort.series) == 1:
        return True
    return (len(metadata) == len(cohort.series)
            and all(s in protocol.primary_series for s in cohort.series)
            and len({metadata[s]['canonical_symbol'] for s in cohort.series}) == len(cohort.series))


def _cohort_blocks(rows, cohort, protocol):
    """Include every declared member and both named scenarios even without rows."""
    blocks = weekly_blocks(rows, protocol)
    groups = to_jsonable(blocks.groups)
    for scenario in sorted({'baseline', 'stress'} | {r.scenario for r in rows}):
        key = canonical_json([cohort.strategy_id, cohort.variant_id, cohort.path, scenario])
        group = groups.setdefault(key, dict(dimensions=dict(zip(_DIMENSIONS,
            (cohort.strategy_id, cohort.variant_id, cohort.path, scenario))), by_series={}))
        for series in sorted(cohort.series, key=canonical_json):
            group['by_series'].setdefault(canonical_json(series),
                dict(_make_leaf((), blocks.weeks), series=to_jsonable(series)))
        group['pooled_trade_diagnostic'] = _pool_leaves(group['by_series'].values(), len(blocks.weeks))
    return WeeklyBlocks(blocks.weeks, groups, blocks.ambiguous_record_ids)


def _scenario_report(group, key, bootstrap, protocol, present):
    def leaf_report(leaf, series_key=None):
        def value(source):
            node = source[key]
            return node['pooled_trade_diagnostic'] if series_key is None else node['by_series'][series_key]
        interval, valid, invalid, reasons = (value(source) for source in
            (bootstrap.intervals, bootstrap.valid, bootstrap.invalid, bootstrap.reasons))
        reasons = set(reasons) | set(leaf['reasons'])
        if not present:
            reasons.add('missing_scenario')
        if leaf['closed_count'] < protocol.min_closed:
            reasons.add('insufficient_closed')
        if leaf['nonempty_weeks'] < protocol.min_nonempty_weeks:
            reasons.add('insufficient_nonempty_weeks')
        if valid < _minimum_valid(protocol):
            reasons.add('insufficient_valid_resamples')
        return dict(to_jsonable(leaf), interval=to_jsonable(interval), valid=valid, invalid=invalid,
                    reasons=sorted(reasons))
    result = leaf_report(group['pooled_trade_diagnostic'])
    result['by_series'] = {s: leaf_report(leaf, s) for s, leaf in sorted(group['by_series'].items())}
    return result


def _native(rows):
    return {r.trade.record_id: r.trade for r in rows}


def _denominators(rows, holdout, expected, scenarios):
    native, scored = _native(rows), _native(holdout)
    jobs = {canonical_json(_instrument(from_dict(SeriesKey, j['series']))): j for j in expected}
    coverage = {}
    for scenario in scenarios:
        closed = [r for r in holdout if r.scenario == scenario and r.trade.status == 'closed']
        known = sum(_closed_reason(r) is None for r in closed)
        coverage[scenario] = dict(closed=len(closed), known_closed=known, unknown_closed=len(closed)-known,
                                 complete=bool(closed) and known == len(closed))
    return dict(expected_jobs=len(jobs), matched_jobs=sum(j['job_id'] is not None for j in jobs.values()),
        missing_jobs=sum(j['status'] == 'missing' for j in jobs.values()),
        failed_jobs=sum(j['status'] not in ('complete', 'missing') for j in jobs.values()),
        native_records=len(native), holdout_native_records=len(scored),
        statuses=dict(sorted(Counter(t.status for t in native.values()).items())),
        native_statuses=dict(sorted(Counter(t.native_status for t in native.values()).items())),
        sample_statuses=dict(sorted(Counter(t.sample_status for t in native.values()).items())),
        eligible_closed=sum(t.status == 'closed' and t.sample_status == 'eligible' for t in scored.values()),
        cost_coverage=coverage,
        by_scenario={s: dict(closed_count=r['closed_count'], nonempty_weeks=r['nonempty_weeks'],
            ambiguous_week_count=len(r['ambiguous_record_ids']),
            by_series={k: dict(closed_count=v['closed_count'], nonempty_weeks=v['nonempty_weeks'],
                ambiguous_week_count=len(v['ambiguous_record_ids'])) for k, v in r['by_series'].items()})
            for s, r in scenarios.items()})


def evaluate(records: Sequence[CostedTrade], protocol: EvaluationProtocol, *,
             quality: QualityIndex, cohorts: tuple[CohortSpec, ...]) -> EvaluationResult:
    """Triage declared holdout samples; no campaign, preregistration or live approval.

    Cost copies are observations, not new native trades. Quality and expected jobs
    are supplied independently, including members that emitted no observations.
    """
    _validate_protocol(protocol)
    _validate_quality(quality)
    if not isinstance(cohorts, tuple):
        raise ResearchError('invalid_cohort')
    metadata = [_validate_cohort(c) for c in cohorts]
    if len({c.cohort_id for c in cohorts}) != len(cohorts):
        raise ResearchError('invalid_cohort')
    parts = partition_records(records, protocol)  # validates ALL native/scenario copies before filtering
    output = {}
    for cohort, labels in sorted(zip(cohorts, metadata), key=lambda item: item[0].cohort_id):
        selected = {name: tuple(r for r in getattr(parts, name) if _matches(r, cohort, labels))
                    for name in _PARTITIONS}
        rows = tuple(r for name in _PARTITIONS for r in selected[name])
        holdout = selected['holdout']
        issues = quality_for_cohort(quality, cohort, protocol)
        expected, _, _ = _expected(quality, cohort)
        blocks = _cohort_blocks(holdout, cohort, protocol)
        boot = bootstrap_expectancy(blocks, protocol)
        scenarios = {}
        for key, group in sorted(blocks.groups.items()):
            scenario = group['dimensions']['scenario']
            scenarios[scenario] = _scenario_report(group, key, boot, protocol,
                any(r.scenario == scenario for r in holdout))
        baseline, stress = scenarios['baseline'], scenarios['stress']
        reasons = set()
        if any(i.severity == 'blocking' for i in issues):
            reasons.add('blocking_quality')
        if not _primaries_ready(cohort, labels, protocol):
            reasons.add('unresolved_primary_series')
        # Supplied invalid observations cannot be removed to manufacture a clean
        # original sample, even if a particular bootstrap draw misses their week.
        if any(_closed_reason(r) is not None for r in holdout if r.trade.status == 'closed'):
            reasons.add('invalid_original_sample')
        if blocks.ambiguous_record_ids:
            reasons.add('ambiguous_entry_week')
        reasons.update(baseline['reasons'])
        classification = 'inconclusive'
        if not reasons:
            upper, lower = baseline['interval']['upper_r'], baseline['interval']['lower_r']
            if _finite(upper) and upper < 0:
                classification = 'unfavorable'
            else:
                if {r.trade.record_id for r in holdout if r.scenario == 'baseline'} != {
                        r.trade.record_id for r in holdout if r.scenario == 'stress'}:
                    reasons.add('scenario_record_mismatch')
                reasons.update(stress['reasons'])
                stress_lower = stress['interval']['lower_r']
                if not reasons and _finite(lower) and lower > 0 and _finite(stress_lower) and stress_lower > 0:
                    classification = 'favorable_conditional'
                elif not reasons:
                    reasons.add('bounds_not_strictly_decisive')
        output[cohort.cohort_id] = dict(declaration=to_jsonable(cohort), classification=classification,
            reasons=sorted(reasons), quality_issues=to_jsonable(issues), expected_jobs=expected,
            denominators=_denominators(rows, holdout, expected, scenarios),
            partitions={name: dict(native_count=len(_native(values)), observation_count=len(values),
                observation_ids=[[r.scenario, r.trade.record_id] for r in values]) for name, values in selected.items()},
            scenarios=scenarios,
            descriptive_by_entry_year_utc=to_jsonable(summarize(rows,
                group_by=('strategy', 'variant_id', 'scenario', 'path', 'entry_year_utc'))),
            limitations=['scenario_cost_assumptions_not_execution_guarantees', 'not_funded_portfolio_equity',
                'trade_weighted_r_may_be_concentrated_by_series', 'exploratory_selection_not_authenticated_preregistration',
                'no_live_authorization'])
    return EvaluationResult(output)
