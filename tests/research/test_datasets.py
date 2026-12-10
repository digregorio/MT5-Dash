"""Freeze real SQLite history, then prove identity, integrity and isolation."""
from contextlib import contextmanager
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import sqlite3
from concurrent.futures import ThreadPoolExecutor
import threading

import pytest

from services.research.archive import HistoryArchive
from services.research.contracts import (
    AssetClassEntry, AssetClassMap, AttemptRecord, CalendarProfile, DatasetSpec,
    ResearchError, TimeRange,
)
from services.research.datasets import freeze_dataset, load_series, open_dataset
from .helpers import START, bar, coverage, descriptor, request


@pytest.fixture
def case(tmp_path):
    archive = HistoryArchive(tmp_path / 'archive.sqlite', root=tmp_path, forbidden=[])
    req = request(end=START + 900)
    desc = descriptor()
    archive.commit_chunk(req, [bar(START + i * 300) for i in range(3)],
                         coverage(req, bars=3), descriptor=desc, attempts=())
    yield archive, DatasetSpec((req.series,), req.requested, req.closed_at_utc), tmp_path
    archive.close()


def commit(archive, req=None, bars=None, desc=None, report=None, attempts=()):
    req = req or request(end=START + 900)
    archive.commit_chunk(req, bars if bars is not None else [bar(START + i * 300) for i in range(3)],
                         report or coverage(req, bars=3), descriptor=desc or descriptor(), attempts=attempts)


def bytes_at(path):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in path.iterdir() if p.is_file()}


def test_dataset_id_ignores_location_but_not_selected_content(case):
    archive, spec, root = case
    first = freeze_dataset(archive, spec, root / 'first')
    original_bytes = bytes_at(first.path)
    second = freeze_dataset(archive, spec, root / 'other-root' / 'second')
    assert first.manifest.dataset_id == second.manifest.dataset_id
    commit(archive, bars=[bar(close=101), bar(START + 300), bar(START + 600)])
    changed = freeze_dataset(archive, spec, root / 'changed')
    assert changed.manifest.dataset_id != first.manifest.dataset_id
    assert load_series(first, spec.series[0], spec.interval).bars[0].close == 100
    assert load_series(changed, spec.series[0], spec.interval).bars[0].close == 101
    assert bytes_at(first.path) == original_bytes


def test_unselected_revision_and_attempt_telemetry_do_not_change_id(case):
    archive, spec, root = case
    first = freeze_dataset(archive, spec, root / 'first')
    outside = request(start=START - 300, end=START, chunk_id='outside')
    commit(archive, outside, [bar(START - 300)])
    commit(archive, attempts=(AttemptRecord('c1', 1, 'complete', received=99),))
    second = freeze_dataset(archive, spec, root / 'second')
    assert first.manifest.archive_watermark < second.manifest.archive_watermark
    assert first.manifest.audits != second.manifest.audits
    assert first.manifest.dataset_id == second.manifest.dataset_id


@pytest.mark.parametrize('kind', ['calendar', 'alias', 'class'])
def test_selected_profile_change_changes_dataset_identity(case, kind):
    archive, spec, root = case
    first = freeze_dataset(archive, spec, root / 'first')
    desc = descriptor()
    if kind == 'calendar':
        desc = replace(desc, calendar=replace(desc.calendar, profile_id='24x7-v2'))
    elif kind == 'alias':
        desc = replace(desc, aliases={'GOLD': 'METAL'})
    else:
        desc = replace(desc, asset_classes=AssetClassMap('v2', (AssetClassEntry(spec.series[0].source_uid, 'GOLD', 'metals'),)))
    commit(archive, request(chunk_id='new-profile', end=START + 900), desc=desc)
    second = freeze_dataset(archive, spec, root / 'second')
    assert first.manifest.dataset_id != second.manifest.dataset_id


def test_dataset_has_no_cost_dependency(case):
    from services.research.contracts import CostProfile, fingerprint
    archive, spec, root = case
    first = freeze_dataset(archive, spec, root / 'first')
    baseline = CostProfile('baseline', ())
    stress = replace(baseline, version='stress')
    assert fingerprint(baseline) != fingerprint(stress)
    second = freeze_dataset(archive, spec, root / 'second')
    assert first.manifest.dataset_id == second.manifest.dataset_id


