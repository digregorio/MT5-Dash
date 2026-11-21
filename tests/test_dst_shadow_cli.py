import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path

from scripts.evaluate_dst_shadow import main
from services.storage.sqlite_store import SQLiteStore
from services.storage.dst_shadow_store import DstShadowStore
from services.dst_shadow_filters import load_manifest


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / 'docs/experiments/dst-shadow-v1.manifest.json'


def ops_db(path):
    store = SQLiteStore(path)
    store.set_value('dst_state', {'last_bar': '2026-11-19T23:45:00', 'trades': []})
    store.append_snapshot({'timestamp': '2026-11-19T23:45:00', 'bars': []})
    return path


def test_cli_never_writes_operational_db(tmp_path):
    path = ops_db(tmp_path / 'ops.sqlite')
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    argv = ['inspect-development', '--ops-db', str(path), '--manifest', str(MANIFEST),
            '--output-dir', str(tmp_path / 'inspection')]
    assert main(argv) == 0
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


def test_report_before_endpoint_is_pending_no_holdout_r(tmp_path, capsys):
    path = ops_db(tmp_path / 'ops.sqlite')
    archive = tmp_path / 'experiment.sqlite'
    out = tmp_path / 'report'
    assert main(['report', '--ops-db', str(path), '--experiment-db', str(archive),
                 '--manifest', str(MANIFEST), '--as-of', '2026-12-22T00:00:00',
                 '--output-dir', str(out)]) == 0
    payload = json.loads((out / 'result.json').read_text(encoding='utf-8'))
    assert payload['status'] == 'pending'
    assert 'primary' not in payload
    assert 'pending' in capsys.readouterr().out.lower()


def test_manifest_or_window_changes_cannot_reuse_experiment_id(tmp_path, capsys):
    changed = json.loads(MANIFEST.read_text(encoding='utf-8'))
    changed['holdout'][1] = '2026-12-22T00:00:00'
    manifest = tmp_path / 'changed.json'
    manifest.write_text(json.dumps(changed), encoding='utf-8')
    path = ops_db(tmp_path / 'ops.sqlite')
    code = main(['inspect-development', '--ops-db', str(path), '--manifest', str(manifest),
                 '--output-dir', str(tmp_path / 'inspection')])
    assert code == 2
    assert 'manifest' in capsys.readouterr().err.lower()


def test_missing_capture_is_counted_unknown_not_dropped(tmp_path):
    path = ops_db(tmp_path / 'ops.sqlite')
    store = SQLiteStore(path)
    closed = {'id': 't1', 'symbol': 'EURUSD', 'timeframe': 'M15', 'direction': 'long',
              'entry_time': '2026-11-24T10:00:00', 'exit_time': '2026-11-24T11:00:00',
              'profit_r': 1.0, 'exit_price': 1.1}
    store.save_dst_state([closed], {})
    archive = DstShadowStore(tmp_path / 'experiment.sqlite', manifest=load_manifest(MANIFEST))
    assert main(['report', '--ops-db', str(path), '--experiment-db', str(archive.path),
                 '--manifest', str(MANIFEST), '--as-of', '2026-12-23T00:00:00',
                 '--output-dir', str(tmp_path / 'report')]) == 0
    result = json.loads((tmp_path / 'report' / 'result.json').read_text(encoding='utf-8'))
    assert result['status'] == 'descriptive'
    assert result['primary']['combined']['counts']['unknown'] == 1
    assert result['primary']['combined']['counts']['total'] == 1


def test_open_and_cross_boundary_are_separate(tmp_path):
    path = ops_db(tmp_path / 'ops.sqlite')
    store = SQLiteStore(path)
    store.save_dst_state([
        {'id': 'open', 'symbol': 'EURUSD', 'timeframe': 'M15', 'direction': 'long',
         'entry_time': '2026-11-24T10:00:00', 'exit_time': None},
        {'id': 'cross', 'symbol': 'EURUSD', 'timeframe': 'M15', 'direction': 'long',
         'entry_time': '2026-12-20T23:30:00', 'exit_time': '2026-12-21T00:15:00', 'profit_r': 1.0},
    ], {})
    archive = DstShadowStore(tmp_path / 'experiment.sqlite', manifest=load_manifest(MANIFEST))
    assert main(['report', '--ops-db', str(path), '--experiment-db', str(archive.path),
                 '--manifest', str(MANIFEST), '--as-of', '2026-12-23T00:00:00',
                 '--output-dir', str(tmp_path / 'report')]) == 0
    result = json.loads((tmp_path / 'report' / 'result.json').read_text(encoding='utf-8'))
    assert result['coverage']['open_trades'] == 1
    assert result['coverage']['boundary_crossings'] == 1
    assert result['primary']['combined']['counts']['total'] == 0


