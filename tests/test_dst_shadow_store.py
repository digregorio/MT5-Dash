import sqlite3

import pytest

from services.storage.dst_shadow_store import DstShadowStore


@pytest.fixture
def store(tmp_path):
    return DstShadowStore(tmp_path / 'shadow.sqlite')


def batch(events=()):
    return dict(symbol='EURUSD', timeframe='M15', snapshot={'bars': [{'time': '2026-11-23T00:00:00'}], 'signals': []},
                before={}, events=list(events), broker_clock={'offset_hours': 2, 'source': 'tick'}, compatible=True)


def observation(store):
    return dict(experiment_id='dst-shadow-v1', source_instance_id=store.source_instance_id, symbol='EURUSD',
                timeframe='M15', entry_time='2026-11-23T00:00:00', direction='long', trade_id='dst-1',
                features={'atr_ratio': 1})


def test_roundtrip_snapshot_and_observation_after_restart(store):
    data = batch()
    snapshot = store.append_batch(data)
    oid = store.append_observation(observation(store))
    restarted = DstShadowStore(store.path)
    assert restarted.source_instance_id == store.source_instance_id
    assert restarted.read_snapshot(snapshot) == data['snapshot']
    assert str(restarted.read_records('observation')[0]['id']) == oid
    assert restarted.append_batch(data) == snapshot
    assert len(restarted.read_records('batch')) == 1


def test_duplicate_is_idempotent_but_revision_is_preserved(store):
    original = observation(store)
    first_id = store.append_observation(original)
    assert store.append_observation(original) == first_id
    assert store.append_observation(dict(original, features={'atr_ratio': 3})) != first_id
    assert len(store.read_records('observation')) == 2
    assert store.canonical_observation(original)['payload'] == original
    assert len(store.read_records('conflict')) == 1


def test_append_is_atomic(store):
    with sqlite3.connect(store.path) as conn:
        conn.execute("""CREATE TRIGGER test_fail BEFORE INSERT ON records WHEN NEW.kind='trade_event'
                        BEGIN SELECT RAISE(ABORT, 'injected'); END""")
    with pytest.raises(sqlite3.IntegrityError, match='injected'):
        store.append_batch(batch([('opened', {'id': 'dst-1'})]))
    assert store.read_records('batch') == []
    assert store.coverage()['snapshots'] == 0


def test_more_than_500_events_survive_and_pagination_has_no_gaps(store):
    store.append_batch(batch([('opened', {'id': f'dst-{i}'}) for i in range(601)]))
    first = store.read_records('trade_event', limit=500)
    second = store.read_records('trade_event', after_id=first[-1]['id'])
    assert len({r['id'] for r in first + second}) == 601


def test_pruned_operational_cache_does_not_remove_snapshots(store, tmp_path):
    ops = tmp_path / 'ops.sqlite'
    data = batch()
    with sqlite3.connect(ops) as conn:
        conn.execute('CREATE TABLE ict_bars (ts TEXT)')
        conn.execute('INSERT INTO ict_bars VALUES (?)', (data['snapshot']['bars'][0]['time'],))
        snapshot = store.append_batch(data)
        conn.execute('DELETE FROM ict_bars')
    assert store.read_snapshot(snapshot) == data['snapshot']


def test_nonfinite_payload_is_rejected(store):
    with pytest.raises(ValueError):
        store.append_observation(dict(observation(store), features={'atr_ratio': float('nan')}))