def test_freeze_joins_bars_checkpoints_errors_and_descriptors(case):
    archive, spec, root = case
    missing = request(start=START + 900, end=START + 1200, chunk_id='failed')
    commit(archive, missing, [], report=coverage(missing, status='error', bars=0, errors=('transport',)),
           attempts=(AttemptRecord('failed', 1, 'error', 'transport'),))
    spec = replace(spec, evaluation=TimeRange(START, START + 1200), closed_at_utc=START + 1200)
    with pytest.raises(ResearchError, match='dataset_incomplete'):
        freeze_dataset(archive, spec, root / 'blocked')
    assert not (root / 'blocked').exists()
    partial = freeze_dataset(archive, spec, root / 'partial', allow_partial=True)
    audit = partial.manifest.audits[0]
    assert len(audit.checkpoints) == 2 and len(audit.descriptors) == len(audit.attempts) == 1
    assert audit.unresolved_errors == ('transport',)
    selected = load_series(partial, spec.series[0], spec.interval)
    assert len(selected.bars) == 3
    assert selected.coverage.status != 'complete' and 'transport' in selected.coverage.errors
    assert selected.instrument.historical_assumption == 'current metadata assumed'


def test_resolved_transport_error_is_audit_not_current_gap(case):
    archive, spec, root = case
    req = request(end=START + 900)
    commit(archive, req, [], report=coverage(req, status='error', bars=0, errors=('transport',)),
           attempts=(AttemptRecord('c1', 1, 'error', 'transport'),))
    commit(archive, req)
    handle = freeze_dataset(archive, spec, root / 'resolved')
    assert handle.manifest.audits[0].attempts[0].error_code == 'transport'
    assert load_series(handle, spec.series[0], spec.interval).coverage.status == 'complete'


def test_freeze_recomputes_coverage_instead_of_trusting_checkpoint(case):
    archive, spec, root = case
    spec = replace(spec, evaluation=TimeRange(START, START + 1200), closed_at_utc=START + 1200)
    req = request(end=START + 1200, chunk_id='lying-report')
    commit(archive, req, [bar(START + i * 300) for i in range(3)], report=coverage(req, bars=4))
    with pytest.raises(ResearchError, match='dataset_incomplete'):
        freeze_dataset(archive, spec, root / 'blocked')


def test_unknown_calendar_requires_explicit_partial(case):
    archive, spec, root = case
    desc = replace(descriptor(), calendar=CalendarProfile('unknown', (), 'UTC', (), ()))
    commit(archive, request(end=START + 900, chunk_id='unknown'), desc=desc)
    with pytest.raises(ResearchError, match='dataset_incomplete'):
        freeze_dataset(archive, spec, root / 'blocked')
    handle = freeze_dataset(archive, spec, root / 'partial', allow_partial=True)
    assert load_series(handle, spec.series[0], spec.interval).coverage.status == 'unknown'


def test_conflicting_descriptors_block_freeze(case):
    archive, spec, root = case
    req = request(start=START + 900, end=START + 1200, chunk_id='conflicting')
    changed = replace(descriptor(), instrument=replace(descriptor().instrument, point_size=.1))
    commit(archive, req, [bar(START + 900)], changed, coverage(req))
    spec = replace(spec, evaluation=TimeRange(START, START + 1200), closed_at_utc=START + 1200)
    with pytest.raises(ResearchError, match='conflicting_descriptors'):
        freeze_dataset(archive, spec, root / 'conflict', allow_partial=True)


def test_freeze_uses_one_snapshot_for_rows_and_audit(case, monkeypatch):
    archive, spec, root = case
    original = archive.snapshot
    @contextmanager
    def concurrent_snapshot():
        with original() as snap:
            commit(archive, bars=[bar(close=102), bar(START + 300), bar(START + 600)])
            yield snap
    monkeypatch.setattr(archive, 'snapshot', concurrent_snapshot)
    handle = freeze_dataset(archive, spec, root / 'frozen')
    assert handle.manifest.archive_watermark == handle.manifest.audits[0].watermark == 1
    assert len(handle.manifest.audits[0].checkpoints) == 1
    assert load_series(handle, spec.series[0], spec.interval).bars[0].close == 100


def test_tampered_dataset_fails_before_strategy_load(case):
    archive, spec, root = case
    handle = freeze_dataset(archive, spec, root / 'frozen')
    with sqlite3.connect(handle.path / 'bars.sqlite') as db:
        db.execute('DELETE FROM bars WHERE time=?', (START,))
    adapter_calls = 0
    with pytest.raises(ResearchError, match='dataset_hash_mismatch'):
        load_series(handle, spec.series[0], spec.interval)
        adapter_calls += 1
    assert adapter_calls == 0


def test_incomplete_or_corrupt_manifest_is_rejected(case):
    archive, spec, root = case
    incomplete = root / 'incomplete'
    incomplete.mkdir()
    with pytest.raises(ResearchError, match='dataset_'):
        open_dataset(incomplete)
    handle = freeze_dataset(archive, spec, root / 'frozen')
    (handle.path / 'manifest.json').write_text('{not json', encoding='utf-8')
    with pytest.raises(ResearchError, match='dataset_'):
        open_dataset(handle.path)


