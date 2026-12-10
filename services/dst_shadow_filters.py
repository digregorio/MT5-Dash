"""Frozen v1 protocol and causal features; no changes to DST signals."""
from datetime import datetime
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
from statistics import median
from typing import Any, Literal

from services.dema_supertrend_indicators import dema, wilder_atr

Bar = Signal = Trade = Manifest = Observation = dict[str, Any]
Decision = Literal['kept', 'rejected', 'unknown']
CANDIDATES = ('chop', 'spike', 'combined')
FROZEN_HASH = 'cac8982aa199190c2b9c52b114997363df9a29ee03929dc7a4dc764547df279c'


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def digest(value: Any) -> str:
    return sha256(canonical(value).encode()).hexdigest()


def manifest_hash(manifest: Manifest) -> str:
    return digest({k: v for k, v in manifest.items() if k != 'manifest_sha256'})


def validate_manifest(manifest: Manifest) -> None:
    if not isinstance(manifest, dict) or manifest.get('manifest_sha256') != FROZEN_HASH or manifest_hash(manifest) != FROZEN_HASH:
        raise ValueError('Manifest does not match the frozen dst-shadow-v1 protocol')


def load_manifest(path: Path) -> Manifest:
    manifest = json.loads(Path(path).read_text(encoding='utf-8'))
    validate_manifest(manifest)
    return manifest


def broker_time(value: Any) -> datetime:
    if not isinstance(value, str) or len(value) < 19 or value[10] not in ('T', ' '):
        raise ValueError('Expected a broker-local timestamp')
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is not None:
        raise ValueError('Expected a naive broker-local timestamp')
    return stamp


def finite(value: Any) -> bool:
    try:
        return type(value) in (int, float) and isfinite(value)
    except OverflowError:
        return False


def feature_series(bars: list[Bar], signals: list[Signal], *, dema_length: int = 200) -> list[dict]:
    if len(bars) != len(signals):
        raise ValueError('Bar/signal alignment mismatch')
    good_prefix = len(bars)
    previous = None
    for i, (bar, sig) in enumerate(zip(bars, signals)):
        stamp = bar.get('time')
        if sig.get('ready') and sig.get('time') != stamp:
            raise ValueError('Bar/signal time alignment mismatch')
        try:
            now = broker_time(stamp)
            ordered = previous is None or now > previous
            previous = now
        except ValueError:
            ordered = False
        # Both recursive indicators (and hence Supertrend flips) are seeded by
        # the start of the exact window: don't silently reseed after bad OHLC.
        if (not ordered or not all(finite(bar.get(k)) for k in ('open', 'high', 'low', 'close'))
                or not bar['low'] <= min(bar['open'], bar['close']) <= max(bar['open'], bar['close']) <= bar['high']):
            good_prefix = min(i, good_prefix)
    atr = wilder_atr(bars[:good_prefix], 12)
    smooth = dema([b['close'] for b in bars[:good_prefix]], dema_length)
    out = []
    for i, bar in enumerate(bars):
        flips = ratio = distance = None
        if i < good_prefix:
            window = signals[max(0, i - 49):i + 1]
            if len(window) == 50 and all(s.get('ready') and type(s.get('flipped_on_last_bar')) is bool for s in window):
                flips = sum(s['flipped_on_last_bar'] for s in window)
            a = atr[i]
            if finite(a) and a > 0:
                if i >= 110 and all(finite(v) for v in atr[i-99:i+1]):
                    med = median(atr[i-99:i+1])
                    ratio = a / med if med > 0 else None
                if finite(smooth[i]):
                    distance = abs(bar['close'] - smooth[i]) / a
        out.append(dict(flips_last_50=flips, atr_ratio=ratio if finite(ratio) else None,
                        dema_distance_atr=distance if finite(distance) else None))
    return out


def classify(features: dict, manifest: Manifest) -> dict[str, Decision]:
    flips, ratio = features.get('flips_last_50'), features.get('atr_ratio')
    levels = manifest['thresholds']
    chop = ('rejected' if flips >= levels['chop']['value'] else 'kept') if type(flips) is int and 0 <= flips <= 50 else 'unknown'
    spike = ('rejected' if ratio > levels['spike']['value'] else 'kept') if finite(ratio) and ratio > 0 else 'unknown'
    combined = 'rejected' if 'rejected' in (chop, spike) else 'unknown' if 'unknown' in (chop, spike) else 'kept'
    return dict(chop=chop, spike=spike, combined=combined)


def trade_identity(trade: Trade) -> tuple:
    return tuple(trade.get(k) for k in ('symbol', 'timeframe', 'entry_time', 'direction')) + (trade.get('trade_id', trade.get('id')),)


def build_observation(trade: Trade, features: dict, manifest: Manifest, *,
                      source_instance_id: str, snapshot_id: str) -> Observation:
    identity_fields = ('symbol', 'timeframe', 'entry_time', 'direction', 'trade_id')
    clean = {k: features.get(k) if finite(features.get(k)) else None
             for k in ('flips_last_50', 'atr_ratio', 'dema_distance_atr')}
    if type(clean['flips_last_50']) is not int or not 0 <= clean['flips_last_50'] <= 50:
        clean['flips_last_50'] = None
    for k in ('atr_ratio', 'dema_distance_atr'):
        if clean[k] is not None and (clean[k] < 0 or (k == 'atr_ratio' and clean[k] == 0)):
            clean[k] = None
    return dict(zip(identity_fields, trade_identity(trade)), source_instance_id=source_instance_id,
                experiment_id=manifest['experiment_id'], schema_version=manifest['schema_version'],
                manifest_sha256=manifest['manifest_sha256'], snapshot_id=snapshot_id,
                features=clean, decisions=classify(clean, manifest),
                unknown_reasons={k: features.get('reason', 'invalid_or_insufficient_history')
                                 for k, value in clean.items() if value is None})
