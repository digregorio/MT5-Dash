"""Offline DST partition and secondary simulation, with separate trade sets."""
from collections import Counter
from copy import deepcopy

from services.dema_supertrend_indicators import signal_series
from services.dema_supertrend_tracker import DemaSupertrendTracker
from services.dst_shadow_filters import (CANDIDATES, broker_time, classify, feature_series, finite,
                                         trade_identity)

VARIANTS = ('baseline', *CANDIDATES)
FINANCIAL = ('entry_time', 'symbol', 'timeframe', 'direction', 'entry_price', 'stop',
             'exit_time', 'exit_price', 'exit_reason', 'profit_r')


def financial_state(trade):
    return tuple(trade.get(k) for k in FINANCIAL) if trade else None


class _ReplayTracker(DemaSupertrendTracker):
    @staticmethod
    def get_value(key, default):
        return default

    def __init__(self, symbol, timeframe, initial_open=None, last_bar=None):
        super().__init__(self)
        self.key = f'{symbol}|{timeframe}'
        if last_bar is not None:
            self.last_bar[self.key] = last_bar
        if initial_open:
            trade = deepcopy(initial_open)
            self.trades.append(trade)
            self.open[self.key] = trade
            # Local IDs have no authority across streams. Avoid collision with
            # the inherited position within this simulation, too.
            id_ = str(trade.get('id'))
            if id_.startswith('dst-') and id_[4:].isdigit():
                self._seq = int(id_[4:])

    def _persist(self):
        pass


def _apply(tracker, symbol, timeframe, sig, variant, decisions):
    decision = decisions.get(variant, 'unknown')
    if variant != 'baseline' and sig.get('entry_armed') and decision == 'rejected':
        sig = dict(sig, entry_armed=False)
    events = tracker.process_signal(symbol, timeframe, sig)
    for kind, trade in events:
        if kind == 'opened' and variant != 'baseline' and decision == 'unknown':
            trade['replay_entry'] = 'fail_open_unknown'
    return events


def _signal_key(sig):
    return sig.get('time'), 'long' if sig.get('trend') == 1 else 'short'


def replay_signals(signals, observations, *, symbol, timeframe, variant='baseline', initial_open=None):
    if variant not in VARIANTS:
        raise ValueError('Invalid replay variant')
    decisions = {(o['entry_time'], o['direction']): o['decisions'] for o in observations
                 if o.get('symbol', symbol) == symbol and o.get('timeframe', timeframe) == timeframe}
    tracker = _ReplayTracker(symbol, timeframe, initial_open)
    for sig in signals:
        _apply(tracker, symbol, timeframe, sig, variant, decisions.get(_signal_key(sig), {}))
    return tracker.trades


def _exit_times(trade):
    entry = broker_time(trade.get('entry_time'))
    exit_ = broker_time(trade.get('exit_time')) if trade.get('exit_price') is not None else None
    if exit_ is not None and exit_ < entry:
        raise ValueError('Exit precedes entry')
    return entry, exit_


def period_status(trade, start, end):
    try:
        entry, exit_ = _exit_times(trade)
    except ValueError:
        return 'invalid_timestamp'
    if entry >= end:
        return 'after_holdout'
    if entry < start and exit_ is not None and exit_ < start:
        return 'before_holdout'
    if entry < start or (exit_ is not None and exit_ >= end):
        return 'boundary_crossing'
    if exit_ is None:
        return 'open_at_end'
    if trade.get('excluded'):
        return 'excluded'
    price, stop = trade.get('entry_price'), trade.get('stop')
    if (not all(finite(v) for v in (price, stop, trade.get('exit_price'), trade.get('profit_r')))
            or not finite(price - stop) or not (trade.get('direction') == 'long' and stop < price
                                                or trade.get('direction') == 'short' and stop > price)):
        return 'invalid_r'
    return 'eligible'


def partition_baseline(trades, observations, manifest):
    start, end = map(broker_time, manifest['holdout'])
    groups = {c: {k: [] for k in ('kept', 'rejected', 'unknown')} for c in CANDIDATES}
    first = {}
    for obs in observations:
        if (obs.get('experiment_id') == manifest['experiment_id'] and obs.get('manifest_sha256') == manifest['manifest_sha256']
                and obs.get('schema_version') == manifest['schema_version']):
            first.setdefault((obs.get('source_instance_id'), trade_identity(obs)), obs)
    excluded, missing = Counter(), Counter()
    eligible = 0
    universe = {s.casefold() for s in manifest['symbols']}
    for trade in trades:
        reason = period_status(trade, start, end)
        if reason == 'eligible':
            if (trade.get('protocol_mismatch') or trade.get('timeframe') != manifest['dst']['timeframe']
                    or str(trade.get('symbol')).casefold() not in universe):
                reason = 'protocol_mismatch'
            elif trade.get('clock_ambiguous'):
                reason = 'ambiguous_clock'
        if reason != 'eligible':
            excluded[reason] += 1
            continue
        eligible += 1
        row = first.get((trade.get('source_instance_id'), trade_identity(trade)))
        for c in CANDIDATES:
            decision = row.get('decisions', {}).get(c, 'unknown') if row else 'unknown'
            if decision not in groups[c]:
                decision = 'unknown'
            groups[c][decision].append(trade)
            if decision == 'unknown':
                missing[c] += 1
    return dict(eligible=eligible, groups=groups, exclusions=dict(excluded), unknown_features=dict(missing))