def test_pruned_cache_uses_archive(tmp_path):
    path = ops_db(tmp_path / 'ops.sqlite')
    archive_path = tmp_path / 'experiment.sqlite'
    archive = DstShadowStore(archive_path, manifest=load_manifest(MANIFEST))
    trade = {'id': 'archived', 'symbol': 'EURUSD', 'timeframe': 'M15', 'direction': 'long',
             'entry_time': '2026-11-24T10:00:00', 'exit_time': '2026-11-24T11:00:00',
             'profit_r': 1.0, 'exit_price': 1.1}
    archive.append_batch({'symbol': 'EURUSD', 'timeframe': 'M15', 'compatible': True,
                          'broker_clock': {'source': 'test'}, 'before': {},
                          'snapshot': {'bars': [], 'signals': []},
                          'events': [('closed', trade)]})
    assert main(['report', '--ops-db', str(path), '--experiment-db', str(archive_path),
                 '--manifest', str(MANIFEST), '--as-of', '2026-12-23T00:00:00',
                 '--output-dir', str(tmp_path / 'report')]) == 0
    result = json.loads((tmp_path / 'report' / 'result.json').read_text(encoding='utf-8'))
    assert result['coverage']['trade_source'] == 'experiment_archive'
    assert result['primary']['combined']['counts']['total'] == 1


def test_partial_cache_recovers_missing_archived_trade(tmp_path):
    path = ops_db(tmp_path / 'ops.sqlite')
    operational = {'id': 'live', 'symbol': 'EURUSD', 'timeframe': 'M15', 'direction': 'long',
                   'entry_time': '2026-11-24T10:00:00', 'exit_time': '2026-11-24T11:00:00',
                   'profit_r': 1.0}
    SQLiteStore(path).save_dst_state([operational], {})
    archive_path = tmp_path / 'experiment.sqlite'
    archive = DstShadowStore(archive_path, manifest=load_manifest(MANIFEST))
    archived = [operational, {**operational, 'id': 'recovered',
                              'entry_time': '2026-11-25T10:00:00'}]
    archive.append_batch({'symbol': 'EURUSD', 'timeframe': 'M15', 'compatible': True,
                          'broker_clock': {'source': 'test'}, 'before': {},
                          'snapshot': {'bars': [], 'signals': []},
                          'events': [('closed', trade) for trade in archived]})
    assert main(['report', '--ops-db', str(path), '--experiment-db', str(archive_path),
                 '--manifest', str(MANIFEST), '--as-of', '2026-12-23T00:00:00',
                 '--output-dir', str(tmp_path / 'report')]) == 0
    result = json.loads((tmp_path / 'report' / 'result.json').read_text(encoding='utf-8'))
    assert result['coverage']['trade_source'] == 'operational_plus_archive'
    assert result['coverage']['archive_trades_recovered'] == 1
    assert result['primary']['combined']['counts']['total'] == 2
    assert result['reconciliation']['complete'] is False
    assert result['recommendation'] is None


