"""Record-only descriptive R statistics, not funded equity or quality approval.

Mandatory experiment dimensions never collapse. Every series is reported first;
cross-series samples are explicitly exploratory and have no portfolio curve.
Missing observations block full-cohort means instead of selecting survivors.
"""
from collections import Counter
from collections.abc import Sequence
from datetime import datetime, timezone
from fractions import Fraction
import math

from .contracts import CostedTrade, EventTime, MetricsReport, ResearchError, canonical_json

_REQUIRED = ('strategy', 'variant_id', 'scenario', 'path')
_SERIES = ('source', 'broker_symbol', 'timeframe')
_ALLOWED = frozenset((*_REQUIRED, *_SERIES, 'canonical_symbol', 'asset_class',
                      'direction', 'entry_year_utc', 'session', 'killzone'))
_METRICS = ('wins', 'losses', 'breakeven', 'win_rate', 'payoff', 'expectancy_r',
            'profit_factor', 'total_r', 'max_drawdown_r')


def _finite(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _number(value):
    """Exact intermediate sums/ratios must not overflow strict JSON results."""
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except OverflowError:
        return None


def _put(result, name, value):
    result[name] = _number(value)
    if result[name] is None:
        result['undefined_reasons'][name] = 'unrepresentable_metric'


def _event(trade, name):
    event = getattr(trade, name+'_event')
    scalar = getattr(trade, name+'_time_utc')
    if scalar is not None and type(scalar) is not int:
        raise ResearchError('inconsistent_event_time')
    if event is None:
        return EventTime(scalar, scalar) if scalar is not None else None
    if scalar is not None and (event.lower_utc != scalar or event.upper_utc != scalar):
        raise ResearchError('inconsistent_event_time')
    return event


def _year(event):
    if event is not None:
        try:
            lower = datetime.fromtimestamp(event.lower_utc, timezone.utc).year
            upper = datetime.fromtimestamp(event.upper_utc, timezone.utc).year
            if lower == upper:
                return lower
        except (ValueError, OverflowError, OSError):
            pass
    return 'unknown'


def _label(value):
    return value if isinstance(value, str) and value else 'unknown'


def _dimensions(row):
    trade = row.trade
    return {
        'strategy': trade.strategy_id, 'variant_id': trade.variant_id,
        'scenario': row.scenario, 'path': trade.path,
        'source': trade.series.source_uid, 'broker_symbol': trade.series.broker_symbol,
        'timeframe': trade.series.timeframe,
        'direction': trade.direction if trade.direction in ('long', 'short') else 'unknown',
        'entry_year_utc': _year(_event(trade, 'entry')),
        **{name: _label(trade.tags.get(name)) for name in
           ('canonical_symbol', 'asset_class', 'session', 'killzone')},
    }


def _cost_reason(row):
    if row.scenario == 'gross_only':
        return 'gross_only'
    if row.cost_reason:
        return row.cost_reason
    if not _finite(row.trade.gross_r):
        return 'unknown_gross_r'
    if not _finite(row.cost_r) or not _finite(row.net_r) or row.cost_r < 0:
        return 'unknown_cost_or_net_r'
    rule = row.resolved_rule
    if rule is None or rule.scenario != row.scenario or rule.policy != 'entry_locked':
        return 'unverified_cost_rule'
    if any(not isinstance(v, str) or not v.strip()
           for v in (rule.rule_id, rule.instrument_hash, rule.rates.get('provenance'))):
        return 'incomplete_cost_provenance'
    # Stored gross/cost/net are independently rounded floats. Bound the error
    # by their operand ULPs, without a loose absolute or relative floor. Exact
    # fractions avoid overflow/cancellation while checking extreme finite R.
    gross, cost, net = (Fraction(str(v)) for v in (row.trade.gross_r, row.cost_r, row.net_r))
    tolerance = 4*sum(Fraction.from_float(math.ulp(v))
                      for v in (row.trade.gross_r, row.cost_r, row.net_r))
    if abs(gross-cost-net) > tolerance:
        return 'inconsistent_net_r'
    return None


def _curve(result, observations, *, pooled):
    if pooled:
        result['curve_order'] = 'not_applicable'
        result['undefined_reasons']['max_drawdown_r'] = 'pooled_trade_diagnostic'
        return
    known = [(row, value, _event(row.trade, 'exit')) for row, value in observations]
    missing = any(event is None for _, _, event in known)
    ordered = sorted((item for item in known if item[2] is not None),
                     key=lambda item: (item[2].upper_utc, item[0].trade.record_id))
    approximate = any(event.lower_utc != event.upper_utc for _, _, event in ordered)
    result['curve_order'] = ('incomplete_exit_chronology' if missing else
        'approximate_exit_upper_utc_record_id' if approximate else 'exact_exit_utc_record_id')
    cumulative = peak = drawdown = Fraction(0)
    points = []
    for row, value, event in ordered:
        cumulative += value
        peak = max(peak, cumulative)
        drawdown = max(drawdown, peak-cumulative)
        point = {'record_id': row.trade.record_id, 'exit_upper_utc': event.upper_utc,
                 'r': _number(value), 'cumulative_r': _number(cumulative)}
        if point['cumulative_r'] is None:
            point['undefined_reason'] = 'unrepresentable_metric'
        points.append(point)
    result['r_curve'] = points
    if missing:
        result['undefined_reasons']['max_drawdown_r'] = 'unknown_exit_time'
    else:
        _put(result, 'max_drawdown_r', drawdown)


def _performance(closed, basis, *, pooled):
    observations = []
    for row in closed:
        value = row.trade.gross_r if basis == 'gross' else row.net_r
        if _finite(value) and (basis == 'gross' or _cost_reason(row) is None):
            observations.append((row, Fraction(str(value))))
    result = dict.fromkeys(_METRICS)
    result.update(closed_count=len(closed), observed_count=len(observations),
                  undefined_reasons={}, r_curve=[], curve_order='not_available')
    if not closed or len(observations) != len(closed):
        reason = ('no_closed_trades' if not closed else
                  'incomplete_gross_coverage' if basis == 'gross' else 'incomplete_cost_coverage')
        result['undefined_reasons'] = dict.fromkeys(_METRICS, reason)
        return result
    values = [value for _, value in observations]
    wins, losses = [v for v in values if v > 0], [-v for v in values if v < 0]
    total = sum(values, Fraction(0))
    result.update(wins=len(wins), losses=len(losses), breakeven=values.count(0))
    _put(result, 'total_r', total)
    _put(result, 'expectancy_r', total/len(values))
    _put(result, 'win_rate', Fraction(len(wins), len(values)))
    if losses:
        _put(result, 'profit_factor', sum(wins, Fraction(0))/sum(losses))
    else:
        result['undefined_reasons']['profit_factor'] = 'no_losses'
    if wins and losses:
        _put(result, 'payoff', (sum(wins)/len(wins))/(sum(losses)/len(losses)))
    else:
        result['undefined_reasons']['payoff'] = (
            'no_wins_or_losses' if not wins and not losses else 'no_losses' if wins else 'no_wins')
    _curve(result, observations, pooled=pooled)
    return result


def _duration(closed):
    bounds = []
    reasons = Counter()
    for row in closed:
        entry, exit_ = _event(row.trade, 'entry'), _event(row.trade, 'exit')
        if entry is None or exit_ is None:
            reasons['unknown_trade_lifetime'] += 1
        elif exit_.upper_utc < entry.lower_utc:
            reasons['invalid_trade_duration'] += 1
        else:
            bounds.append((max(0, exit_.lower_utc-entry.upper_utc),
                           exit_.upper_utc-entry.lower_utc))
    result = {'closed': len(closed), 'known_closed': len(bounds),
              'exact_closed': sum(lo == hi for lo, hi in bounds),
              'mean_seconds': None, 'mean_lower_seconds': None, 'mean_upper_seconds': None,
              'undefined_reasons': {}, 'reasons': dict(sorted(reasons.items()))}
    if not closed or len(bounds) != len(closed):
        reason = 'no_closed_trades' if not closed else 'incomplete_duration_coverage'
        result['undefined_reasons'] = dict.fromkeys(
            ('mean_seconds', 'mean_lower_seconds', 'mean_upper_seconds'), reason)
    else:
        _put(result, 'mean_lower_seconds', Fraction(sum(lo for lo, _ in bounds), len(bounds)))
        _put(result, 'mean_upper_seconds', Fraction(sum(hi for _, hi in bounds), len(bounds)))
        if all(lo == hi for lo, hi in bounds):
            result['mean_seconds'] = result['mean_lower_seconds']
            if result['mean_seconds'] is None:
                result['undefined_reasons']['mean_seconds'] = 'unrepresentable_metric'
        else:
            result['undefined_reasons']['mean_seconds'] = 'interval_duration'
    return result


def _counts(values):
    return dict(sorted(Counter(values).items()))


def _summarize(rows, key, *, pooled=False):
    closed = [row for row in rows
              if row.trade.status == 'closed' and row.trade.sample_status == 'eligible']
    cost_reasons = Counter(reason for row in closed if (reason := _cost_reason(row)) is not None)
    known_cost = len(closed)-sum(cost_reasons.values())
    counts = dict.fromkeys(('records', 'opportunities', 'entries', 'closed', 'eligible_closed',
                           'open', 'not_entered', 'censored', 'no_data'), 0)
    counts.update(records=len(rows),
        opportunities=len({(row.trade.series, row.trade.opportunity_id) for row in rows}),
        entries=sum(_finite(row.trade.entry) for row in rows),
        closed=sum(row.trade.status == 'closed' for row in rows), eligible_closed=len(closed),
        censored=sum(row.trade.status == 'censored' or row.trade.sample_status == 'censored' for row in rows))
    for status in ('open', 'not_entered', 'no_data'):
        counts[status] = sum(row.trade.status == status for row in rows)
    return {
        'key': key, 'kind': 'pooled_trade_diagnostic' if pooled else 'series_metrics',
        'counts': counts, 'native_statuses': _counts(row.trade.native_status for row in rows),
        'statuses': _counts(row.trade.status for row in rows),
        'sample_statuses': _counts(row.trade.sample_status for row in rows),
        'reasons': _counts(row.trade.reason for row in rows if row.trade.reason),
        'cost_coverage': {'closed': len(closed), 'known_closed': known_cost,
            'fraction': known_cost/len(closed) if closed else None,
            'complete': bool(closed) and known_cost == len(closed),
            'reasons': dict(sorted(cost_reasons.items()))},
        'gross': _performance(closed, 'gross', pooled=pooled),
        'net': _performance(closed, 'net', pooled=pooled), 'duration': _duration(closed),
    }


def summarize(records: Sequence[CostedTrade], *, group_by: tuple[str, ...]) -> MetricsReport:
    """Summarize eligible closed trades, retaining all record lifecycle counts.

    ``by_symbol`` always includes source, broker symbol and timeframe even when
    not requested. A multi-series group of the requested dimensions is a separate
    diagnostic, never an independent instrument sample or portfolio. Unknown
    tags stay unknown. QualityIndex/failed jobs are not recoverable from records;
    this API deliberately makes no quality, holdout or confirmatory claim.
    """
    if not isinstance(group_by, tuple) or any(not isinstance(d, str) for d in group_by):
        raise ResearchError('invalid_grouping')
    if not set(_REQUIRED).issubset(group_by):
        raise ResearchError('unsafe_grouping', 'strategy, variant, scenario and path are required')
    if len(set(group_by)) != len(group_by) or not set(group_by).issubset(_ALLOWED):
        raise ResearchError('invalid_grouping')
    by_series, pooled_groups, seen = {}, {}, set()
    dimensions = tuple(dict.fromkeys((*group_by, *_SERIES)))
    for row in records:
        trade = row.trade
        identity = (trade.strategy_id, trade.variant_id, row.scenario, trade.path)
        if any(not isinstance(v, str) or not v.strip() for v in identity) or trade.path.lower() in ('all', '*'):
            raise ResearchError('unsafe_grouping', 'explicit experiment identities and paths required')
        duplicate = (*identity, trade.series, trade.record_id)
        if duplicate in seen:
            raise ResearchError('duplicate_metric_record')
        seen.add(duplicate)
        # Validate both fields even when chronology is not a requested dimension.
        for name in ('decision', 'entry', 'exit'):
            _event(trade, name)
        values = _dimensions(row)
        key = {d: values[d] for d in dimensions}
        requested = {d: values[d] for d in group_by}
        series_id, pool_id = canonical_json(key), canonical_json(requested)
        by_series.setdefault(series_id, (key, []))[1].append(row)
        pooled_groups.setdefault(pool_id, (requested, [], set()))[1].append(row)
        pooled_groups[pool_id][2].add(series_id)
    symbol_reports = [_summarize(rows, key) for _, (key, rows) in sorted(by_series.items())]
    diagnostics = []
    for _, (key, rows, series) in sorted(pooled_groups.items()):
        if len(series) > 1:
            report = _summarize(rows, key, pooled=True)
            report.update(observed_series=len(series), independent_instruments=None,
                          independence_reason='primary_series_not_selected')
            diagnostics.append(report)
    return MetricsReport({
        'scope': 'record_only_descriptive; no_quality_or_holdout_classification',
        'curve_semantics': 'normalized_trade_r; not_funded_portfolio_equity',
        'group_by': group_by, 'by_symbol': symbol_reports,
        'pooled_trade_diagnostic': diagnostics,
        'empty_sample': _summarize([], {}) if not by_series else None,
    })
