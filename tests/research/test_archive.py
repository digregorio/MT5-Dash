"""Catches lost reversions, partial commits and inconsistent snapshot evidence."""
from dataclasses import replace
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from services.research.archive import HistoryArchive
from services.research.contracts import AttemptRecord, ResearchError, TimeRange
from .helpers import START, bar, coverage, descriptor, request


def archive_at(root):
    return HistoryArchive(root / 'archive.sqlite', root=root, forbidden=[])


def commit(archive, req=None, bars=None, desc=None, report=None, attempts=()):
    req = req or request()
    return archive.commit_chunk(req, [bar()] if bars is None else bars,
                                report or coverage(req), descriptor=desc or descriptor(), attempts=attempts)


def test_bar_revision_reversion_is_not_lost(tmp_path):
    a = archive_at(tmp_path)
    req = request()
    commit(a)
    with a.snapshot() as first:
        assert first.watermark == 1
        commit(a, bars=[bar(close=101)])
        with a.snapshot() as second:
            commit(a)
            assert list(second.read_series(req.series, req.requested))[0].close == 101
            assert list(first.read_series(req.series, req.requested))[0].close == 100
    with a.snapshot() as latest:
        assert list(latest.read_series(req.series, req.requested))[0].close == 100
    with sqlite3.connect(a.path) as db:
        assert db.execute('SELECT count(*) FROM observations').fetchone()[0] == 3
    a.close()


def test_identical_reingestion_has_no_spurious_revision(tmp_path):
    a = archive_at(tmp_path)
    commit(a)
    commit(a)
    assert a.watermark() == 2
    with sqlite3.connect(a.path) as db:
        assert db.execute('SELECT count(*) FROM observations').fetchone()[0] == 1
    a.close()


def test_bars_and_checkpoint_commit_together(tmp_path):
    a = archive_at(tmp_path)
    with sqlite3.connect(a.path) as db:
        db.execute("CREATE TRIGGER interrupt BEFORE INSERT ON attempts BEGIN SELECT RAISE(ABORT, 'interrupted'); END")
    with pytest.raises(sqlite3.IntegrityError, match='interrupted'):
        commit(a, attempts=(AttemptRecord('c1', 1, 'ok'),))
    a.close()
    reopened = archive_at(tmp_path)
    assert reopened.watermark() == 0
    assert reopened.checkpoint('c1') is None
    with reopened.snapshot() as snap:
        assert tuple(snap.read_series(request().series, request().requested)) == ()
        assert snap.series_audit(request().series, request().requested).descriptors == ()
    reopened.close()


def test_physical_sources_with_same_alias_do_not_merge(tmp_path):
    a = archive_at(tmp_path)
    other = descriptor('OtherBroker')
    req = request(other, chunk_id='other')
    commit(a)
    commit(a, req, [bar(close=105)], other)
    with a.snapshot() as snap:
        assert list(snap.read_series(request().series, request().requested))[0].close == 100
        assert list(snap.read_series(req.series, req.requested))[0].close == 105
    a.close()


def test_series_read_is_not_truncated_at_100000_bars(tmp_path):
    a = archive_at(tmp_path)
    count = 100005
    req = request(end=START + count * 300)
    commit(a, req, [bar(START + i * 300) for i in range(count)], report=coverage(req, bars=count))
    with a.snapshot() as snap:
        bars = list(snap.read_series(req.series, req.requested))
        assert len(bars) == count
        assert bars[0].open_time_utc == START
        assert bars[-1].open_time_utc == START + 100004 * 300
    a.close()


def test_series_audit_includes_failed_empty_chunks_at_snapshot(tmp_path):
    a = archive_at(tmp_path)
    req = request()
    err = AttemptRecord('c1', 1, 'error', 'transport', 'offline failure')
    commit(a, req, [], report=coverage(req, status='error', bars=0, errors=('transport',)), attempts=(err,))
    with a.snapshot() as snap:
        commit(a)
        audit = snap.series_audit(req.series, req.requested)
        assert audit.watermark == 1
        assert len(audit.descriptors) == len(audit.checkpoints) == len(audit.attempts) == 1
        assert audit.attempts[0].error_code == 'transport'
        assert audit.unresolved_errors == ('transport',)
        assert audit.effective_segments[0].status == 'error'
    with a.snapshot() as snap:
        audit = snap.series_audit(req.series, req.requested)
        assert len(audit.attempts) == 1
        assert len(audit.checkpoints) == 2
        assert audit.unresolved_errors == ()
        assert audit.effective_segments[0].status == 'complete'
    a.close()


