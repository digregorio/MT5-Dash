"""Consistent, content-addressed research snapshots with read-only consumers.

The semantic hash excludes ingestion telemetry. A separate manifest checksum
detects accidental corruption of that telemetry without changing dataset IDs.
Neither checksum authenticates a publisher against a malicious re-signer.
"""
from contextlib import closing
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile

from .contracts import (
    AssetClassMap, Bar, CoverageReport, DatasetHandle, DatasetManifest, DatasetSpec,
    InstrumentKey, ResearchError, SeriesData, SourceDescriptor, TIMEFRAME_SECONDS,
    TimeRange, canonical_json, fingerprint, from_dict, to_jsonable,
)
from .identity import assert_research_path
from .validation import audit_coverage, validate_bar


def _series_id(key):
    return fingerprint(key)


def _validate_spec(spec):
    if (not spec.series or len(set(spec.series)) != len(spec.series)
            or type(spec.closed_at_utc) is not int
            or spec.coverage_policy not in {'require_complete', 'allow_partial'}
            or (spec.context and spec.context.end != spec.evaluation.start)
            or (spec.tail and spec.tail.start != spec.evaluation.end)):
        raise ResearchError('invalid_dataset_spec')
    # Order in an input list is not part of a physical series identity.
    return replace(spec, series=tuple(sorted(spec.series, key=canonical_json)))


def _rows_hash(bars):
    digest = hashlib.sha256(b'[')
    for i, bar in enumerate(bars):
        if i:
            digest.update(b',')
        digest.update(canonical_json(bar).encode('utf-8'))
    digest.update(b']')
    return digest.hexdigest()


def _selected_descriptor(desc, key):
    return replace(desc, aliases={key.broker_symbol: desc.aliases.get(key.broker_symbol, key.broker_symbol)},
                   asset_classes=AssetClassMap(desc.asset_classes.version, tuple(
                       e for e in desc.asset_classes.entries
                       if (e.source_uid, e.broker_symbol) == (key.source_uid, key.broker_symbol))),
                   instrument_key=InstrumentKey(key.source_uid, key.broker_symbol))


def _resolve_descriptors(audit, interval):
    """Resolve refreshed chunks first; never select conflicting metadata by order."""
    lookup = {desc.descriptor_hash: _selected_descriptor(desc, audit.key) for desc in audit.descriptors}
    points = sorted({interval.start, interval.end} | {
        max(interval.start, min(interval.end, t))
        for chunk in audit.checkpoints for t in (chunk.request.requested.start, chunk.request.requested.end)})
    ranges, active = [], {}
    for start, end in zip(points, points[1:]):
        latest = next((c for c in reversed(audit.checkpoints)
                       if c.request.requested.start <= start and c.request.requested.end >= end), None)
        if latest is None:
            continue
        desc = lookup[latest.descriptor_hash]
        digest = desc.descriptor_hash
        active[digest] = desc
        if ranges and ranges[-1]['descriptor'] == digest and ranges[-1]['end'] == start:
            ranges[-1]['end'] = end
        else:
            ranges.append({'start': start, 'end': end, 'descriptor': digest})
    if not active:
        raise ResearchError('missing_dataset_descriptor', details={'series': to_jsonable(audit.key)})
    descriptors = list(active.values())
    for i, first in enumerate(descriptors):
        for second in descriptors[i + 1:]:
            a, b = first.instrument.effective_range, second.instrument.effective_range
            if a.start < b.end and b.start < a.end:
                raise ResearchError('conflicting_descriptors', details={'series': to_jsonable(audit.key)})
    # A descriptor attached to a chunk outside its declared regime is not a
    # resolved historical regime, even if another descriptor happens to fit.
    outside = any(active[r['descriptor']].instrument.effective_range.start > r['start'] or
                  active[r['descriptor']].instrument.effective_range.end < r['end'] for r in ranges)
    return active, ranges, outside


def _effective_coverage(key, bars, spec, audit, descriptors, ranges, outside):
    # Recompute each resolved descriptor segment using its frozen calendar.
    reports = []
    covered = set()
    for segment in ranges:
        interval = TimeRange(segment['start'], segment['end'])
        selected = tuple(b for b in bars if interval.start <= b.open_time_utc < interval.end)
        covered.update(b.open_time_utc for b in selected)
        reports.append(audit_coverage(key, selected, interval,
            calendar=descriptors[segment['descriptor']].calendar, closed_at_utc=spec.closed_at_utc))
    errors = sorted(set(audit.unresolved_errors) | {e for r in reports for e in r.errors})
    reasons = {reason for r in reports for reason in r.reasons}
    statuses = {r.status for r in reports} | {s.status for s in audit.effective_segments}
    reasons.update(reason for s in audit.effective_segments if s.status != 'complete' for reason in s.reasons)
    if outside:
        reasons.add('instrument_metadata_outside_range')
        statuses.add('partial')
    if len(covered) != len(bars):
        reasons.add('unaudited_bars')
        statuses.add('unknown')
    status = ('error' if errors or 'error' in statuses else 'unknown' if 'unknown' in statuses else
              'partial' if statuses - {'complete'} else 'complete')
    return CoverageReport(key, spec.interval, spec.closed_at_utc, status, len(bars),
        bars[0].open_time_utc if bars else None, bars[-1].open_time_utc if bars else None,
        errors=tuple(errors), gaps=tuple(g for r in reports for g in r.gaps), reasons=tuple(sorted(reasons)))