def test_archive_trade_identity_does_not_collapse_reused_ids(tmp_path):
    path = ops_db(tmp_path / 'ops.sqlite')
    archive_path = tmp_path / 'experiment.sqlite'
    archive = DstShadowStore(archive_path, manifest=load_manifest(MANIFEST))
    trades = [
        {'id': 'reused', 'symbol': 'EURUSD', 'timeframe': 'M15', 'direction': 'long',
         'entry_time': '2026-11-24T10:00:00', 'exit_time': '2026-11-24T11:00:00', 'profit_r': 1.0},
        {'id': 'reused', 'symbol': 'GBPUSD', 'timeframe': 'M15', 'direction': 'long',
         'entry_time': '2026-11-24T10:00:00', 'exit_time': '2026-11-24T11:00:00', 'profit_r': -1.0},
    ]
    archive.append_batch({'symbol': 'EURUSD', 'timeframe': 'M15', 'compatible': True,
                          'broker_clock': {'source': 'test'}, 'before': {},
                          'snapshot': {'bars': [], 'signals': []},
                          'events': [('closed', trade) for trade in trades]})
    assert main(['report', '--ops-db', str(path), '--experiment-db', str(archive_path),
                 '--manifest', str(MANIFEST), '--as-of', '2026-12-23T00:00:00',
                 '--output-dir', str(tmp_path / 'report')]) == 0
    result = json.loads((tmp_path / 'report' / 'result.json').read_text(encoding='utf-8'))
    assert result['primary']['combined']['counts']['total'] == 2


def test_operational_trade_identity_does_not_collapse_reused_ids(tmp_path):
    path = ops_db(tmp_path / 'ops.sqlite')
    trades = [
        {'id': 'reused', 'symbol': 'EURUSD', 'timeframe': 'M15', 'direction': 'long',
         'entry_time': '2026-11-24T10:00:00', 'exit_time': '2026-11-24T11:00:00', 'profit_r': 1.0},
        {'id': 'reused', 'symbol': 'GBPUSD', 'timeframe': 'M15', 'direction': 'long',
         'entry_time': '2026-11-24T10:00:00', 'exit_time': '2026-11-24T11:00:00', 'profit_r': -1.0},
    ]
    SQLiteStore(path).save_dst_state(trades, {})
    archive = DstShadowStore(tmp_path / 'experiment.sqlite', manifest=load_manifest(MANIFEST))

    assert main(['report', '--ops-db', str(path), '--experiment-db', str(archive.path),
                 '--manifest', str(MANIFEST), '--as-of', '2026-12-23T00:00:00',
                 '--output-dir', str(tmp_path / 'report')]) == 0

    result = json.loads((tmp_path / 'report' / 'result.json').read_text(encoding='utf-8'))
    assert result['coverage']['trades_read'] == 2
    assert result['primary']['combined']['counts']['total'] == 2


def test_prepare_refuses_existing_experiment_archive(tmp_path, capsys):
    archive = DstShadowStore(tmp_path / 'experiment.sqlite', manifest=load_manifest(MANIFEST))
    assert main(['prepare', '--ops-db', str(ops_db(tmp_path / 'ops.sqlite')),
                 '--experiment-db', str(archive.path), '--manifest', str(MANIFEST),
                 '--as-of', '2026-11-22T00:00:00', '--output-dir', str(tmp_path / 'prepare')]) == 2
    assert 'already exists' in capsys.readouterr().err.lower()


def test_pre_holdout_trade_crossing_start_boundary_is_counted(tmp_path):
    path = ops_db(tmp_path / 'ops.sqlite')
    SQLiteStore(path).save_dst_state([{
        'id': 'start-cross', 'symbol': 'EURUSD', 'timeframe': 'M15', 'direction': 'long',
        'entry_time': '2026-11-22T23:30:00', 'exit_time': '2026-11-23T00:15:00',
        'profit_r': 1.0,
    }], {})
    archive = DstShadowStore(tmp_path / 'experiment.sqlite', manifest=load_manifest(MANIFEST))
    assert main(['report', '--ops-db', str(path), '--experiment-db', str(archive.path),
                 '--manifest', str(MANIFEST), '--as-of', '2026-12-23T00:00:00',
                 '--output-dir', str(tmp_path / 'report')]) == 0
    result = json.loads((tmp_path / 'report' / 'result.json').read_text(encoding='utf-8'))
    assert result['coverage']['boundary_crossings'] == 1


def test_missing_capture_has_explicit_coverage_count(tmp_path):
    path = ops_db(tmp_path / 'ops.sqlite')
    SQLiteStore(path).save_dst_state([{
        'id': 'no-observation', 'symbol': 'EURUSD', 'timeframe': 'M15', 'direction': 'long',
        'entry_time': '2026-11-24T10:00:00', 'exit_time': '2026-11-24T11:00:00',
        'profit_r': 1.0,
    }], {})
    archive = DstShadowStore(tmp_path / 'experiment.sqlite', manifest=load_manifest(MANIFEST))
    assert main(['report', '--ops-db', str(path), '--experiment-db', str(archive.path),
                 '--manifest', str(MANIFEST), '--as-of', '2026-12-23T00:00:00',
                 '--output-dir', str(tmp_path / 'report')]) == 0
    result = json.loads((tmp_path / 'report' / 'result.json').read_text(encoding='utf-8'))
    assert result['coverage']['missing_capture_trades'] == 1


