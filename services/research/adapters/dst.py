"""Offline normalization of the native DEMA/Supertrend replay.

The supplied history defines initialization. It is never truncated/restarted at
evaluation boundaries, and the native fills/exit policy are not reimplemented.
"""
from collections import Counter
from collections.abc import Mapping
from datetime import datetime, timezone
import math
from pathlib import Path

from services import dema_supertrend_indicators as native

from ..contracts import (
    AdapterInput, AdapterResult, Config, DataRequirements, EventTime, QualityIssue,
    QualityScope, ResearchError, TIMEFRAME_SECONDS, TradeRecord, fingerprint,
)
from ..validation import validate_bar


def _resolve(config: Config) -> dict:
    resolved = dict(timeframe='M15', dema_length=200, atr_period=12,
                    atr_multiplier=3.0, exit_mode='flip', min_hold_bars=0)
    if not isinstance(config, Mapping):
        raise ResearchError('invalid_config', 'DST parameters must be a mapping')
    if set(config) - resolved.keys():
        raise ResearchError('unknown_fields', 'unknown DST parameter')
    resolved.update(config)
    tf = resolved['timeframe']
    if not isinstance(tf, str) or tf not in TIMEFRAME_SECONDS:
        raise ResearchError('unsupported_timeframe', 'DST requires M5, M15, H1 or H4')
    for name, minimum in (('dema_length', 1), ('atr_period', 1), ('min_hold_bars', 0)):
        if type(resolved[name]) is not int or resolved[name] < minimum:
            raise ResearchError('invalid_config', f'{name} requires an integer >= {minimum}')
    multiplier = resolved['atr_multiplier']
    try:
        valid = (type(multiplier) in (int, float)
                 and math.isfinite(multiplier) and multiplier > 0)
    except OverflowError:
        valid = False
    if not valid:
        raise ResearchError('invalid_config', 'atr_multiplier requires a finite positive number')
    resolved['atr_multiplier'] = float(multiplier)
    if resolved['exit_mode'] not in ('flip', 'stop_only'):
        raise ResearchError('invalid_config', 'unknown DST exit policy')
    return resolved


def _context_count(config):
    return max(2 * config['dema_length'] - 1, config['atr_period'])


def _finite(value):
    return value is not None and math.isfinite(value)


