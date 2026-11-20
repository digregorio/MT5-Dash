from copy import deepcopy
from types import SimpleNamespace

import config
from services.dema_supertrend_indicators import signal_series
from services.dst_shadow_capture import capture_batch, capture_from_worker
from services.storage.dst_shadow_store import DstShadowStore
from test_dst_shadow_filters import bars, manifest


class Tracker:
    def __init__(self):
        self.annotations = {}

    def annotate(self, id_, **fields):
        self.annotations[id_] = fields
        return True


def inputs(tmp_path, manifest):
    data = bars(720)
    signals = signal_series(data)
    trades = [dict(id=f'dst-{i}', symbol='EURUSD', timeframe='M15', entry_time=data[i]['time'],
                   direction='long', entry_price=data[i]['close'], stop=100) for i in (701, 715)]
    return dict(store=DstShadowStore(tmp_path / 'shadow.sqlite'), tracker=Tracker(), manifest=manifest,
                symbol='EURUSD', timeframe='M15', bars=data, signals=signals,
                before={}, events=[('opened', t) for t in trades], broker_clock={'offset_hours': 2, 'source': 'tick'})


def test_every_open_event_gets_its_own_prefix_context(tmp_path, manifest):
    args = inputs(tmp_path, manifest)
    assert capture_batch(**args)['errors'] == []
    rows = [r['payload'] for r in args['store'].read_records('observation')]
    assert [r['entry_time'] for r in rows] == [t['entry_time'] for _, t in args['events']]
    assert rows[0]['features'] != rows[1]['features']


def test_closed_and_open_in_same_batch_keep_entry_decision(tmp_path, manifest):
    args = inputs(tmp_path, manifest)
    first = args['events'][0][1]
    first.update(exit_time=args['events'][1][1]['entry_time'], exit_price=100, profit_r=-1)
    args['events'].insert(1, ('closed', first))
    capture_batch(**args)
    store = args['store']
    opened, closed, _ = [r['payload'] for r in store.read_records('trade_event')]
    assert opened['trade']['exit_price'] is None
    assert closed['trade']['exit_price'] == 100
    assert opened['entry_identity'] == closed['entry_identity']
    assert len(store.read_records('observation')) == 2


def test_failed_store_or_annotation_returns_errors(tmp_path, manifest, monkeypatch):
    args = inputs(tmp_path, manifest)
    original = args['store'].append_observation

    def append(row):
        if row['trade_id'] == 'dst-701':
            raise OSError('injected write failure')
        return original(row)

    def annotate(*args, **kwargs):
        raise OSError('injected annotation failure')

    monkeypatch.setattr(args['store'], 'append_observation', append)
    monkeypatch.setattr(args['tracker'], 'annotate', annotate)
    assert len(capture_batch(**args)['errors']) == 2
    assert len(args['store'].read_records('trade_event')) == 2
    assert len(args['store'].read_records('observation')) == 1


def test_disabled_does_no_io(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'DST_SHADOW_FILTERS_ENABLED', False)
    monkeypatch.setattr(config, 'DST_SHADOW_DB_PATH', tmp_path / 'disabled.sqlite')
    capture_from_worker(object(), symbol='EURUSD', timeframe='M15', bars=[], signals=[], before={}, events=[])
    assert not list(tmp_path.iterdir())


def test_bad_manifest_fails_open(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'DST_SHADOW_FILTERS_ENABLED', True)
    monkeypatch.setattr(config, 'DST_SHADOW_DB_PATH', tmp_path / 'bad.sqlite')
    monkeypatch.setattr(config, 'DST_SHADOW_MANIFEST_PATH', tmp_path / 'missing.json')
    capture_from_worker(object(), symbol='EURUSD', timeframe='M15', bars=[], signals=[], before={}, events=[])
    assert not list(tmp_path.iterdir())


def test_revised_bar_does_not_rewrite_entry(tmp_path, manifest):
    args = inputs(tmp_path, manifest)
    capture_batch(**args)
    before = deepcopy(args['tracker'].annotations)
    args['bars'][701]['high'] += 2
    capture_batch(**args)
    assert args['tracker'].annotations == before
    assert len(args['store'].read_records('observation')) == 4


def test_missing_entry_bar_unknown(tmp_path, manifest):
    args = inputs(tmp_path, manifest)
    args['events'][0][1]['entry_time'] = '2026-11-23T00:01:01'
    capture_batch(**args)
    row = args['store'].read_records('observation')[0]['payload']
    assert set(row['decisions'].values()) == {'unknown'}
    assert set(row['unknown_reasons'].values()) == {'missing_entry_bar'}


def test_input_not_mutated(tmp_path, manifest):
    args = inputs(tmp_path, manifest)
    keys = ('bars', 'signals', 'before', 'events')
    before = deepcopy({k: args[k] for k in keys})
    capture_batch(**args)
    assert {k: args[k] for k in keys} == before
