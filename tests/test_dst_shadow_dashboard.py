import json
from pathlib import Path
import sqlite3

import pytest

from services.dst_shadow_filters import build_observation, load_manifest
from services import dst_shadow_dashboard as dashboard_module
from services.dst_shadow_dashboard import read_dashboard
from services.storage.dst_shadow_store import DstShadowStore


ROOT = Path(__file__).parents[1]
MANIFEST_PATH = ROOT / 'docs/experiments/dst-shadow-v1.manifest.json'


@pytest.fixture
def manifest():
    return load_manifest(MANIFEST_PATH)


@pytest.fixture
def archive(tmp_path, manifest):
    path = tmp_path / 'shadow.sqlite'
    return DstShadowStore(path, manifest=manifest)


def append_batch(store, stamp='2026-11-12T12:00:00'):
    store.append_batch({
        'symbol': 'EURUSD',
        'timeframe': 'M15',
        'snapshot': {'bars': [{'time': stamp}], 'signals': []},
        'before': {},
        'events': [],
        'broker_clock': {'offset_hours': 2, 'source': 'tick'},
        'compatible': True,
    })


def append_observation(store, manifest, trade_id, *, flips=2, ratio=1.0):
    trade = {
        'symbol': 'EURUSD',
        'timeframe': 'M15',
        'entry_time': f'2026-11-12T12:{trade_id[-1:]}0:00',
        'direction': 'long',
        'trade_id': trade_id,
    }
    observation = build_observation(
        trade,
        {'flips_last_50': flips, 'atr_ratio': ratio, 'dema_distance_atr': 0.5},
        manifest,
        source_instance_id=store.source_instance_id,
        snapshot_id='snapshot-test',
    )
    store.append_observation(observation)
    return observation


def test_missing_archive_returns_not_collected_without_creating_sqlite(tmp_path):
    path = tmp_path / 'not-collected.sqlite'

    result = read_dashboard(db_path=path, manifest_path=MANIFEST_PATH)

    assert result['available'] is False
    assert result['status'] == 'not_collected'
    assert result['read_only'] is True
    assert result['observations']['items'] == []
    assert not path.exists()


def test_invalid_archive_is_rejected_as_protocol_error(tmp_path):
    path = tmp_path / 'invalid.sqlite'
    path.write_text('not sqlite', encoding='utf-8')

    with pytest.raises(ValueError, match='Shadow archive'):
        read_dashboard(db_path=path, manifest_path=MANIFEST_PATH)


def test_summary_deduplicates_revisions_and_preserves_decision_labels(archive, manifest):
    append_batch(archive)
    append_observation(archive, manifest, 'trade-1', flips=2, ratio=1.0)
    original = append_observation(archive, manifest, 'trade-2', flips=3, ratio=1.0)
    append_observation(archive, manifest, 'trade-3', flips=None, ratio=None)
    revised = dict(original, features={'flips_last_50': 2, 'atr_ratio': 1.0, 'dema_distance_atr': 0.5})
    revised['decisions'] = {'chop': 'kept', 'spike': 'kept', 'combined': 'kept'}
    archive.append_observation(revised)

    result = read_dashboard(db_path=archive.path, manifest_path=MANIFEST_PATH, limit=100)

    assert result['coverage']['canonical_observations'] == 3
    assert result['coverage']['conflicts'] == 1
    assert result['coverage']['decisions']['chop'] == {'kept': 1, 'rejected': 1, 'unknown': 1}
    assert result['coverage']['decisions']['combined'] == {'kept': 1, 'rejected': 1, 'unknown': 1}
    assert {item['decisions']['combined'] for item in result['observations']['items']} == {'kept', 'rejected', 'unknown'}
    assert result['coverage']['records']['observation'] == 4
    assert 'profit_r' not in json.dumps(result)


def test_observation_page_is_cursor_limited_and_caps_requested_limit(archive, manifest):
    for i in range(3):
        append_observation(archive, manifest, f'trade-{i}', flips=2, ratio=1.0)

    first = read_dashboard(db_path=archive.path, manifest_path=MANIFEST_PATH, limit=1)
    next_page = read_dashboard(
        db_path=archive.path,
        manifest_path=MANIFEST_PATH,
        after_id=first['observations']['next_after_id'],
        limit=9999,
    )

    assert len(first['observations']['items']) == 1
    assert first['observations']['next_after_id'] == first['observations']['items'][0]['id']
    assert len(next_page['observations']['items']) == 2
    assert next_page['observations']['items'][0]['id'] > first['observations']['items'][0]['id']
    assert next_page['observations']['next_after_id'] is None
    assert next_page['observations']['limit'] <= 100
    assert first['coverage']['canonical_observations'] == 3
    assert next_page['coverage']['canonical_observations'] == 3
    assert first['coverage']['decisions'] == next_page['coverage']['decisions']