def test_invalid_clock_prevents_recommendation(tmp_path):
    path = ops_db(tmp_path / 'ops.sqlite')
    SQLiteStore(path).save_dst_state([{
        'id': 'bad-clock', 'symbol': 'EURUSD', 'timeframe': 'M15', 'direction': 'long',
        'entry_time': '2026-11-24 10:00:00+00:00', 'exit_time': '2026-11-24T11:00:00',
        'profit_r': 1.0,
    }], {})
    archive = DstShadowStore(tmp_path / 'experiment.sqlite', manifest=load_manifest(MANIFEST))
    assert main(['report', '--ops-db', str(path), '--experiment-db', str(archive.path),
                 '--manifest', str(MANIFEST), '--as-of', '2026-12-23T00:00:00',
                 '--output-dir', str(tmp_path / 'report')]) == 0
    result = json.loads((tmp_path / 'report' / 'result.json').read_text(encoding='utf-8'))
    assert result['reconciliation']['invalid_clock'] == 1
    assert result['recommendation'] is None
    assert result['replays']['valid'] is False


def test_missing_symbol_reported_without_replacement(tmp_path):
    path = ops_db(tmp_path / 'ops.sqlite')
    SQLiteStore(path).save_dst_state([{
        'id': 'missing-symbol', 'symbol': 'NOTALIAS', 'timeframe': 'M15', 'direction': 'long',
        'entry_time': '2026-11-24T10:00:00', 'exit_time': '2026-11-24T11:00:00',
        'profit_r': 1.0,
    }], {})
    archive = DstShadowStore(tmp_path / 'experiment.sqlite', manifest=load_manifest(MANIFEST))
    assert main(['report', '--ops-db', str(path), '--experiment-db', str(archive.path),
                 '--manifest', str(MANIFEST), '--as-of', '2026-12-23T00:00:00',
                 '--output-dir', str(tmp_path / 'report')]) == 0
    result = json.loads((tmp_path / 'report' / 'result.json').read_text(encoding='utf-8'))
    assert result['coverage']['missing_symbols'] == ['NOTALIAS']
    assert result['primary']['combined']['counts']['total'] == 1


def test_open_or_unrealized_trade_not_in_closed_baseline(tmp_path):
    path = ops_db(tmp_path / 'ops.sqlite')
    SQLiteStore(path).save_dst_state([{
        'id': 'unrealized', 'symbol': 'EURUSD', 'timeframe': 'M15', 'direction': 'long',
        'entry_time': '2026-11-24T10:00:00', 'exit_time': '2026-11-24T11:00:00',
        'exit_price': 1.1,
    }], {})
    archive = DstShadowStore(tmp_path / 'experiment.sqlite', manifest=load_manifest(MANIFEST))
    assert main(['report', '--ops-db', str(path), '--experiment-db', str(archive.path),
                 '--manifest', str(MANIFEST), '--as-of', '2026-12-23T00:00:00',
                 '--output-dir', str(tmp_path / 'report')]) == 0
    result = json.loads((tmp_path / 'report' / 'result.json').read_text(encoding='utf-8'))
    assert result['coverage']['unrealized_or_missing_r'] == 1
    assert result['coverage']['missing_r_trades'] == 1
    assert result['primary']['combined']['counts']['total'] == 0


