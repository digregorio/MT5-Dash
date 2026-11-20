"""Read-only summary adapter for the DST Shadow dashboard."""
from collections import Counter
from datetime import timedelta
import json
from pathlib import Path
import sqlite3
from typing import Any

from services.dst_shadow_filters import CANDIDATES, broker_time, load_manifest
from services.storage.dst_shadow_store import DstShadowStore

MAX_PAGE_SIZE = 100
DEFAULT_PAGE_SIZE = 25
_DECISIONS = ('kept', 'rejected', 'unknown')


def _empty_result(manifest: dict[str, Any], *, after_id: int, limit: int) -> dict[str, Any]:
    return {
        'available': False,
        'status': 'not_collected',
        'read_only': True,
        'protocol': _protocol(manifest),
        'phase': _phase(manifest, None),
        'rules': _rules(manifest),
        'coverage': {
            'records': {},
            'snapshots': 0,
            'bytes': 0,
            'canonical_observations': 0,
            'conflicts': 0,
            'latest_capture_at': None,
            'decisions': _empty_decisions(),
        },
        'observations': {'items': [], 'after_id': after_id, 'limit': limit, 'next_after_id': None},
    }


def _protocol(manifest: dict[str, Any]) -> dict[str, Any]:
    return {
        'experiment_id': manifest['experiment_id'],
        'schema_version': manifest['schema_version'],
        'clock': manifest['clock'],
        'development': manifest['development'],
        'holdout': manifest['holdout'],
        'grace_hours': manifest['grace_hours'],
    }


def _rules(manifest: dict[str, Any]) -> dict[str, Any]:
    thresholds = manifest['thresholds']
    return {
        'chop': {'feature': 'flips_last_50', 'operator': '>=', 'value': thresholds['chop']['value']},
        'spike': {'feature': 'atr_ratio', 'operator': '>', 'value': thresholds['spike']['value']},
        'combined': {'operator': 'OR', 'operands': ['chop', 'spike']},
        'dema_distance_atr': {'role': 'diagnostic_only'},
    }


def _empty_decisions() -> dict[str, dict[str, int]]:
    return {candidate: {decision: 0 for decision in _DECISIONS} for candidate in CANDIDATES}


def _phase(manifest: dict[str, Any], as_of: str | None) -> dict[str, Any]:
    if as_of is None:
        return {'key': 'indeterminate', 'as_of': None}
    try:
        current = broker_time(as_of)
        dev_start, dev_end = (broker_time(value) for value in manifest['development'])
        holdout_start, holdout_end = (broker_time(value) for value in manifest['holdout'])
    except (TypeError, ValueError):
        return {'key': 'indeterminate', 'as_of': None}
    grace_end = holdout_end + timedelta(hours=manifest['grace_hours'])
    if current < dev_start:
        key = 'preparation'
    elif current < dev_end:
        key = 'development'
    elif current < holdout_start:
        key = 'between_windows'
    elif current < holdout_end:
        key = 'holdout'
    elif current < grace_end:
        key = 'ingestion_grace'
    else:
        key = 'complete'
    return {'key': key, 'as_of': current.isoformat(timespec='seconds')}


def _read_only_connection(path: Path):
    uri = path.resolve().as_uri() + '?mode=ro'
    connection = sqlite3.connect(uri, uri=True, timeout=0.1)
    connection.row_factory = sqlite3.Row
    return connection


def _latest_capture(store: DstShadowStore) -> str | None:
    latest = None
    for row in store.iter_records('batch'):
        snapshot_id = row['payload'].get('snapshot_id')
        if not snapshot_id:
            continue
        try:
            snapshot = store.read_snapshot(snapshot_id)
            bars = snapshot.get('bars') or []
            stamp = broker_time(bars[-1].get('time')) if bars else None
        except (KeyError, TypeError, ValueError, OSError):
            continue
        if stamp is not None and (latest is None or stamp > latest):
            latest = stamp
    return latest.isoformat(timespec='seconds') if latest else None


def read_dashboard(*, db_path: Path, manifest_path: Path, after_id: int = 0,
                   limit: int = DEFAULT_PAGE_SIZE) -> dict[str, Any]:
    """Return a bounded, read-only dashboard view of the archive."""
    if type(after_id) is not int or after_id < 0:
        raise ValueError('after_id must be a non-negative integer')
    if type(limit) is not int or limit < 1:
        raise ValueError('limit must be a positive integer')
    limit = min(limit, MAX_PAGE_SIZE)
    path = Path(db_path).resolve()
    manifest = load_manifest(Path(manifest_path))
    if not path.is_file():
        return _empty_result(manifest, after_id=after_id, limit=limit)

    try:
        store = DstShadowStore(path, readonly=True, manifest=manifest)
        base_coverage = store.coverage()
        latest_capture_at = _latest_capture(store)
        decisions = _empty_decisions()
        canonical_observations = 0
        page = []
        has_more = False
        with _read_only_connection(path) as connection:
            cursor = connection.execute(
                """SELECT id, payload, recorded_at FROM records
                   WHERE kind='observation'
                     AND id IN (SELECT MIN(id) FROM records WHERE kind='observation' GROUP BY identity)
                   ORDER BY id"""
            )
            while rows := cursor.fetchmany(500):
                for row in rows:
                    canonical_observations += 1
                    payload = json.loads(row['payload'])
                    row_decisions = payload.get('decisions') or {}
                    for candidate in CANDIDATES:
                        decision = row_decisions.get(candidate)
                        if decision in _DECISIONS:
                            decisions[candidate][decision] += 1
                    if row['id'] <= after_id:
                        continue
                    if len(page) == limit:
                        has_more = True
                        break
                    page.append({
                        'id': row['id'],
                        'symbol': payload.get('symbol'),
                        'timeframe': payload.get('timeframe'),
                        'entry_time': payload.get('entry_time'),
                        'direction': payload.get('direction'),
                        'trade_id': payload.get('trade_id'),
                        'features': payload.get('features') or {},
                        'decisions': row_decisions,
                        'unknown_reasons': payload.get('unknown_reasons') or {},
                        'recorded_at': row['recorded_at'],
                    })
                if has_more:
                    break
        return {
            'available': True,
            'status': 'available',
            'read_only': True,
            'protocol': _protocol(manifest),
            'phase': _phase(manifest, latest_capture_at),
            'rules': _rules(manifest),
            'coverage': {
                **base_coverage,
                'canonical_observations': canonical_observations,
                'conflicts': base_coverage['records'].get('conflict', 0),
                'latest_capture_at': latest_capture_at,
                'decisions': decisions,
            },
            'observations': {
                'items': page,
                'after_id': after_id,
                'limit': limit,
                'next_after_id': page[-1]['id'] if has_more and page else None,
            },
        }
    except (sqlite3.Error, OSError, json.JSONDecodeError) as exc:
        raise ValueError('Shadow archive is invalid or unavailable') from exc
