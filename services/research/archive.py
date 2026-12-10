"""Append-only research history with one OS-owned writer and WAL snapshots."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3

from .contracts import (
    AttemptRecord, Bar, ChunkAudit, ChunkRequest, CoverageReport, EffectiveSegment,
    ResearchError, SeriesAudit, SourceDescriptor, TimeRange, canonical_json, from_dict,
)
from .identity import assert_research_path, source_uid
from .validation import validate_bar


def _series(key):
    return key.source_uid, key.broker_symbol, key.timeframe


def _model(model, text):
    return from_dict(model, json.loads(text))


class _WriterLock:
    def __init__(self, path):
        self.file = path.open('a+b')
        try:
            self.file.seek(0, 2)
            if self.file.tell() == 0:
                self.file.write(b'0')
                self.file.flush()
            self.file.seek(0)
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            self.file.close()
            raise ResearchError('archive_locked', 'another research writer owns this archive') from exc

    def close(self):
        if not self.file.closed:
            self.file.seek(0)
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(), fcntl.LOCK_UN)
            self.file.close()


class HistoryArchive:
    def __init__(self, path: Path, *, root: Path, forbidden):
        self.root, self.forbidden = Path(root).resolve(), tuple(Path(p) for p in forbidden)
        self.path = assert_research_path(path, root=self.root, forbidden=self.forbidden)
        # SQLite and the OS lock must not follow pre-existing aliases to live files.
        for suffix in ('-wal', '-shm', '-journal', '.lock'):
            assert_research_path(Path(str(self.path) + suffix), root=self.root, forbidden=self.forbidden)
        # Path resolution cannot unify hardlinks, whose distinct names would
        # create independent locks and WALs for the same physical database.
        for suffix in ('', '-wal', '-shm', '-journal', '.lock'):
            candidate = Path(str(self.path) + suffix)
            try:
                links = candidate.stat().st_nlink
            except FileNotFoundError:
                continue
            if links > 1:
                raise ResearchError('archive_hardlink', 'archive files require a single physical name')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = _WriterLock(Path(str(self.path) + '.lock'))
        self._db = None
        try:
            self._db = sqlite3.connect(self.path)
            tables = {row[0] for row in self._db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if tables and 'schema_meta' not in tables:
                raise ResearchError('not_research_archive')
            if 'schema_meta' in tables:
                if self._db.execute('SELECT version FROM schema_meta').fetchall() != [(1,)]:
                    raise ResearchError('unsupported_schema')
            self._db.executescript('''
                CREATE TABLE IF NOT EXISTS schema_meta(version INTEGER NOT NULL);
                INSERT INTO schema_meta SELECT 1 WHERE NOT EXISTS(SELECT 1 FROM schema_meta);
                CREATE TABLE IF NOT EXISTS sources(uid TEXT PRIMARY KEY, identity TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS source_descriptors(hash TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS chunks(
                    seq INTEGER PRIMARY KEY AUTOINCREMENT, chunk_id TEXT NOT NULL,
                    source_uid TEXT NOT NULL, symbol TEXT NOT NULL, timeframe TEXT NOT NULL,
                    start INTEGER NOT NULL, end INTEGER NOT NULL,
                    request TEXT NOT NULL, coverage TEXT NOT NULL, descriptor_hash TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS chunk_lookup ON chunks(chunk_id,seq);
                CREATE INDEX IF NOT EXISTS chunk_series ON chunks(source_uid,symbol,timeframe,start,end,seq);
                CREATE TABLE IF NOT EXISTS observations(
                    source_uid TEXT NOT NULL, symbol TEXT NOT NULL, timeframe TEXT NOT NULL,
                    time INTEGER NOT NULL, seq INTEGER NOT NULL, payload TEXT NOT NULL,
                    PRIMARY KEY(source_uid,symbol,timeframe,time,seq));
                CREATE TABLE IF NOT EXISTS attempts(
                    seq INTEGER NOT NULL, ordinal INTEGER NOT NULL, payload TEXT NOT NULL,
                    PRIMARY KEY(seq,ordinal));
            ''')
            self._db.execute('PRAGMA journal_mode=WAL')
            self._db.execute('PRAGMA synchronous=FULL')
        except BaseException:
            self.close()
            raise

    def watermark(self):
        return self._db.execute('SELECT coalesce(max(seq),0) FROM chunks').fetchone()[0]

    def checkpoint(self, chunk_id):
        row = self._db.execute('SELECT coverage FROM chunks WHERE chunk_id=? ORDER BY seq DESC LIMIT 1',
                               (chunk_id,)).fetchone()
        return _model(CoverageReport, row[0]) if row else None

    def commit_chunk(self, request, bars, coverage, *, descriptor, attempts):
        if coverage.key != request.series or coverage.requested != request.requested or coverage.closed_at_utc != request.closed_at_utc:
            raise ResearchError('coverage_identity_mismatch')
        if descriptor.source.source_uid != request.series.source_uid:
            raise ResearchError('source_identity_mismatch')
        if descriptor.instrument_key is not None and (
                descriptor.instrument_key.source_uid, descriptor.instrument_key.broker_symbol) != (
                    request.series.source_uid, request.series.broker_symbol):
            raise ResearchError('descriptor_instrument_mismatch')
        if any(a.chunk_id != request.chunk_id for a in attempts):
            raise ResearchError('attempt_identity_mismatch')
        with self._db:
            old = self._db.execute('SELECT request FROM chunks WHERE chunk_id=? LIMIT 1', (request.chunk_id,)).fetchone()
            if old and _model(ChunkRequest, old[0]) != request:
                raise ResearchError('chunk_identity_mismatch')
            identity = canonical_json(descriptor.source)
            bound = self._db.execute('SELECT identity FROM sources WHERE uid=?', (request.series.source_uid,)).fetchone()
            if bound and bound[0] != identity:
                raise ResearchError('source_uid_rebound')
            if source_uid(descriptor.source.broker_server, descriptor.source.feed_label) != descriptor.source.source_uid:
                raise ResearchError('invalid_source_uid')
            self._db.execute('INSERT OR IGNORE INTO sources VALUES(?,?)', (request.series.source_uid, identity))
            desc_hash = descriptor.descriptor_hash
            self._db.execute('INSERT OR IGNORE INTO source_descriptors VALUES(?,?)', (desc_hash, canonical_json(descriptor)))
            seq = self._db.execute('''INSERT INTO chunks(chunk_id,source_uid,symbol,timeframe,start,end,request,coverage,descriptor_hash)
                                      VALUES(?,?,?,?,?,?,?,?,?)''',
                (request.chunk_id, *_series(request.series), request.requested.start, request.requested.end,
                 canonical_json(request), canonical_json(coverage), desc_hash)).lastrowid
            seen = set()
            for bar in bars:
                validate_bar(bar)
                if not request.requested.start <= bar.open_time_utc < request.requested.end:
                    raise ResearchError('bar_outside_chunk')
                if bar.open_time_utc in seen:
                    raise ResearchError('duplicate_bar_in_chunk')
                seen.add(bar.open_time_utc)
                payload = canonical_json(bar)
                previous = self._db.execute('''SELECT payload FROM observations
                    WHERE source_uid=? AND symbol=? AND timeframe=? AND time=? ORDER BY seq DESC LIMIT 1''',
                    (*_series(request.series), bar.open_time_utc)).fetchone()
                if not previous or previous[0] != payload:
                    self._db.execute('INSERT INTO observations VALUES(?,?,?,?,?,?)',
                        (*_series(request.series), bar.open_time_utc, seq, payload))
            self._db.executemany('INSERT INTO attempts VALUES(?,?,?)',
                                 [(seq, a.ordinal, canonical_json(a)) for a in attempts])
        return seq

    @contextmanager
    def snapshot(self):
        db = sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True)
        try:
            db.execute('BEGIN')
            watermark = db.execute('SELECT coalesce(max(seq),0) FROM chunks').fetchone()[0]
            yield ArchiveSnapshot(db, watermark)
        finally:
            db.close()

    def close(self):
        if self._db is not None:
            self._db.close()
            self._db = None
        self._lock.close()


class ArchiveSnapshot:
    def __init__(self, db, watermark):
        self._db, self.watermark = db, watermark

    def read_series(self, key, interval):
        rows = self._db.execute('''SELECT payload FROM (
            SELECT payload,time,row_number() OVER(PARTITION BY time ORDER BY seq DESC) AS rank
            FROM observations WHERE source_uid=? AND symbol=? AND timeframe=? AND time>=? AND time<? AND seq<=?
            ) WHERE rank=1 ORDER BY time''', (*_series(key), interval.start, interval.end, self.watermark))
        for row in rows:
            yield _model(Bar, row[0])

    def series_audit(self, key, interval):
        rows = self._db.execute('''SELECT seq,request,coverage,descriptor_hash FROM chunks
            WHERE source_uid=? AND symbol=? AND timeframe=? AND start<? AND end>? AND seq<=? ORDER BY seq''',
            (*_series(key), interval.end, interval.start, self.watermark)).fetchall()
        checkpoints = tuple(ChunkAudit(seq, _model(ChunkRequest, req), _model(CoverageReport, cov), h)
                            for seq, req, cov, h in rows)
        hashes = sorted({c.descriptor_hash for c in checkpoints})
        descriptors = tuple(_model(SourceDescriptor, self._db.execute(
            'SELECT payload FROM source_descriptors WHERE hash=?', (h,)).fetchone()[0]) for h in hashes)
        attempts = tuple(_model(AttemptRecord, row[0]) for c in checkpoints for row in self._db.execute(
            'SELECT payload FROM attempts WHERE seq=? ORDER BY ordinal', (c.sequence,)))
        points = {interval.start, interval.end}
        for c in checkpoints:
            points.update((max(interval.start, c.request.requested.start), min(interval.end, c.request.requested.end)))
            for gap in c.coverage.gaps:
                if gap.interval.start < interval.end and gap.interval.end > interval.start:
                    points.update((max(interval.start, gap.interval.start), min(interval.end, gap.interval.end)))
        segments = []
        ordered = sorted(points)
        for start, end in zip(ordered, ordered[1:]):
            latest = next((c for c in reversed(checkpoints)
                           if c.request.requested.start <= start and c.request.requested.end >= end), None)
            status, reasons, errors = 'unknown', ('unaudited',), ()
            if latest:
                report = latest.coverage
                status, reasons, errors = report.status, report.reasons, report.errors
                gap = next((g for g in report.gaps if g.interval.start <= start and g.interval.end >= end), None)
                if gap:
                    status = {'declared_closed': 'complete', 'unexpected': 'partial',
                              'unknown': 'unknown', 'not_closed': 'partial', 'error': 'error'}[gap.kind]
                    reasons = (gap.kind,)
                elif report.gaps and not errors:
                    status, reasons = 'complete', ()
            segment = EffectiveSegment(TimeRange(start, end), status, reasons, errors)
            if segments and (segments[-1].status, segments[-1].reasons, segments[-1].errors) == (status, reasons, errors):
                segment = EffectiveSegment(TimeRange(segments.pop().interval.start, end), status, reasons, errors)
            segments.append(segment)
        unresolved = tuple(sorted({err for segment in segments for err in segment.errors}))
        return SeriesAudit(key, interval, self.watermark, descriptors, checkpoints, attempts, unresolved, tuple(segments))