def test_archive_restart_pruned_cache_end_to_end_keeps_baseline_and_boundaries(tmp_path):
    ops_path = ops_db(tmp_path / 'ops.sqlite')
    ops_hash_before = hashlib.sha256(ops_path.read_bytes()).hexdigest()
    archive_path = tmp_path / 'experiment.sqlite'
    manifest = load_manifest(MANIFEST)
    archive = DstShadowStore(archive_path, manifest=manifest)
    trades = []
    for i in range(31):
        day = datetime(2026, 11, 23) + timedelta(days=i % 28)
        entry = day.strftime('%Y-%m-%dT10:00:00')
        trades.append({
            'id': f'e2e-{i}', 'symbol': 'EURUSD', 'timeframe': 'M15', 'direction': 'long',
            'entry_time': entry, 'exit_time': entry.replace('10:00:00', '11:00:00'),
            'entry_price': 1.0, 'exit_price': 1.1, 'profit_r': 1.0,
        })
    crossing = {'id': 'cross-boundary', 'symbol': 'EURUSD', 'timeframe': 'M15',
                'direction': 'long', 'entry_time': '2026-12-20T23:30:00',
                'exit_time': '2026-12-21T00:15:00', 'profit_r': 2.0}
    open_trade = {'id': 'still-open', 'symbol': 'EURUSD', 'timeframe': 'M15',
                  'direction': 'long', 'entry_time': '2026-12-20T23:45:00', 'exit_time': None}
    all_trades = [*trades, crossing, open_trade]
    archive.append_batch({'symbol': 'EURUSD', 'timeframe': 'M15', 'compatible': True,
                          'broker_clock': {'source': 'test'}, 'before': {},
                          'snapshot': {'bars': [], 'signals': []},
                          'events': [('closed' if t.get('exit_time') else 'opened', t)
                                     for t in all_trades]})
    for i, trade in enumerate(trades):
        decisions = {
            'chop': 'kept' if i < 15 else 'rejected' if i < 30 else 'unknown',
            'spike': 'kept' if i < 15 else 'rejected' if i < 30 else 'unknown',
            'combined': 'kept' if i < 15 else 'rejected' if i < 30 else 'unknown',
        }
        archive.append_observation({
            **{key: trade.get(key) for key in ('symbol', 'timeframe', 'entry_time', 'direction')},
            'trade_id': trade['id'], 'source_instance_id': archive.source_instance_id,
            'experiment_id': manifest['experiment_id'], 'decisions': decisions,
        })

    # Re-open the archive to model a worker restart; the operational cache is pruned.
    restarted_archive = DstShadowStore(archive_path, readonly=True, manifest=manifest)
    assert main(['report', '--ops-db', str(ops_path), '--experiment-db', str(archive_path),
                 '--manifest', str(MANIFEST), '--as-of', '2026-12-23T00:00:00',
                 '--output-dir', str(tmp_path / 'report')]) == 0
    result = json.loads((tmp_path / 'report' / 'result.json').read_text(encoding='utf-8'))
    assert restarted_archive.coverage()['records']['trade_event'] == 33
    assert hashlib.sha256(ops_path.read_bytes()).hexdigest() == ops_hash_before
    assert result['coverage']['trade_source'] == 'experiment_archive'
    assert result['primary']['combined']['counts'] == {
        'total': 31, 'kept': 15, 'rejected': 15, 'unknown': 1,
    }
    assert result['coverage']['boundary_crossings'] == 1
    assert result['coverage']['open_trades'] == 1
    assert result['replays']['valid'] is False
    assert result['recommendation'] is None
    json.dumps(result, allow_nan=False)


def test_json_and_markdown_are_deterministic(tmp_path):
    path = ops_db(tmp_path / 'ops.sqlite')
    SQLiteStore(path).save_dst_state([{
        'id': 'stable', 'symbol': 'EURUSD', 'timeframe': 'M15', 'direction': 'long',
        'entry_time': '2026-11-24T10:00:00', 'exit_time': '2026-11-24T11:00:00',
        'profit_r': 1.0,
    }], {})
    archive = DstShadowStore(tmp_path / 'experiment.sqlite', manifest=load_manifest(MANIFEST))
    first, second = tmp_path / 'first', tmp_path / 'second'
    argv = ['report', '--ops-db', str(path), '--experiment-db', str(archive.path),
            '--manifest', str(MANIFEST), '--as-of', '2026-12-23T00:00:00']
    assert main([*argv, '--output-dir', str(first)]) == 0
    assert main([*argv, '--output-dir', str(second)]) == 0
    assert (first / 'result.json').read_bytes() == (second / 'result.json').read_bytes()
    assert (first / 'report.md').read_bytes() == (second / 'report.md').read_bytes()
    json.dumps(json.loads((first / 'result.json').read_text()), allow_nan=False)
