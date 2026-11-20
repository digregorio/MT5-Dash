"""Fail-open instrumentation for already-produced DST windows and paper trades."""
from copy import deepcopy
import logging
from pathlib import Path
from typing import Any

from services.dst_shadow_filters import (Bar, Signal, Trade, Manifest, build_observation,
                                         feature_series, finite, load_manifest)
from services.storage.dst_shadow_store import DstShadowStore

logger = logging.getLogger(__name__)


def checkpoint(tracker, symbol, timeframe):
    key = f'{symbol}|{timeframe}'
    return deepcopy(dict(last_bar=tracker.last_bar.get(key), open=tracker.open.get(key)))


def json_safe(value):
    """Copy an input with explicit loss markers for non-JSON numeric values."""
    if isinstance(value, dict):
        return {k: json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    if type(value) is float and not finite(value):
        return {'nonfinite': str(value)}
    return value


def capture_batch(*, store: DstShadowStore, tracker: Any, manifest: Manifest, symbol: str, timeframe: str,
                  bars: list[Bar], signals: list[Signal], before: dict, events: list[tuple[str, Trade]],
                  broker_clock: dict, compatible: bool = True) -> dict:
    result = dict(counts=dict(events=0, observations=0), snapshot_id=None, errors=[])
    errors = result['errors']
    try:
        compatible = (compatible and timeframe == manifest['dst']['timeframe']
                      and symbol.casefold() in {s.casefold() for s in manifest['symbols']}
                      and manifest['dst']['min_bars'] <= len(bars) <= manifest['dst']['window'])
        copied_events = []
        for kind, value in events:
            trade = json_safe(value)
            if kind == 'opened':
                # process_bars returns live refs: a later bar of this very batch
                # may already have closed the position. Reconstruct its open state.
                trade.update(exit_time=None, exit_price=None, exit_reason='open', profit_r=0.0)
                trade.pop('shadow_filter', None)
            copied_events.append((kind, trade))
        snapshot_id = store.append_batch(dict(symbol=symbol, timeframe=timeframe, compatible=compatible,
                                              broker_clock=json_safe(broker_clock), before=json_safe(before),
                                              snapshot=json_safe(dict(bars=bars, signals=signals)), events=copied_events))
        result['snapshot_id'] = snapshot_id
        result['counts']['events'] = len(copied_events)
        opens = [t for kind, t in copied_events if kind == 'opened']
        if not opens:
            return result
        indexed = {}
        failure = 'protocol_mismatch'
        if compatible:
            try:
                values = feature_series(bars, signals)
                for sig, features in zip(signals, values):
                    if sig.get('ready') and sig.get('trend') in (-1, 1):
                        key = sig.get('time'), 'long' if sig['trend'] == 1 else 'short'
                        indexed[key] = features if key not in indexed else {'reason': 'ambiguous_entry_bar'}
                failure = 'missing_entry_bar'
            except Exception as exc:
                errors.append(f'features: {exc}')
                failure = 'feature_calculation_failed'
        for trade in opens:
            try:
                features = indexed.get((trade.get('entry_time'), trade.get('direction')), {'reason': failure})
                row = build_observation(trade, features, manifest, source_instance_id=store.source_instance_id,
                                        snapshot_id=snapshot_id)
                store.append_observation(row)
                canonical = store.canonical_observation(row)
                result['counts']['observations'] += 1
            except Exception as exc:
                errors.append(f"observation {trade.get('id')}: {exc}")
                continue
            try:
                if not tracker.annotate(str(trade['id']), shadow_filter=dict(
                        experiment_id=row['experiment_id'], observation_id=str(canonical['id']),
                        schema_version=row['schema_version'])):
                    errors.append(f"annotation {trade['id']}: trade not found")
            except Exception as exc:
                errors.append(f"annotation {trade.get('id')}: {exc}")
    except Exception as exc:
        errors.append(f'batch: {exc}')
    return result


def capture_from_worker(worker: Any, *, symbol: str, timeframe: str, bars: list[Bar], signals: list[Signal],
                        before: dict, events: list[tuple[str, Trade]]) -> None:
    try:
        import config

        if not config.DST_SHADOW_FILTERS_ENABLED:
            return
        if not hasattr(worker, '_dst_shadow_archive'):
            manifest = load_manifest(config.DST_SHADOW_MANIFEST_PATH)
            ops_path = getattr(worker.store, 'path', None)
            archive_path = Path(config.DST_SHADOW_DB_PATH).resolve()
            if ops_path is not None:
                ops = Path(ops_path).resolve()
                if archive_path == ops or (archive_path.exists() and ops.exists() and archive_path.samefile(ops)):
                    raise ValueError('Shadow archive must be separate from the operational DB')
            worker._dst_shadow_archive = DstShadowStore(archive_path, manifest=manifest), manifest
        store, manifest = worker._dst_shadow_archive
        dst = manifest['dst']
        configured = [s.casefold() for s in config.DST_ALERT_SYMBOLS]
        expected = {s.casefold() for s in manifest['symbols']}
        compatible = (config.DST_BARS == dst['window'] and config.DST_MIN_BARS == dst['min_bars']
                      and config.DST_DEMA_LENGTH == dst['dema_length']
                      and len(configured) == len(expected) and set(configured) == expected)
        offset = getattr(worker, 'server_offset_hours', None)
        clock = dict(offset_hours=offset if finite(offset) else None, source='tick' if finite(offset) else 'unknown')
        result = capture_batch(store=store, tracker=worker._dst_tracker, manifest=manifest, symbol=symbol,
                               timeframe=timeframe, bars=bars, signals=signals, before=before, events=events,
                               broker_clock=clock, compatible=compatible)
        if result['errors']:
            logger.warning('DST shadow capture incomplete for %s %s: %s', symbol, timeframe, result['errors'])
    except Exception as exc:
        logger.warning('DST shadow capture unavailable (fail-open): %s', exc)
