import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api.main as module
from services.dst_shadow_filters import build_observation, load_manifest
from services.storage.dst_shadow_store import DstShadowStore


ROOT = Path(__file__).parents[1]
MANIFEST_PATH = ROOT / 'docs/experiments/dst-shadow-v1.manifest.json'
client = TestClient(module.app)


def configure_paths(monkeypatch, db_path, manifest_path=MANIFEST_PATH):
    monkeypatch.setattr(module.config, 'DST_SHADOW_DB_PATH', db_path)
    monkeypatch.setattr(module.config, 'DST_SHADOW_MANIFEST_PATH', manifest_path)


def test_shadow_endpoint_missing_archive_returns_200_without_creating_file(tmp_path, monkeypatch):
    db_path = tmp_path / 'missing.sqlite'
    configure_paths(monkeypatch, db_path)

    response = client.get('/api/dema-supertrend/shadow')

    assert response.status_code == 200
    assert response.json()['status'] == 'not_collected'
    assert response.json()['read_only'] is True
    assert not db_path.exists()


def test_shadow_endpoint_reads_configured_archive_read_only(tmp_path, monkeypatch):
    db_path = tmp_path / 'shadow.sqlite'
    manifest = load_manifest(MANIFEST_PATH)
    store = DstShadowStore(db_path, manifest=manifest)
    store.append_batch({
        'symbol': 'EURUSD',
        'timeframe': 'M15',
        'snapshot': {'bars': [{'time': '2026-11-12T12:00:00'}], 'signals': []},
        'before': {},
        'events': [],
        'broker_clock': {'offset_hours': 2, 'source': 'tick'},
        'compatible': True,
    })
    before = store.coverage()
    configure_paths(monkeypatch, db_path)

    response = client.get('/api/dema-supertrend/shadow?limit=1')

    assert response.status_code == 200
    body = response.json()
    assert body['available'] is True
    assert body['read_only'] is True
    assert body['phase']['key'] == 'development'
    assert body['coverage']['records'] == before['records']
    assert body['observations']['limit'] == 1


def test_shadow_endpoint_rejects_invalid_archive_without_leaking_path(tmp_path, monkeypatch):
    db_path = tmp_path / 'secret-shadow.sqlite'
    db_path.write_text('not sqlite', encoding='utf-8')
    configure_paths(monkeypatch, db_path)

    response = client.get('/api/dema-supertrend/shadow')

    assert response.status_code == 503
    body = response.json()['detail']
    assert body['code'] == 'shadow_archive_invalid'
    assert body['message'] == 'Arquivo do experimento indisponível ou inválido.'
    assert str(db_path) not in response.text


def test_shadow_endpoint_rejects_corrupt_compressed_snapshot_safely(tmp_path, monkeypatch):
    db_path = tmp_path / 'corrupt-snapshot.sqlite'
    manifest = load_manifest(MANIFEST_PATH)
    store = DstShadowStore(db_path, manifest=manifest)
    snapshot_id = store.append_batch({
        'symbol': 'EURUSD',
        'timeframe': 'M15',
        'snapshot': {'bars': [{'time': '2026-11-12T12:00:00'}], 'signals': []},
        'before': {},
        'events': [],
        'broker_clock': {'offset_hours': 2, 'source': 'tick'},
        'compatible': True,
    })
    with sqlite3.connect(db_path) as connection:
        connection.execute('UPDATE snapshots SET payload=? WHERE hash=?', (b'not-zlib-data', snapshot_id))
    configure_paths(monkeypatch, db_path)

    safe_client = TestClient(module.app, raise_server_exceptions=False)
    response = safe_client.get('/api/dema-supertrend/shadow')

    assert response.status_code == 503
    assert response.json()['detail']['code'] == 'shadow_archive_invalid'
    assert str(db_path) not in response.text


@pytest.mark.parametrize('payload', [
    '[]',
    '{"decisions":[]}',
    '{"features":[]}',
    '{"unknown_reasons":[]}',
])
def test_shadow_endpoint_rejects_malformed_observation_shapes_safely(tmp_path, monkeypatch, payload):
    db_path = tmp_path / 'malformed-observation.sqlite'
    manifest = load_manifest(MANIFEST_PATH)
    store = DstShadowStore(db_path, manifest=manifest)
    observation = build_observation(
        {'symbol': 'EURUSD', 'timeframe': 'M15', 'entry_time': '2026-11-12T12:00:00',
         'direction': 'long', 'trade_id': 'malformed'},
        {'flips_last_50': 2, 'atr_ratio': 1.0, 'dema_distance_atr': 0.5},
        manifest,
        source_instance_id=store.source_instance_id,
        snapshot_id='snapshot-test',
    )
    record_id = store.append_observation(observation)
    with sqlite3.connect(db_path) as connection:
        connection.execute('UPDATE records SET payload=? WHERE id=?', (payload, int(record_id)))
    configure_paths(monkeypatch, db_path)

    safe_client = TestClient(module.app, raise_server_exceptions=False)
    response = safe_client.get('/api/dema-supertrend/shadow')

    assert response.status_code == 503
    assert response.json()['detail']['code'] == 'shadow_archive_invalid'


def test_shadow_endpoint_rejects_unsafe_page_limits(tmp_path, monkeypatch):
    configure_paths(monkeypatch, tmp_path / 'missing.sqlite')

    assert client.get('/api/dema-supertrend/shadow?limit=0').status_code == 422
    assert client.get('/api/dema-supertrend/shadow?limit=101').status_code == 422
    assert client.get('/api/dema-supertrend/shadow?after_id=-1').status_code == 422