def test_existing_destination_is_verified_not_overwritten(case):
    archive, spec, root = case
    first = freeze_dataset(archive, spec, root / 'frozen')
    before = bytes_at(first.path)
    assert freeze_dataset(archive, spec, first.path).manifest.dataset_id == first.manifest.dataset_id
    assert bytes_at(first.path) == before
    commit(archive, bars=[bar(close=104), bar(START + 300), bar(START + 600)])
    with pytest.raises(ResearchError, match='dataset_destination_conflict'):
        freeze_dataset(archive, spec, first.path)
    assert bytes_at(first.path) == before


def test_corrupt_existing_destination_is_not_reused(case):
    archive, spec, root = case
    first = freeze_dataset(archive, spec, root / 'frozen')
    with sqlite3.connect(first.path / 'bars.sqlite') as db:
        db.execute('DELETE FROM bars')
    before = bytes_at(first.path)
    with pytest.raises(ResearchError, match='dataset_hash_mismatch'):
        freeze_dataset(archive, spec, first.path)
    assert bytes_at(first.path) == before


def test_dataset_staging_and_destination_share_filesystem(case, monkeypatch):
    archive, spec, root = case
    original = Path.rename
    calls = []
    def rename(source, destination):
        calls.append((source, Path(destination)))
        assert source.parent == Path(destination).parent
        assert source.stat().st_dev == source.parent.stat().st_dev
        return original(source, destination)
    monkeypatch.setattr(Path, 'rename', rename)
    freeze_dataset(archive, spec, root / 'datasets' / 'frozen')
    assert len(calls) == 1


def test_concurrent_publication_verifies_winner(case, monkeypatch):
    archive, spec, root = case
    original = Path.rename
    barrier = threading.Barrier(2)
    def rename(source, destination):
        barrier.wait(timeout=30)
        return original(source, destination)
    monkeypatch.setattr(Path, 'rename', rename)
    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(freeze_dataset, archive, spec, root / 'frozen') for _ in range(2)]
        results = [future.result() for future in futures]
    assert results[0].manifest.dataset_id == results[1].manifest.dataset_id
    assert sorted(p.name for p in root.iterdir() if p.is_dir()) == ['frozen']


def test_load_uses_read_only_sqlite_and_does_not_create_sidecars(case, monkeypatch):
    archive, spec, root = case
    handle = freeze_dataset(archive, spec, root / 'frozen')
    before = bytes_at(handle.path)
    original = sqlite3.connect
    calls = []
    def connect(database, *args, **kwargs):
        calls.append((database, kwargs))
        assert 'mode=ro' in str(database) and kwargs.get('uri') is True
        return original(database, *args, **kwargs)
    monkeypatch.setattr(sqlite3, 'connect', connect)
    assert len(load_series(handle, spec.series[0], spec.interval).bars) == 3
    assert calls and bytes_at(handle.path) == before


def test_protected_dataset_paths_are_rejected_before_writing(tmp_path):
    protected = tmp_path / 'live'
    protected.mkdir()
    archive = HistoryArchive(tmp_path / 'archive.sqlite', root=tmp_path, forbidden=[protected])
    req = request()
    commit(archive, req, [bar()], report=coverage(req))
    spec = DatasetSpec((req.series,), req.requested, req.closed_at_utc)
    for target in (protected / 'dataset', tmp_path / '..' / 'outside-research'):
        with pytest.raises(ResearchError, match='unsafe_path'):
            freeze_dataset(archive, spec, target)
    assert list(protected.iterdir()) == []
    archive.close()


def test_load_rejects_unselected_series_or_outside_interval(case):
    archive, spec, root = case
    handle = freeze_dataset(archive, spec, root / 'frozen')
    with pytest.raises(ResearchError, match='dataset_series_not_selected'):
        load_series(handle, replace(spec.series[0], broker_symbol='OTHER'), spec.interval)
    with pytest.raises(ResearchError, match='dataset_interval_outside_selection'):
        load_series(handle, spec.series[0], TimeRange(START - 300, START + 300))


def test_context_and_tail_are_frozen_but_invalid_boundaries_fail(case):
    archive, spec, root = case
    expanded = replace(spec, evaluation=TimeRange(START + 300, START + 600),
                       context=TimeRange(START, START + 300), tail=TimeRange(START + 600, START + 900))
    handle = freeze_dataset(archive, expanded, root / 'frozen')
    assert len(load_series(handle, spec.series[0], expanded.interval).bars) == 3
    with pytest.raises(ResearchError, match='invalid_dataset_spec'):
        freeze_dataset(archive, replace(expanded, context=TimeRange(START, START + 600)), root / 'bad')