def test_phase_is_indeterminate_without_valid_capture_clock(archive, manifest):
    append_batch(archive, stamp='not-a-broker-timestamp')
    append_observation(archive, manifest, 'trade-1')

    result = read_dashboard(db_path=archive.path, manifest_path=MANIFEST_PATH)

    assert result['phase']['key'] == 'indeterminate'
    assert result['phase']['as_of'] is None


def test_valid_capture_clock_derives_protocol_phase(archive, manifest):
    append_batch(archive, stamp='2026-11-12T12:00:00')

    result = read_dashboard(db_path=archive.path, manifest_path=MANIFEST_PATH)

    assert result['phase']['key'] == 'development'
    assert result['phase']['as_of'] == '2026-11-12T12:00:00'
    assert result['protocol']['experiment_id'] == 'dst-shadow-v1'
    assert result['rules']['chop']['value'] == 3


def test_latest_capture_decompresses_only_latest_snapshot_per_stream(archive, monkeypatch):
    for minute in range(8):
        append_batch(archive, stamp=f'2026-11-12T12:{minute:02}:00')
    original_read_snapshot = DstShadowStore.read_snapshot
    snapshots_read = []

    def count_snapshot_reads(store, snapshot_id, connection=None):
        snapshots_read.append(snapshot_id)
        return original_read_snapshot(store, snapshot_id, connection)

    monkeypatch.setattr(DstShadowStore, 'read_snapshot', count_snapshot_reads)

    result = read_dashboard(db_path=archive.path, manifest_path=MANIFEST_PATH)

    assert result['coverage']['latest_capture_at'] == '2026-11-12T12:07:00'
    assert len(snapshots_read) == 1


def test_dashboard_summary_and_page_share_one_sqlite_snapshot(archive, manifest, monkeypatch):
    append_observation(archive, manifest, 'trade-1')
    original_summary = dashboard_module._canonical_summary
    appended = False

    def append_during_read(connection):
        nonlocal appended
        if not appended:
            appended = True
            append_observation(archive, manifest, 'trade-2')
        return original_summary(connection)

    monkeypatch.setattr(dashboard_module, '_canonical_summary', append_during_read)

    result = read_dashboard(db_path=archive.path, manifest_path=MANIFEST_PATH, limit=10)

    assert result['coverage']['records']['observation'] == 1
    assert result['coverage']['canonical_observations'] == 1
    assert len(result['observations']['items']) == 1


def test_dashboard_closes_sqlite_connection_after_success(archive, monkeypatch):
    connections = []
    original_connection = dashboard_module._read_only_connection

    def capture_connection(path):
        connection = original_connection(path)
        connections.append(connection)
        return connection

    monkeypatch.setattr(dashboard_module, '_read_only_connection', capture_connection)

    result = read_dashboard(db_path=archive.path, manifest_path=MANIFEST_PATH)

    assert result['available'] is True
    assert len(connections) == 1
    with pytest.raises(sqlite3.ProgrammingError, match='closed'):
        connections[0].execute('SELECT 1')


def test_dashboard_closes_sqlite_connection_after_read_error(archive, monkeypatch):
    connections = []
    original_connection = dashboard_module._read_only_connection

    def capture_connection(path):
        connection = original_connection(path)
        connections.append(connection)
        return connection

    monkeypatch.setattr(dashboard_module, '_read_only_connection', capture_connection)
    monkeypatch.setattr(dashboard_module, '_canonical_summary',
                        lambda connection: (_ for _ in ()).throw(ValueError('bad summary')))

    with pytest.raises(ValueError, match='bad summary'):
        read_dashboard(db_path=archive.path, manifest_path=MANIFEST_PATH)

    assert len(connections) == 1
    with pytest.raises(sqlite3.ProgrammingError, match='closed'):
        connections[0].execute('SELECT 1')
