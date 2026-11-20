import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from services.dema_supertrend_indicators import dst_risk_context, signal_series
from services.dst_shadow_filters import classify, feature_series, load_manifest, manifest_hash


@pytest.fixture
def manifest():
    return load_manifest(Path('docs/experiments/dst-shadow-v1.manifest.json'))


def bars(n=700, start=datetime(2026, 11, 23)):
    return [dict(time=(start + timedelta(minutes=15 * i)).isoformat(),
                 open=100 + i / 10, close=100 + i / 10, high=101 + i / 10,
                 low=99 + i / 10 - i % 7 / 10) for i in range(n)]


@pytest.mark.parametrize('flips,ratio,expected', [
    (2, 1.5, ('kept', 'kept', 'kept')),
    (3, 1.5, ('rejected', 'kept', 'rejected')),
    (2, 1.500001, ('kept', 'rejected', 'rejected')),
])
def test_frozen_thresholds(manifest, flips, ratio, expected):
    assert classify({'flips_last_50': flips, 'atr_ratio': ratio}, manifest) == dict(
        zip(('chop', 'spike', 'combined'), expected))


def test_three_valued_union(manifest):
    assert classify({'flips_last_50': 3}, manifest)['combined'] == 'rejected'
    assert classify({'flips_last_50': 2}, manifest)['combined'] == 'unknown'


@pytest.mark.parametrize('value', [None, True, '2', float('nan'), float('inf'), -1])
def test_invalid_features_are_unknown(manifest, value):
    assert classify({'flips_last_50': value, 'atr_ratio': value}, manifest)['combined'] == 'unknown'
    assert classify({'atr_ratio': 0}, manifest)['spike'] == 'unknown'


def test_prefix_features_do_not_change_with_future_bars():
    data = bars(730)
    full = feature_series(data, signal_series(data))
    for end in range(1, 731):
        prefix = data[:end]
        assert feature_series(prefix, signal_series(prefix))[-1] == full[end - 1]


def test_features_match_existing_context():
    data = bars()
    signals = signal_series(data)
    result = feature_series(data, signals)[-1]
    assert result == dst_risk_context(data, signals)


def test_manifest_mutation_fails_validation(tmp_path, manifest):
    manifest['thresholds']['chop']['value'] = 4
    path = tmp_path / 'changed.json'
    for rehash in (False, True):
        if rehash:
            manifest['manifest_sha256'] = manifest_hash(manifest)
        path.write_text(json.dumps(manifest))
        with pytest.raises(ValueError, match='frozen'):
            load_manifest(path)


def test_warmup_unknown():
    data = bars(110)
    assert all(v is None for v in feature_series(data, signal_series(data))[-1].values())
    data = bars()
    signals = signal_series(data)
    data[20]['high'] = float('nan')
    assert all(v is None for v in feature_series(data, signals)[-1].values())
    signals[-1]['time'] = 'bad'
    with pytest.raises(ValueError, match='alignment'):
        feature_series(data, signals)
