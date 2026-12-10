"""Read-only summary adapter for the DST Shadow dashboard."""
from datetime import timedelta
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from typing import Any
import zlib

from services.dst_shadow_filters import CANDIDATES, broker_time, load_manifest
from services.storage.dst_shadow_store import DstShadowStore, KINDS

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


def _latest_capture(store: DstShadowStore, connection: sqlite3.Connection) -> str | None:
    """Read recent stream heads, decompressing at most one valid snapshot per stream."""
    latest = None
    stream_count = connection.execute(
        """SELECT COUNT(*) FROM (
               SELECT json_extract(identity, '$[0]'),
                      json_extract(identity, '$[1]'),
                      json_extract(identity, '$[2]')
               FROM records WHERE kind='batch'
               GROUP BY 1, 2, 3
           )"""
    ).fetchone()[0]
    if not stream_count:
        return None
    cursor = connection.execute(
        "SELECT identity, payload FROM records WHERE kind='batch' ORDER BY id DESC"
    )
    resolved_streams = set()
    while rows := cursor.fetchmany(100):
        for row in rows:
            identity = json.loads(row['identity'])
            if (not isinstance(identity, list) or len(identity) != 4
                    or not all(isinstance(value, str) and value for value in identity[:3])):
                raise ValueError('Shadow archive has an invalid batch identity')
            stream = tuple(identity[:3])
            if stream in resolved_streams:
                continue
            batch = json.loads(row['payload'])
            snapshot_id = batch.get('snapshot_id') if isinstance(batch, dict) else None
            if not snapshot_id:
                raise ValueError('Shadow archive batch is missing its snapshot')
            try:
                snapshot = store.read_snapshot(snapshot_id, connection)
            except (KeyError, ValueError, json.JSONDecodeError, zlib.error) as exc:
                raise ValueError('Shadow archive contains an invalid snapshot') from exc
            bars = snapshot.get('bars') if isinstance(snapshot, dict) else None
            last_bar = bars[-1] if isinstance(bars, list) and bars else None
            try:
                stamp = broker_time(last_bar.get('time')) if isinstance(last_bar, dict) else None
            except (TypeError, ValueError):
                stamp = None
            if stamp is None:
                continue
            resolved_streams.add(stream)
            if latest is None or stamp > latest:
                latest = stamp
        if len(resolved_streams) >= stream_count:
            break
    return latest.isoformat(timespec='seconds') if latest else None


def _coverage(connection: sqlite3.Connection, path: Path) -> dict[str, Any]:
    counts = dict(connection.execute('SELECT kind,COUNT(*) FROM records GROUP BY kind').fetchall())
    snapshots = connection.execute('SELECT COUNT(*) FROM snapshots').fetchone()[0]
    paths = (path, Path(str(path) + '-wal'))
    return {
        'records': {kind: counts.get(kind, 0) for kind in KINDS},
        'snapshots': snapshots,
        'bytes': sum(item.stat().st_size for item in paths if item.exists()),
    }


def _canonical_summary(connection: sqlite3.Connection) -> tuple[int, dict[str, dict[str, int]]]:
    aggregates = []
    for candidate in CANDIDATES:
        for decision in _DECISIONS:
            aggregates.append(
                "COALESCE(SUM(CASE WHEN json_extract(r.payload, "
                f"'$.decisions.{candidate}') = '{decision}' THEN 1 ELSE 0 END), 0) "
                f'AS {candidate}_{decision}'
            )
    row = connection.execute(
        """WITH canonical AS (
               SELECT MIN(id) AS id FROM records
               WHERE kind='observation' GROUP BY identity
           )
           SELECT COUNT(*) AS canonical_observations, """ + ', '.join(aggregates) + """
           FROM records r JOIN canonical c ON c.id = r.id"""
    ).fetchone()
    decisions = _empty_decisions()
    for candidate in CANDIDATES:
        for decision in _DECISIONS:
            decisions[candidate][decision] = row[f'{candidate}_{decision}']
    return row['canonical_observations'], decisions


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
        with closing(_read_only_connection(path)) as connection, connection:
            connection.execute('BEGIN')
            base_coverage = _coverage(connection, path)
            latest_capture_at = _latest_capture(store, connection)
            canonical_observations, decisions = _canonical_summary(connection)
            rows = connection.execute(
                """SELECT id, payload, recorded_at FROM records
                   WHERE kind='observation'
                     AND id IN (SELECT MIN(id) FROM records WHERE kind='observation' GROUP BY identity)
                     AND id > ?
                   ORDER BY id LIMIT ?""",
                (after_id, limit + 1),
            ).fetchall()
        has_more = len(rows) > limit
        page = []
        for row in rows[:limit]:
            payload = json.loads(row['payload'])
            if not isinstance(payload, dict):
                raise ValueError('Shadow archive has a malformed observation payload')
            nested = {}
            for key in ('features', 'decisions', 'unknown_reasons'):
                value = payload.get(key, {})
                if not isinstance(value, dict):
                    raise ValueError(f'Shadow archive observation {key} must be an object')
                nested[key] = value
            page.append({
                'id': row['id'],
                'symbol': payload.get('symbol'),
                'timeframe': payload.get('timeframe'),
                'entry_time': payload.get('entry_time'),
                'direction': payload.get('direction'),
                'trade_id': payload.get('trade_id'),
                'features': nested['features'],
                'decisions': nested['decisions'],
                'unknown_reasons': nested['unknown_reasons'],
                'recorded_at': row['recorded_at'],
            })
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