def _event_fingerprint(events):
    return [(kind, financial_state(dict(t, exit_time=None, exit_price=None, exit_reason='open', profit_r=0.0)
                                  if kind == 'opened' else t)) for kind, t in events]


def replay_batches(batches, snapshots, manifest):
    start, end = map(broker_time, manifest['holdout'])
    trackers, previous, issues = {}, {}, set()
    seen = set()
    for batch in batches:
        symbol, tf, sid = (batch[k] for k in ('symbol', 'timeframe', 'snapshot_id'))
        stream = (symbol, tf)
        stream_name = f'{symbol}|{tf}'
        if (*stream, sid) in seen:
            if batch.get('expected_events'):
                issues.add(f'{stream_name}: repeated_window_with_events')
            continue
        seen.add((*stream, sid))
        if not batch.get('compatible', True):
            issues.add(f'{stream_name}: protocol_mismatch')
            continue
        try:
            window = snapshots[sid]
            data, signals = window['bars'], window['signals']
            times = [broker_time(b['time']) for b in data]
            if not times or len(data) != len(signals) or any(a >= b for a, b in zip(times, times[1:])):
                raise ValueError('Unordered or misaligned snapshot')
            if any(s.get('ready') and s.get('time') != b['time'] for b, s in zip(data, signals)):
                raise ValueError('Signal timestamp not aligned to snapshot')
            before = batch['before']
            last = before.get('last_bar')
            if stream not in trackers:
                if last is not None and broker_time(last) >= start:
                    issues.add(f'{stream_name}: missing_initial_coverage')
                trackers[stream] = {v: _ReplayTracker(symbol, tf, before.get('open'), last) for v in VARIANTS}
            variants = trackers[stream]
            control = variants['baseline']
            old = previous.get(stream)
            if old and times[-1] <= old:
                issues.add(f'{stream_name}: revised_or_regressing_window')
            previous[stream] = max(old, times[-1]) if old is not None else times[-1]
            if last != control.last_bar.get(stream_name) or financial_state(before.get('open')) != financial_state(control.open.get(stream_name)):
                issues.add(f'{stream_name}: checkpoint_discontinuity')
            if last is not None and broker_time(last) < times[0]:
                issues.add(f'{stream_name}: checkpoint_outside_window')
            if last is not None and broker_time(last) >= end:
                continue
            selected = [(i, s, times[i]) for i, s in enumerate(signals) if
                        (i == len(signals) - 1 if last is None else str(s.get('time') or '') > last)]
            needs_features = any(s.get('entry_armed') and start <= stamp < end for _, s, stamp in selected)
            features = feature_series(data, signals) if needs_features else []
            control_events = []
            for i, signal, stamp in selected:
                if stamp >= end:
                    break
                gated = start <= stamp and signal.get('entry_armed')
                decision = classify(features[i], manifest) if gated else {}
                for v, tracker in variants.items():
                    events = _apply(tracker, symbol, tf, signal, v if gated else 'baseline', decision)
                    if v == 'baseline':
                        control_events.extend(events)
            if 'expected_events' in batch:
                expected = [(k, t) for k, t in batch['expected_events']
                            if broker_time(t['entry_time' if k == 'opened' else 'exit_time']) < end]
                if _event_fingerprint(control_events) != _event_fingerprint(expected):
                    issues.add(f'{stream_name}: event_parity_mismatch')
        except (KeyError, ValueError, TypeError, ArithmeticError) as exc:
            issues.add(f'{stream_name}: invalid_snapshot_or_checkpoint ({exc})')
    trades = {v: [t for variants in trackers.values() for t in variants[v].trades] for v in VARIANTS}
    baseline_keys = {trade_identity(t)[:4] for t in trades['baseline']}
    replay_only = {v: sum(trade_identity(t)[:4] not in baseline_keys for t in trades[v]) for v in CANDIDATES}
    return dict(trades=trades, replay_only=replay_only, issues=sorted(issues),
                last_bars={f'{s}|{tf}': t.isoformat() for (s, tf), t in previous.items()})


def development_replay(data, symbol, manifest):
    """One window per development close; pre-period inputs only warm signals."""
    start, end = map(broker_time, manifest['development'])
    dst = manifest['dst']
    trackers = {v: _ReplayTracker(symbol, dst['timeframe']) for v in VARIANTS}
    features = []
    for i, bar in enumerate(data):
        stamp = broker_time(bar['time'])
        if stamp >= end:
            break
        if stamp < start or i + 1 < dst['min_bars']:
            continue
        window = data[max(0, i + 1 - dst['window']):i + 1]
        signals = signal_series(window, dema_length=dst['dema_length'], atr_period=dst['atr_period'],
                                atr_multiplier=dst['atr_multiplier'])
        sig = signals[-1]
        decisions = {}
        if sig.get('entry_armed'):
            values = feature_series(window, signals)[-1]
            decisions = classify(values, manifest)
            features.append(dict(time=bar['time'], **values))
        for v, tracker in trackers.items():
            _apply(tracker, symbol, dst['timeframe'], sig, v, decisions)
    return dict(signal_features=features, trades={v: t.trades for v, t in trackers.items()})