class DSTAdapter:
    strategy_id = 'dst'
    version = '1'

    def requirements(self, config: Config) -> DataRequirements:
        resolved = _resolve(config)
        return DataRequirements((resolved['timeframe'],), (),
                                {resolved['timeframe']: _context_count(resolved)},
                                0, 0, ('native',))

    def implementation_files(self) -> tuple[Path, ...]:
        return (Path(__file__).resolve(), Path(native.__file__).resolve())

    def run(self, data: AdapterInput, config: Config) -> AdapterResult:
        resolved = _resolve(config)
        tf = resolved['timeframe']
        series = data.series.get(tf)
        if series is None:
            raise ResearchError('missing_series', f'DST requires {tf}; no fallback')
        duration = TIMEFRAME_SECONDS[tf]
        if (type(data.data_end_utc) is not int
                or data.evaluation.end > data.data_end_utc):
            raise ResearchError('invalid_data_end', 'evaluation exceeds closed-data watermark')
        if series.coverage.key != series.key:
            raise ResearchError('invalid_series', 'coverage belongs to another series')

        rows, opens_by_label = [], {}
        previous = None
        context = 0
        for bar in series.bars:
            try:
                validate_bar(bar)
            except ResearchError as exc:
                if exc.code == 'ohlc_envelope':
                    raise ResearchError('invalid_ohlc', 'DST input has an invalid envelope') from exc
                raise
            opened = bar.open_time_utc
            if previous is not None and opened <= previous:
                raise ResearchError('invalid_series', 'DST requires ordered unique bar opens')
            if opened % duration:
                raise ResearchError('unaligned_timestamp', 'DST requires the declared UTC grid')
            if opened + duration > data.data_end_utc:
                raise ResearchError('unclosed_bar', 'DST only consumes closed bars')
            context += opened + duration <= data.evaluation.start
            try:
                # UTC-naive is only the native engine's label format, not a
                # broker-local clock or a call to the machine's local timezone.
                label = datetime.fromtimestamp(opened, timezone.utc).replace(tzinfo=None).isoformat()
            except (ValueError, OverflowError, OSError) as exc:
                raise ResearchError('invalid_timestamp', 'timestamp outside native datetime range') from exc
            rows.append(dict(time=label, open=bar.open, high=bar.high, low=bar.low, close=bar.close))
            opens_by_label[label] = opened
            previous = opened
        required = _context_count(resolved)
        if context < required:
            raise ResearchError('insufficient_context', 'DST initialization is not convergence',
                                {'required': required, 'observed': context, 'timeframe': tf})

        replay = native.run_backtest(rows, symbol=data.symbol, **{
            k: v for k, v in resolved.items() if k != 'timeframe'})
        records = tuple(self._normalize(trade, data, series.key, duration, opens_by_label)
                        for trade in replay['trades'])
        counters = Counter(dict(records=len(records), eligible=0, carry_in=0, outside=0,
                                closed=0, open=0, invalid=0))
        for record in records:
            counters[record.status] += 1
            counters[record.sample_status] += 1
        coverage = series.coverage
        replay_start = series.bars[0].open_time_utc
        replay_end = series.bars[-1].open_time_utc + duration
        # Completeness is scoped to the report, not a newer input watermark.
        # Every consumed context/tail bar can influence the continuous replay.
        dependency_errors = []
        if (coverage.requested.start > data.evaluation.start
                or coverage.requested.end < data.evaluation.end):
            dependency_errors.append('evaluation_outside_coverage')
        if coverage.requested.start > replay_start or coverage.requested.end < replay_end:
            dependency_errors.append('replay_outside_coverage')
        if coverage.closed_at_utc < data.evaluation.end:
            dependency_errors.append('evaluation_beyond_closed_at')
        if coverage.closed_at_utc < replay_end:
            dependency_errors.append('replay_beyond_closed_at')
        quality = ()
        if coverage.status != 'complete' or dependency_errors:
            quality = (QualityIssue('incomplete_coverage', 'blocking',
                {'status': coverage.status, 'reasons': coverage.reasons,
                 'errors': coverage.errors, 'dependency_errors': tuple(dependency_errors),
                 'coverage_requested': coverage.requested,
                 'coverage_closed_at_utc': coverage.closed_at_utc,
                 'evaluation': data.evaluation,
                 'replay_start_utc': replay_start, 'replay_end_utc': replay_end},
                QualityScope(series=series.key, strategy_id=self.strategy_id,
                             variant_id=data.variant_id, path='native')),)
        return AdapterResult(records, {
            'resolved_config': resolved,
            'continuous_replay': True,
            'initialization': {'required_context_bars': required, 'observed_context_bars': context,
                               'first_bar_utc': series.bars[0].open_time_utc,
                               'convergence': 'not_claimed'},
            'data_end_utc': data.data_end_utc,
            'tail_policy': 'no_forced_liquidation; new tail decisions excluded',
            'native_reference_format': 'bar-open UTC label|direction',
            'fill_policy': 'native prices; no observed intrabar execution order',
        }, dict(counters), quality)

    def _normalize(self, trade, data, key, duration, opens_by_label):
        opened = opens_by_label[trade['entry_time']]
        entry_time = opened + duration
        entry_event = EventTime(entry_time, entry_time)
        exit_event = None
        exit_time = None
        native_status = trade['exit_reason']
        status = 'open' if native_status == 'end_of_data' else 'closed'
        if trade['exit_time'] is not None:
            exit_open = opens_by_label[trade['exit_time']]
            if native_status == 'stop_loss':
                exit_event = EventTime(exit_open, exit_open + duration)
            else:
                exit_time = exit_open + duration
                exit_event = EventTime(exit_time, exit_time)

        if entry_time < data.evaluation.start:
            if exit_event is not None and exit_event.upper_utc < data.evaluation.start:
                sample_status, reason = 'outside', 'context_trade'
            else:
                sample_status, reason = 'carry_in', 'pre_evaluation_decision'
        elif entry_time >= data.evaluation.end:
            sample_status, reason = 'outside', 'tail_decision'
        else:
            sample_status, reason = 'eligible', None

        entry, stop, exit_price = (trade['entry_price'], trade['stop_loss'], trade['exit_price'])
        gross_r = trade['profit_r'] if status == 'closed' else None
        if (not _finite(entry) or not _finite(stop)
                or not math.isfinite(abs(entry - stop)) or abs(entry - stop) == 0):
            status, reason, gross_r = 'invalid', 'invalid_risk', None
        elif status == 'closed' and (not _finite(exit_price) or not _finite(gross_r)):
            status, reason, gross_r = 'invalid', 'invalid_result', None
        opportunity = fingerprint(['dst-opportunity-v1', key, opened, trade['direction']])
        record_id = fingerprint(['dst-record-v1', key, opportunity, data.variant_id, 'native'])
        return TradeRecord(
            record_id=record_id, opportunity_id=opportunity, strategy_id=self.strategy_id,
            variant_id=data.variant_id, path='native', series=key, direction=trade['direction'],
            decision_time_utc=entry_time, entry_time_utc=entry_time, exit_time_utc=exit_time,
            decision_event=entry_event, entry_event=entry_event, exit_event=exit_event,
            entry=entry if _finite(entry) else None, initial_stop=stop if _finite(stop) else None,
            exit=exit_price if _finite(exit_price) else None, status=status,
            native_status=native_status, sample_status=sample_status, reason=reason, gross_r=gross_r,
            tags={'session': trade['session'], 'killzone': trade['killzone']},
            native_reference=f"{trade['entry_time']}|{trade['direction']}",
        )