def test_source_uid_cannot_be_rebound(tmp_path):
    a = archive_at(tmp_path)
    commit(a)
    desc = descriptor()
    forged = replace(desc, source=replace(desc.source, broker_server='Other'))
    with pytest.raises(ResearchError, match='source_uid_rebound'):
        commit(a, desc=forged)
    assert a.watermark() == 1
    a.close()


def test_chunk_id_cannot_be_rebound_to_another_range(tmp_path):
    a = archive_at(tmp_path)
    commit(a)
    with pytest.raises(ResearchError, match='chunk_identity_mismatch'):
        commit(a, request(start=START - 300))
    assert a.watermark() == 1
    a.close()


def test_writer_lock_excludes_another_process_and_releases(tmp_path):
    a = archive_at(tmp_path)
    code = '''
from pathlib import Path
import sys
from services.research.archive import HistoryArchive
from services.research.contracts import ResearchError
p = Path(sys.argv[1])
try:
    a = HistoryArchive(p / 'archive.sqlite', root=p, forbidden=[])
except ResearchError as exc:
    print(exc.code)
    sys.exit(2)
a.close()
'''
    run = lambda: subprocess.run([sys.executable, '-B', '-c', code, str(tmp_path)], capture_output=True, text=True)
    result = run()
    assert result.returncode == 2 and 'archive_locked' in result.stdout
    a.close()
    assert run().returncode == 0


def test_archive_rejects_ops_hardlink_and_protected_sidecars(tmp_path):
    protected = tmp_path / 'live.sqlite'
    protected.touch()
    alias = tmp_path / 'alias.sqlite'
    alias.hardlink_to(protected)
    for target in (tmp_path / 'ops.sqlite', alias):
        with pytest.raises(ResearchError, match='unsafe_path'):
            HistoryArchive(target, root=tmp_path, forbidden=[protected])
    sidecar = tmp_path / 'archive.sqlite-wal'
    sidecar.hardlink_to(protected)
    with pytest.raises(ResearchError, match='unsafe_path'):
        archive_at_root = HistoryArchive(tmp_path / 'archive.sqlite', root=tmp_path, forbidden=[protected])
    assert protected.read_bytes() == b''


def test_hardlink_archive_alias_is_rejected_before_second_writer(tmp_path):
    original = archive_at(tmp_path)
    alias = tmp_path / 'archive-alias.sqlite'
    second = None
    try:
        commit(original)
        alias.hardlink_to(original.path)
        assert alias.samefile(original.path)
        try:
            with pytest.raises(ResearchError, match='archive_hardlink'):
                second = HistoryArchive(alias, root=tmp_path, forbidden=[])
        finally:
            if second is not None:
                second.close()
        assert not Path(str(alias) + '.lock').exists()
        assert original.watermark() == 1
        alias.unlink()
        req = request(start=START + 600, end=START + 900, chunk_id='c3')
        commit(original, req, [bar(START + 600)])
    finally:
        original.close()
    reopened = archive_at(tmp_path)
    try:
        with reopened.snapshot() as snap:
            assert snap.watermark == 2
            assert [b.open_time_utc for b in snap.read_series(request().series, TimeRange(START, START + 900))] == [START, START + 600]
    finally:
        reopened.close()


@pytest.mark.parametrize('suffix', ['-wal', '-shm', '-journal', '.lock'])
def test_archive_rejects_unprotected_hardlink_sidecars_without_modifying_them(tmp_path, suffix):
    target = tmp_path / 'other-research-file'
    payload = b'research fixture must stay unchanged'
    target.write_bytes(payload)
    sidecar = tmp_path / ('archive.sqlite' + suffix)
    sidecar.hardlink_to(target)
    archive = None
    try:
        with pytest.raises(ResearchError, match='archive_hardlink'):
            archive = archive_at(tmp_path)
    finally:
        if archive is not None:
            archive.close()
    assert target.read_bytes() == payload
    assert not (tmp_path / 'archive.sqlite').exists()