def _validate_rows(key, bars, spec):
    previous = None
    for bar in bars:
        validate_bar(bar)
        t = bar.open_time_utc
        if (not spec.interval.start <= t < spec.interval.end
                or t + TIMEFRAME_SECONDS[key.timeframe] > spec.closed_at_utc
                or t % TIMEFRAME_SECONDS[key.timeframe]
                or (previous is not None and t <= previous)):
            raise ResearchError('invalid_dataset_bar')
        previous = t


def _no_links(path):
    for p in (path, path / 'manifest.json', path / 'bars.sqlite'):
        if p.is_symlink() or (p.is_file() and p.stat().st_nlink > 1):
            raise ResearchError('unsafe_path', 'dataset files must not be filesystem aliases')


def _rename_without_overwrite(source, destination):
    if os.name == 'nt':
        source.rename(destination)  # Windows MoveFile: fails even for an empty target.
        return
    # POSIX rename() may overwrite an empty directory. Fail closed on platforms
    # without an atomic no-replace primitive rather than emulate it with exists().
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    if not hasattr(libc, 'renameat2'):
        raise ResearchError('atomic_publication_unsupported')
    rename = libc.renameat2
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(-100, os.fsencode(source), -100, os.fsencode(destination), 1):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(destination))


def freeze_dataset(archive, spec, destination, *, allow_partial=False):
    spec = _validate_spec(spec)
    destination = assert_research_path(destination, root=archive.root, forbidden=archive.forbidden)
    _no_links(destination)
    for name in ('bars.sqlite', 'manifest.json'):
        assert_research_path(destination / name, root=archive.root, forbidden=archive.forbidden)
    selected, audits, rows, hashes = [], [], {}, {}
    with archive.snapshot() as snapshot:
        watermark = snapshot.watermark
        for key in spec.series:
            bars = tuple(snapshot.read_series(key, spec.interval))
            audit = snapshot.series_audit(key, spec.interval)
            if audit.watermark != watermark:
                raise ResearchError('inconsistent_archive_snapshot')
            _validate_rows(key, bars, spec)
            descriptors, ranges, outside = _resolve_descriptors(audit, spec.interval)
            report = _effective_coverage(key, bars, spec, audit, descriptors, ranges, outside)
            if report.status != 'complete' and not allow_partial:
                raise ResearchError('dataset_incomplete', details={'coverage': to_jsonable(report)})
            sid = _series_id(key)
            hashes[sid] = _rows_hash(bars)
            rows[sid] = bars
            selected.append({'key': key, 'row_hash': hashes[sid], 'coverage': report,
                             'descriptors': descriptors, 'descriptor_ranges': ranges})
            audits.append(audit)
    # Explicit permission permits a partial artifact; it is not a data property
    # and does not change the ID of an already complete selection.
    semantic = {'dataset_schema': 1, 'spec': spec, 'series': selected}
    manifest = DatasetManifest(fingerprint(semantic), to_jsonable(semantic), hashes, watermark, tuple(audits))
    if destination.exists():
        existing = open_dataset(destination)
        if existing.manifest.dataset_id != manifest.dataset_id:
            raise ResearchError('dataset_destination_conflict')
        return existing
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f'.{destination.name}.staging-', dir=destination.parent))
    try:
        with closing(sqlite3.connect(staging / 'bars.sqlite')) as db:
            db.execute('PRAGMA journal_mode=DELETE')
            db.execute('CREATE TABLE bars(series_id TEXT NOT NULL,time INTEGER NOT NULL,payload TEXT NOT NULL,PRIMARY KEY(series_id,time))')
            for sid, bars in rows.items():
                db.executemany('INSERT INTO bars VALUES(?,?,?)',
                               ((sid, bar.open_time_utc, canonical_json(bar)) for bar in bars))
            db.commit()
        payload = to_jsonable(manifest)
        payload['_integrity'] = fingerprint(manifest)
        (staging / 'manifest.json').write_text(canonical_json(payload) + '\n', encoding='utf-8')
        open_dataset(staging)
        try:
            _rename_without_overwrite(staging, destination)
        except OSError:
            if not destination.exists():
                raise
            existing = open_dataset(destination)
            if existing.manifest.dataset_id != manifest.dataset_id:
                raise ResearchError('dataset_destination_conflict')
            return existing
        return open_dataset(destination)
    finally:
        if staging.exists():
            shutil.rmtree(staging)  # only the unique directory this call created


