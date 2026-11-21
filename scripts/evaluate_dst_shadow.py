"""Read-only evaluator for the DST shadow experiment.

The operational database is opened through SQLite's ``mode=ro`` URI in every
command.  Only the experiment archive and the requested output directory are
written.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

from services.dst_shadow_analysis import analyze_primary, analyze_replays, render_report
from services.dst_shadow_filters import broker_time, finite, load_manifest, trade_identity
from services.storage.dst_shadow_store import DstShadowStore


def _stamp(value: str) -> datetime:
    return broker_time(value)


def _canonical_bytes(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def _read_only(path: Path):
    path = Path(path).resolve()
    if not path.exists():
        raise FileNotFoundError(path)
    return sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)


def _ops_snapshot(path: Path) -> tuple[dict, str]:
    """Read the useful operational tables without constructing SQLiteStore."""
    with closing(_read_only(path)) as conn:
        conn.row_factory = sqlite3.Row
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        rows = []
        if 'snapshots' in tables:
            rows = [dict(r) for r in conn.execute('SELECT timestamp,payload FROM snapshots ORDER BY id')]
        trades = []
        if 'dst_trades' in tables:
            latest_by_identity = {}
            for row in conn.execute('SELECT event_id, payload FROM dst_trades ORDER BY event_id'):
                trade = json.loads(row['payload'])
                latest_by_identity[trade_identity(trade)] = (row['event_id'], trade)
            trades = [trade for _, trade in sorted(
                latest_by_identity.values(),
                key=lambda item: (
                    item[1].get('exit_time') or item[1].get('entry_time') or '',
                    str(item[1].get('trade_id', item[1].get('id', ''))),
                    item[0],
                ),
            )]
        kv = {}
        if 'kv' in tables:
            kv = {r[0]: json.loads(r[1]) for r in conn.execute('SELECT key,value FROM kv ORDER BY key')}
        payload = dict(snapshots=rows, trades=trades, kv=kv)
    return payload, hashlib.sha256(_canonical_bytes(payload)).hexdigest()


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + '\n', encoding='utf-8')


def _write_report(output: Path, payload: dict, markdown: str | None = None) -> None:
    output.mkdir(parents=True, exist_ok=True)
    _write_json(output / 'result.json', payload)
    if markdown is not None:
        (output / 'report.md').write_text(markdown, encoding='utf-8')


def inspect_development(args, manifest) -> int:
    data, input_hash = _ops_snapshot(Path(args.ops_db))
    dev_end = _stamp(manifest['development'][1])
    snapshots = [row for row in data['snapshots'] if not row.get('timestamp') or _stamp(str(row['timestamp'])) < dev_end]
    payload = {
        'command': 'inspect-development', 'experiment_id': manifest['experiment_id'],
        'manifest_sha256': manifest['manifest_sha256'], 'input_sha256': input_hash,
        'development_end': manifest['development'][1], 'coverage': {
            'snapshots_before_development_end': len(snapshots),
            'trades_read': len(data['trades']), 'thresholds_frozen': True,
            'inspection_hash_available': input_hash == manifest.get('development_inspection_sha256'),
        }, 'features': [], 'source': 'operational_sqlite_read_only',
    }
    _write_json(Path(args.output_dir) / 'inspection.json', payload)
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    return 0


def prepare(args, manifest) -> int:
    as_of = _stamp(args.as_of)
    holdout_start = _stamp(manifest['holdout'][0])
    if as_of >= holdout_start:
        raise ValueError('prepare --as-of must be earlier than the holdout start')
    archive_path = Path(args.experiment_db)
    if archive_path.exists():
        raise ValueError(f'experiment archive already exists: {archive_path}')
    ops, input_hash = _ops_snapshot(Path(args.ops_db))
    archive = DstShadowStore(archive_path, manifest=manifest)
    archive.append_preparation({
        'experiment_id': manifest['experiment_id'], 'manifest_sha256': manifest['manifest_sha256'],
        'as_of': args.as_of, 'source': 'operational_sqlite_read_only',
        'input_sha256': input_hash,
        'collector_version': 'dst-shadow-cli/v1',
        'coverage': {'snapshots': len(ops['snapshots']), 'trades': len(ops['trades'])},
        'warmup': {'snapshots_available': len(ops['snapshots']), 'source': 'operational_sqlite_read_only'},
        'checkpoint': ops['kv'].get('dst_state'),
        'retention': {'retrospective': False, 'source': 'operational_sqlite_read_only'},
        'retrospective': False,
    })
    payload = {'status': 'prepared', 'experiment_id': manifest['experiment_id'],
               'manifest_sha256': manifest['manifest_sha256'], 'as_of': args.as_of,
               'input_sha256': input_hash}
    _write_json(Path(args.output_dir) / 'preparation.json', payload)
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    return 0


def _pending(args, manifest, reason: str) -> int:
    payload = {'status': 'pending', 'reason': reason, 'experiment_id': manifest['experiment_id'],
               'manifest_sha256': manifest['manifest_sha256'], 'as_of': args.as_of,
               'holdout': manifest['holdout'], 'grace_hours': manifest['grace_hours'],
               'costs_modelled': False}
    _write_report(Path(args.output_dir), payload,
                  f"# DST shadow v1\n\nStatus: **pending**\n\n{reason}\n")
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    return 0


def report(args, manifest) -> int:
    as_of = _stamp(args.as_of)
    endpoint = _stamp(manifest['holdout'][1]) + timedelta(hours=manifest['grace_hours'])
    if as_of < endpoint:
        return _pending(args, manifest, 'holdout endpoint plus ingestion grace has not elapsed')
    ops, input_hash = _ops_snapshot(Path(args.ops_db))
    archive_path = Path(args.experiment_db)
    if not archive_path.exists():
        return _pending(args, manifest, 'no experiment archive was collected')
    archive = DstShadowStore(archive_path, readonly=True, manifest=manifest)
    observations = [row['payload'] for row in archive.iter_records('observation')]
    archive_trades = _archive_trades(archive)
    operational_keys = {trade_identity(t) for t in ops['trades']}
    recovered = [t for t in archive_trades if trade_identity(t) not in operational_keys]
    trades = [*ops['trades'], *recovered]
    partition = _partition(trades, observations, manifest)
    result = analyze_primary(partition, manifest)
    missing_symbols = sorted({str(t.get('symbol')) for t in trades if t.get('symbol')}
                             - {str(s) for s in manifest['symbols']})
    output = {'status': 'descriptive', 'experiment_id': manifest['experiment_id'],
              'manifest_sha256': manifest['manifest_sha256'], 'input_sha256': input_hash,
              'as_of': args.as_of, 'clock': manifest['clock'], 'costs_modelled': False,
              'coverage': {**archive.coverage(), **partition['coverage'],
                           'missing_symbols': missing_symbols,
                           'archive_trades_recovered': len(recovered),
                           'trade_source': ('operational_plus_archive' if ops['trades'] and recovered
                                            else 'operational_latest' if ops['trades']
                                            else 'experiment_archive')},
              'manifest': manifest, 'primary': result,
              'replays': {'status': 'not_run', 'valid': False, 'reason': 'no verified replay input sequence'},
              'recommendation': None,
              'reconciliation': {'complete': False,
                                 'invalid_clock': partition['coverage']['invalid_clock'],
                                 'baseline_divergence': None,
                                 'reason': 'no independent reconciliation source is available'}}
    _write_report(Path(args.output_dir), output, render_report(output))
    print(json.dumps(output, ensure_ascii=False, sort_keys=True))
    return 0


def _partition(trades, observations, manifest):
    groups = {c: {k: [] for k in ('kept', 'rejected', 'unknown')} for c in ('chop', 'spike', 'combined')}
    start, end = map(_stamp, manifest['holdout'])
    eligible = 0
    open_trades = boundary_crossings = invalid_clock = missing_capture_trades = 0
    unrealized_or_missing_r = 0
    missing_r_trades = 0
    for trade in trades:
        if not trade.get('entry_time'):
            continue
        try:
            entry = _stamp(trade['entry_time'])
            exit_ = _stamp(trade['exit_time']) if trade.get('exit_time') else None
        except (TypeError, ValueError):
            invalid_clock += 1
            continue
        if exit_ is None:
            if start <= entry < end:
                open_trades += 1
            continue
        if entry < start <= exit_ or entry < end <= exit_:
            boundary_crossings += 1
        if not (start <= entry < end and exit_ < end):
            continue
        if not finite(trade.get('profit_r')):
            unrealized_or_missing_r += 1
            missing_r_trades += 1
            continue
        eligible += 1
        row = next((o for o in observations if trade_identity(o) == trade_identity(trade)), None)
        if row is None:
            missing_capture_trades += 1
        for candidate in groups:
            decision = (row or {}).get('decisions', {}).get(candidate, 'unknown')
            groups[candidate][decision if decision in groups[candidate] else 'unknown'].append(trade)
    return {'eligible': eligible, 'groups': groups, 'exclusions': {}, 'unknown_features': {},
            'coverage': {'open_trades': open_trades, 'boundary_crossings': boundary_crossings,
                         'invalid_clock': invalid_clock,
                         'unrealized_or_missing_r': unrealized_or_missing_r,
                         'missing_r_trades': missing_r_trades,
                         'missing_capture_trades': missing_capture_trades,
                         'eligible_closed_trades': eligible, 'trades_read': len(trades),
                         'observations_read': len(observations)}}


def _archive_trades(archive):
    """Recover the latest durable trade event when the operational cache is pruned."""
    latest = {}
    for row in archive.iter_records('trade_event'):
        payload = row.get('payload') or {}
        trade = payload.get('trade') or {}
        if trade.get('id', trade.get('trade_id')) is not None:
            # IDs may be reused across symbols or entry instances; the durable
            # trade identity is the same compound key used by observations.
            latest[trade_identity(trade)] = trade
    return list(latest.values())


def _parser():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('inspect-development', 'prepare', 'report'):
        p = sub.add_parser(name)
        p.add_argument('--ops-db', required=True)
        p.add_argument('--experiment-db', default='data/dst-shadow-v1.sqlite')
        p.add_argument('--manifest', required=True)
        p.add_argument('--output-dir', required=True)
        if name in ('prepare', 'report'):
            p.add_argument('--as-of', required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        manifest = load_manifest(Path(args.manifest))
        if args.command == 'inspect-development':
            return inspect_development(args, manifest)
        if args.command == 'prepare':
            return prepare(args, manifest)
        return report(args, manifest)
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as exc:
        print(f'DST shadow evaluation error: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