def test_subset_load_reports_only_its_interval_and_effective_quality(case):
    archive, spec, root = case
    missing = request(start=START + 900, end=START + 1200, chunk_id='failed')
    commit(archive, missing, [], report=coverage(missing, status='error', bars=0, errors=('transport',)))
    expanded = replace(spec, evaluation=TimeRange(START, START + 1200), closed_at_utc=START + 1200)
    handle = freeze_dataset(archive, expanded, root / 'partial', allow_partial=True)
    selected = load_series(handle, spec.series[0], TimeRange(START, START + 300))
    assert selected.coverage.requested == TimeRange(START, START + 300)
    assert selected.coverage.bars == 1 and selected.coverage.status == 'complete'
    assert selected.coverage.errors == ()


def test_rows_changed_between_open_and_load_are_never_returned(case, monkeypatch):
    from services.research import datasets
    archive, spec, root = case
    handle = freeze_dataset(archive, spec, root / 'frozen')
    original = datasets.open_dataset
    def tamper_after_verification(*args, **kwargs):
        verified = original(*args, **kwargs)
        with sqlite3.connect(handle.path / 'bars.sqlite') as db:
            db.execute('DELETE FROM bars WHERE time=?', (START,))
        return verified
    monkeypatch.setattr(datasets, 'open_dataset', tamper_after_verification)
    with pytest.raises(ResearchError, match='dataset_hash_mismatch'):
        load_series(handle, spec.series[0], spec.interval)


def test_dataset_from_other_archive_root_has_same_id(case):
    archive, spec, root = case
    first = freeze_dataset(archive, spec, root / 'first')
    other_root = root / 'another-machine'
    other = HistoryArchive(other_root / 'archive.sqlite', root=other_root, forbidden=[])
    commit(other)
    second = freeze_dataset(other, spec, other_root / 'datasets' / 'second')
    assert first.manifest.dataset_id == second.manifest.dataset_id
    other.close()


def test_existing_winner_may_have_different_audit_telemetry(case):
    archive, spec, root = case
    winner = freeze_dataset(archive, spec, root / 'winner')
    commit(archive, attempts=(AttemptRecord('c1', 1, 'complete', received=3),))
    candidate = freeze_dataset(archive, spec, root / 'winner')
    assert candidate.manifest == winner.manifest
    assert candidate.manifest.archive_watermark < archive.watermark()


def test_declared_nonoverlapping_instrument_regimes_can_be_frozen(case):
    archive, spec, root = case
    first = replace(descriptor(), instrument=replace(descriptor().instrument, effective_range=spec.interval))
    commit(archive, request(end=START + 900, chunk_id='first-regime'), desc=first)
    interval = TimeRange(START + 900, START + 1200)
    second = replace(descriptor(), instrument=replace(descriptor().instrument, point_size=.1, effective_range=interval))
    req = request(start=interval.start, end=interval.end, chunk_id='second-regime')
    commit(archive, req, [bar(interval.start)], second, coverage(req))
    expanded = replace(spec, evaluation=TimeRange(START, interval.end), closed_at_utc=interval.end)
    handle = freeze_dataset(archive, expanded, root / 'frozen')
    assert load_series(handle, spec.series[0], interval).instrument.point_size == .1
    with pytest.raises(ResearchError, match='dataset_descriptor_regime_crossing'):
        load_series(handle, spec.series[0], expanded.interval)


def test_unclosed_bars_are_rejected_even_for_diagnostic_freeze(case):
    archive, spec, root = case
    with pytest.raises(ResearchError, match='invalid_dataset_bar'):
        freeze_dataset(archive, replace(spec, closed_at_utc=START + 650), root / 'bad', allow_partial=True)


def test_dataset_read_is_not_truncated_at_100000_bars(tmp_path):
    archive = HistoryArchive(tmp_path / 'archive.sqlite', root=tmp_path, forbidden=[])
    count = 100005
    req = request(end=START + count * 300)
    commit(archive, req, [bar(START + i * 300) for i in range(count)], report=coverage(req, bars=count))
    spec = DatasetSpec((req.series,), req.requested, req.closed_at_utc)
    handle = freeze_dataset(archive, spec, tmp_path / 'frozen')
    loaded = load_series(handle, spec.series[0], spec.interval)
    assert len(loaded.bars) == count
    assert loaded.bars[-1].open_time_utc == START + 100004 * 300
    archive.close()
