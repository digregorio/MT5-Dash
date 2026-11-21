"""Append-only experiment archive. Operational storage is never opened here."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any
from uuid import uuid4
import zlib

from services.dst_shadow_filters import FROZEN_HASH, canonical, digest, trade_identity, validate_manifest

Batch = dict[str, Any]
KINDS = ('batch', 'observation', 'trade_event', 'conflict', 'preparation')
COLLECTOR_VERSION = 'dst-shadow-capture/v1'


def observation_identity(row):
    return [row['experiment_id'], row['source_instance_id'], *trade_identity(row)]


class DstShadowStore:
    def __init__(self, path: Path, *, readonly=False, manifest=None):
        self.path = Path(path).resolve()
        self.readonly = readonly
        if manifest is not None:
            validate_manifest(manifest)
        if not readonly:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self._connect() as conn:
                conn.execute('PRAGMA journal_mode=WAL')
                conn.executescript('''
                    CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                    CREATE TABLE IF NOT EXISTS snapshots (hash TEXT PRIMARY KEY, payload BLOB NOT NULL);
                    CREATE TABLE IF NOT EXISTS records (
                        id INTEGER PRIMARY KEY, kind TEXT NOT NULL, identity TEXT NOT NULL,
                        payload_hash TEXT NOT NULL, payload TEXT NOT NULL, recorded_at TEXT NOT NULL,
                        UNIQUE(kind, identity, payload_hash));
                    CREATE INDEX IF NOT EXISTS records_kind_id ON records(kind, id);
                    CREATE INDEX IF NOT EXISTS records_identity ON records(kind, identity, id);
                ''')
                for key, value in dict(source_instance_id=str(uuid4()), manifest_sha256=FROZEN_HASH,
                                       collector_version=COLLECTOR_VERSION).items():
                    conn.execute('INSERT OR IGNORE INTO metadata VALUES (?,?)', (key, value))
                if manifest is not None:
                    conn.execute('INSERT OR IGNORE INTO metadata VALUES (?,?)', ('manifest', canonical(manifest)))
        meta = self.metadata()
        if meta.get('manifest_sha256') != FROZEN_HASH or not meta.get('source_instance_id'):
            raise ValueError('Archive does not match the frozen protocol')
        if 'manifest' in meta:
            validate_manifest(json.loads(meta['manifest']))
        self.source_instance_id = meta['source_instance_id']

    @contextmanager
    def _connect(self):
        uri = self.path.as_uri() + ('?mode=ro' if self.readonly else '?mode=rwc')
        conn = sqlite3.connect(uri, uri=True, timeout=0.1)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def metadata(self):
        with self._connect() as conn:
            return dict(conn.execute('SELECT key,value FROM metadata').fetchall())

    @staticmethod
    def _insert(conn, kind, identity, payload, *, revision=False):
        key, body, hashed = canonical(identity), canonical(payload), digest(payload)
        row = conn.execute('SELECT id FROM records WHERE kind=? AND identity=? AND payload_hash=?',
                           (kind, key, hashed)).fetchone()
        if row:
            return row['id']
        previous = conn.execute('SELECT id FROM records WHERE kind=? AND identity=? ORDER BY id LIMIT 1',
                                (kind, key)).fetchone() if revision else None
        cursor = conn.execute('INSERT INTO records(kind,identity,payload_hash,payload,recorded_at) VALUES (?,?,?,?,?)',
                              (kind, key, hashed, body, datetime.now(timezone.utc).isoformat()))
        if previous:
            DstShadowStore._insert(conn, 'conflict', [kind, identity, hashed],
                                   dict(kind=kind, canonical_id=previous['id'], revision_id=cursor.lastrowid))
        return cursor.lastrowid

    def append_batch(self, batch: Batch) -> str:
        snapshot = batch['snapshot']
        snapshot_id = digest(snapshot)
        body = {k: v for k, v in batch.items() if k not in ('snapshot', 'events')}
        body.update(snapshot_id=snapshot_id, source_instance_id=self.source_instance_id)
        stream = [self.source_instance_id, batch['symbol'], batch['timeframe']]
        identity = [*stream, snapshot.get('bars', [{}])[-1].get('time') if snapshot.get('bars') else None]
        with self._connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            latest = conn.execute('SELECT id,payload FROM records WHERE kind=? AND identity=? ORDER BY id DESC LIMIT 1',
                                  ('batch', canonical(identity))).fetchone()
            if latest and not batch.get('events'):
                old = json.loads(latest['payload'])
                # The checkpoint advances after the first application of a
                # window. That alone does not create a new input window.
                if all(old.get(k) == v for k, v in body.items() if k != 'before'):
                    return snapshot_id
            conn.execute('INSERT OR IGNORE INTO snapshots VALUES (?,?)',
                         (snapshot_id, zlib.compress(canonical(snapshot).encode(), level=3)))
            batch_id = self._insert(conn, 'batch', identity, body, revision=True)
            for order, (event, trade) in enumerate(batch.get('events', [])):
                event_key = [*stream, event, *trade_identity(trade)]
                event_body = dict(event=event, trade=trade, source_instance_id=self.source_instance_id,
                                  batch_id=batch_id, order=order, snapshot_id=snapshot_id,
                                  entry_identity=['dst-shadow-v1', self.source_instance_id, *trade_identity(trade)])
                self._insert(conn, 'trade_event', event_key, event_body, revision=True)
        return snapshot_id

    def append_observation(self, observation) -> str:
        if observation.get('source_instance_id') != self.source_instance_id:
            raise ValueError('Observation source does not match archive')
        with self._connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            return str(self._insert(conn, 'observation', observation_identity(observation), observation, revision=True))

    def append_preparation(self, payload):
        with self._connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            return self._insert(conn, 'preparation', [self.source_instance_id, payload['as_of']], payload, revision=True)

    @staticmethod
    def _decode(row):
        return dict(row) | dict(payload=json.loads(row['payload']))

    def canonical_observation(self, observation):
        with self._connect() as conn:
            row = conn.execute('SELECT * FROM records WHERE kind=? AND identity=? ORDER BY id LIMIT 1',
                               ('observation', canonical(observation_identity(observation)))).fetchone()
        return self._decode(row) if row else None

    def read_records(self, kind: str, *, after_id: int = 0, limit: int = 1000) -> list[dict]:
        if kind not in KINDS or limit <= 0:
            raise ValueError('Invalid record kind or page limit')
        with self._connect() as conn:
            rows = conn.execute('SELECT * FROM records WHERE kind=? AND id>? ORDER BY id LIMIT ?',
                                (kind, after_id, limit)).fetchall()
        return [self._decode(r) for r in rows]

    def iter_records(self, kind):
        after = 0
        while rows := self.read_records(kind, after_id=after):
            yield from rows
            after = rows[-1]['id']

    def read_snapshot(self, snapshot_id: str, connection=None) -> dict:
        if connection is None:
            with self._connect() as conn:
                row = conn.execute('SELECT payload FROM snapshots WHERE hash=?', (snapshot_id,)).fetchone()
        else:
            row = connection.execute('SELECT payload FROM snapshots WHERE hash=?', (snapshot_id,)).fetchone()
        if row is None:
            raise KeyError(snapshot_id)
        payload = json.loads(zlib.decompress(row['payload']))
        if digest(payload) != snapshot_id:
            raise ValueError('Snapshot hash mismatch')
        return payload

    def coverage(self) -> dict:
        with self._connect() as conn:
            counts = dict(conn.execute('SELECT kind,COUNT(*) FROM records GROUP BY kind').fetchall())
            snapshots = conn.execute('SELECT COUNT(*) FROM snapshots').fetchone()[0]
        paths = (self.path, Path(str(self.path) + '-wal'))
        return dict(records={k: counts.get(k, 0) for k in KINDS}, snapshots=snapshots,
                    bytes=sum(p.stat().st_size for p in paths if p.exists()))