def _read_bars(db, sid):
    for time, payload in db.execute('SELECT time,payload FROM bars WHERE series_id=? ORDER BY time', (sid,)):
        bar = from_dict(Bar, json.loads(payload))
        if bar.open_time_utc != time:
            raise ResearchError('dataset_hash_mismatch')
        yield bar


def _slice_audit(audit, interval):
    segments = tuple(replace(s, interval=TimeRange(max(interval.start, s.interval.start),
                                                  min(interval.end, s.interval.end)))
                     for s in audit.effective_segments
                     if s.interval.start < interval.end and s.interval.end > interval.start)
    return replace(audit, requested=interval, effective_segments=segments,
                   unresolved_errors=tuple(sorted({e for s in segments for e in s.errors})),
                   checkpoints=tuple(c for c in audit.checkpoints
                       if c.request.requested.start < interval.end and c.request.requested.end > interval.start))


def open_dataset(path, *, verify=True):
    path = Path(path).absolute()
    _no_links(path)
    if not (path / 'manifest.json').is_file() or not (path / 'bars.sqlite').is_file():
        raise ResearchError('dataset_incomplete')
    try:
        payload = json.loads((path / 'manifest.json').read_text(encoding='utf-8'))
        checksum = payload.pop('_integrity')
        manifest = from_dict(DatasetManifest, payload)
        if verify:
            if (checksum != fingerprint(manifest) or manifest.dataset_id != fingerprint(manifest.semantic)
                    or manifest.semantic['dataset_schema'] != 1):
                raise ResearchError('dataset_hash_mismatch')
            spec = _validate_spec(from_dict(DatasetSpec, manifest.semantic['spec']))
            entries = manifest.semantic['series']
            expected = {_series_id(key) for key in spec.series}
            if (set(manifest.row_hashes) != expected or len(entries) != len(expected)
                    or {_series_id(from_dict(type(spec.series[0]), e['key'])) for e in entries} != expected):
                raise ResearchError('dataset_hash_mismatch')
            with closing(sqlite3.connect((path / 'bars.sqlite').as_uri() + '?mode=ro', uri=True)) as db:
                if db.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
                    raise ResearchError('dataset_hash_mismatch')
                actual = {row[0] for row in db.execute('SELECT DISTINCT series_id FROM bars')}
                if actual - expected:
                    raise ResearchError('dataset_hash_mismatch')
                for key in spec.series:
                    sid = _series_id(key)
                    bars = tuple(_read_bars(db, sid))
                    _validate_rows(key, bars, spec)
                    entry = next(e for e in entries if fingerprint(e['key']) == sid)
                    if _rows_hash(bars) != manifest.row_hashes[sid] or entry['row_hash'] != manifest.row_hashes[sid]:
                        raise ResearchError('dataset_hash_mismatch')
        return DatasetHandle(path, manifest)
    except ResearchError as exc:
        if exc.code.startswith('dataset_'):
            raise
        raise ResearchError('dataset_hash_mismatch') from exc
    except (OSError, ValueError, TypeError, KeyError, AttributeError, sqlite3.Error) as exc:
        raise ResearchError('dataset_hash_mismatch') from exc


def load_series(dataset, key, interval):
    # Reverify at use, including handles obtained with verify=False or before a
    # subsequent file mutation. No strategy receives unchecked rows.
    checked = open_dataset(dataset.path)
    if checked.manifest.dataset_id != dataset.manifest.dataset_id:
        raise ResearchError('dataset_hash_mismatch')
    spec = from_dict(DatasetSpec, checked.manifest.semantic['spec'])
    if key not in spec.series:
        raise ResearchError('dataset_series_not_selected')
    if interval.start < spec.interval.start or interval.end > spec.interval.end:
        raise ResearchError('dataset_interval_outside_selection')
    entry = next(e for e in checked.manifest.semantic['series'] if fingerprint(e['key']) == _series_id(key))
    regimes = {r['descriptor'] for r in entry['descriptor_ranges'] if r['start'] < interval.end and r['end'] > interval.start}
    if len(regimes) != 1:
        raise ResearchError('dataset_descriptor_regime_crossing')
    desc = from_dict(SourceDescriptor, entry['descriptors'][next(iter(regimes))])
    with closing(sqlite3.connect((checked.path / 'bars.sqlite').as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('BEGIN')
        all_bars = tuple(_read_bars(db, _series_id(key)))
        if _rows_hash(all_bars) != checked.manifest.row_hashes[_series_id(key)]:
            raise ResearchError('dataset_hash_mismatch')
        _validate_rows(key, all_bars, spec)
        bars = tuple(bar for bar in all_bars if interval.start <= bar.open_time_utc < interval.end)
    audit = _slice_audit(next(a for a in checked.manifest.audits if a.key == key), interval)
    descriptors, ranges, outside = _resolve_descriptors(audit, interval)
    subset = replace(spec, evaluation=interval, context=None, tail=None)
    coverage = _effective_coverage(key, bars, subset, audit, descriptors, ranges, outside)
    return SeriesData(key, bars, desc.instrument, desc.clock, desc.calendar, coverage)
