"""SQLite (WAL) operational store.

Replaces the O(n) read-modify-write JSON files for high-frequency data
(snapshots, historical trades, zones, alerts, command audit). Small
configuration files stay in JSON.

Design rules:

* WAL journal + busy timeout so the worker (writer), the alert worker
  (writer of zones/alerts) and the API (reader) can share the file.
* Every row keeps its full JSON payload in ``payload`` so schema growth never
  loses information; indexed columns exist only for filtering.
* ``schema_migrations`` records applied versions; migrations are idempotent.
"""
from __future__ import annotations

import json
import hashlib
import logging
import math
import os
import re
import shutil
import sqlite3
from contextlib import closing
import threading
import time
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable, Optional

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 18

_MIGRATIONS: dict[int, str] = {
    1: """
    CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS snapshots (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        timestamp TEXT NOT NULL,
        account_key TEXT,
        profit REAL, equity REAL, balance REAL,
        symbols TEXT,
        payload TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_snapshots_ts ON snapshots(timestamp);
    CREATE TABLE IF NOT EXISTS trades (
        trade_id TEXT PRIMARY KEY,
        account_key TEXT, broker TEXT,
        canonical_symbol TEXT, broker_symbol TEXT, direction TEXT,
        entry_time TEXT, exit_time TEXT,
        net_profit REAL, outcome TEXT,
        source TEXT,
        updated_at TEXT NOT NULL,
        payload TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_trades_exit ON trades(exit_time);
    CREATE INDEX IF NOT EXISTS idx_trades_account ON trades(account_key);
    CREATE INDEX IF NOT EXISTS idx_trades_symbol ON trades(canonical_symbol);
    CREATE TABLE IF NOT EXISTS zones (
        zone_id TEXT PRIMARY KEY,
        symbol TEXT NOT NULL, canonical_symbol TEXT, timeframe TEXT NOT NULL,
        kind TEXT, bias TEXT, top REAL, bottom REAL, ce REAL,
        status TEXT, score INTEGER, created_bar_time TEXT,
        first_seen_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        payload TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_zones_symbol ON zones(symbol, timeframe, status);
    CREATE TABLE IF NOT EXISTS ict_bars (
        symbol TEXT NOT NULL, timeframe TEXT NOT NULL, timestamp TEXT NOT NULL,
        payload TEXT NOT NULL, updated_at TEXT NOT NULL,
        PRIMARY KEY(symbol, timeframe, timestamp)
    );
    CREATE INDEX IF NOT EXISTS idx_ict_bars_window ON ict_bars(symbol, timeframe, timestamp);
    CREATE INDEX IF NOT EXISTS idx_ict_bars_symbol_upper ON ict_bars(UPPER(symbol), timeframe);
    CREATE TABLE IF NOT EXISTS setups (
        setup_id TEXT PRIMARY KEY,
        symbol TEXT NOT NULL, canonical_symbol TEXT, timeframe TEXT NOT NULL,
        direction TEXT, score INTEGER, status TEXT, zone_id TEXT,
        created_bar_time TEXT, first_seen_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        payload TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_setups_score ON setups(status, score);
    CREATE TABLE IF NOT EXISTS alerts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        alert_key TEXT NOT NULL,
        type TEXT NOT NULL, severity TEXT,
        symbol TEXT, canonical_symbol TEXT, timeframe TEXT, zone_id TEXT,
        score INTEGER, created_at TEXT NOT NULL,
        payload TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_alerts_key ON alerts(alert_key, created_at);
    CREATE INDEX IF NOT EXISTS idx_alerts_created ON alerts(created_at);
    CREATE TABLE IF NOT EXISTS commands_audit (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        command_id TEXT, action TEXT, success INTEGER, error TEXT,
        created_at TEXT NOT NULL, payload TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS ict_health (
        symbol TEXT PRIMARY KEY,
        canonical_symbol TEXT, status TEXT, updated_at TEXT NOT NULL, payload TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL);
    """,
    2: """
    CREATE TABLE IF NOT EXISTS ict_bars (
        symbol TEXT NOT NULL, timeframe TEXT NOT NULL, timestamp TEXT NOT NULL,
        payload TEXT NOT NULL, updated_at TEXT NOT NULL,
        PRIMARY KEY(symbol, timeframe, timestamp)
    );
    CREATE INDEX IF NOT EXISTS idx_ict_bars_window ON ict_bars(symbol, timeframe, timestamp);
    """,
    3: """
    CREATE TABLE IF NOT EXISTS ict_ideas (
        idea_id TEXT PRIMARY KEY,
        source TEXT NOT NULL,
        symbol TEXT NOT NULL, canonical_symbol TEXT, timeframe TEXT NOT NULL, direction TEXT,
        state TEXT NOT NULL, tracking INTEGER NOT NULL DEFAULT 1,
        score INTEGER, tier TEXT, probability REAL,
        detected_at TEXT, resolved_at TEXT,
        outcome TEXT, result_r REAL, limit_outcome TEXT, limit_r REAL,
        engine_version TEXT,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        payload TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_ict_ideas_tracking ON ict_ideas(source, tracking, canonical_symbol);
    CREATE INDEX IF NOT EXISTS idx_ict_ideas_detected ON ict_ideas(source, detected_at);
    CREATE INDEX IF NOT EXISTS idx_ict_ideas_state ON ict_ideas(source, state);
    """,
    4: """
    CREATE TABLE IF NOT EXISTS ict_ai_reviews (
        review_id TEXT PRIMARY KEY,
        idea_id TEXT NOT NULL,
        prompt_version TEXT NOT NULL,
        model TEXT NOT NULL,
        input_hash TEXT NOT NULL,
        verdict TEXT, conviction TEXT,
        reasons TEXT, risks TEXT, wait_for TEXT, invalidation TEXT, target TEXT, missing TEXT,
        summary TEXT,
        status TEXT NOT NULL,
        error TEXT,
        source TEXT NOT NULL DEFAULT 'worker',
        tokens INTEGER, latency_ms INTEGER,
        created_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_ict_ai_reviews_idea ON ict_ai_reviews(idea_id, created_at);
    CREATE INDEX IF NOT EXISTS idx_ict_ai_reviews_hash ON ict_ai_reviews(input_hash);
    CREATE INDEX IF NOT EXISTS idx_ict_ai_reviews_day ON ict_ai_reviews(created_at);
    """,
    # P8: per-arm observability — whether the NVIDIA fallback served the review.
    5: """
    ALTER TABLE ict_ai_reviews ADD COLUMN via_fallback INTEGER NOT NULL DEFAULT 0;
    """,
    # Drex System One D1: decision triples (state, questions, answers) for
    # every Drex call — the calibration data the policy layer feeds on.
    6: """
    CREATE TABLE IF NOT EXISTS drex_decisions (
        id TEXT PRIMARY KEY,
        idea_id TEXT,
        symbol TEXT,
        timeframe TEXT,
        call_kind TEXT,
        state TEXT NOT NULL,
        questions TEXT NOT NULL,
        answers TEXT,
        probabilities TEXT,
        error TEXT,
        latency_ms INTEGER,
        request_id TEXT,
        as_of TEXT NOT NULL,
        state_schema_version INTEGER NOT NULL DEFAULT 1,
        model TEXT,
        verdict TEXT,
        conviction TEXT,
        created_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_drex_decisions_symbol ON drex_decisions(symbol, created_at);
    CREATE INDEX IF NOT EXISTS idx_drex_decisions_kind ON drex_decisions(call_kind, created_at);
    """,
    7: """
    CREATE TABLE IF NOT EXISTS dst_trades (
        event_id INTEGER PRIMARY KEY AUTOINCREMENT,
        trade_id TEXT NOT NULL,
        fingerprint TEXT NOT NULL,
        symbol TEXT, timeframe TEXT, direction TEXT,
        entry_time TEXT, exit_time TEXT,
        payload TEXT NOT NULL,
        recorded_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_dst_trade_events ON dst_trades(trade_id, event_id);
    """,
    8: """
    CREATE TABLE IF NOT EXISTS ict_watermarks (
        symbol TEXT NOT NULL,
        timeframe TEXT NOT NULL,
        last_attempt TEXT,
        last_success TEXT,
        last_closed_bar TEXT,
        ok INTEGER NOT NULL DEFAULT 0,
        error TEXT,
        updated_at TEXT NOT NULL,
        payload TEXT NOT NULL,
        PRIMARY KEY(symbol, timeframe)
    );
    CREATE INDEX IF NOT EXISTS idx_ict_watermarks_success ON ict_watermarks(last_success);
    """,
    9: """
    CREATE TABLE IF NOT EXISTS ict_outbox (
        id TEXT PRIMARY KEY,
        idea_id TEXT NOT NULL,
        transition_key TEXT NOT NULL,
        state TEXT NOT NULL,
        mode TEXT NOT NULL DEFAULT 'live',
        status TEXT NOT NULL DEFAULT 'pending',
        pushed INTEGER,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        payload TEXT NOT NULL,
        UNIQUE(idea_id, transition_key)
    );
    CREATE INDEX IF NOT EXISTS idx_ict_outbox_idea ON ict_outbox(idea_id, created_at);
    CREATE INDEX IF NOT EXISTS idx_ict_outbox_status ON ict_outbox(status, created_at);
    """,
    10: """
    -- Upgrade existing installations too; never rewrite an applied migration.
    -- Structural/price alerts can recur after cooldown. Only idea transitions
    -- have a permanently unique event key.
    DROP INDEX IF EXISTS idx_alerts_key_unique;
    DELETE FROM alerts WHERE type GLOB 'IDEA_*' AND id NOT IN
        (SELECT MIN(id) FROM alerts WHERE type GLOB 'IDEA_*' GROUP BY alert_key);
    CREATE UNIQUE INDEX IF NOT EXISTS idx_alerts_key_unique ON alerts(alert_key)
        WHERE type GLOB 'IDEA_*';
    """,
    11: """
    -- Count/filter on narrow covering indexes rather than the payload table.
    CREATE INDEX IF NOT EXISTS idx_alerts_feed_ideas ON alerts(id) WHERE type GLOB 'IDEA_*';
    CREATE INDEX IF NOT EXISTS idx_alerts_feed_structure ON alerts(id)
        WHERE type NOT GLOB 'IDEA_*';
    CREATE INDEX IF NOT EXISTS idx_alerts_feed_type ON alerts(type, id);
    CREATE INDEX IF NOT EXISTS idx_alerts_feed_symbol ON alerts(symbol, id);
    CREATE INDEX IF NOT EXISTS idx_alerts_feed_canonical ON alerts(canonical_symbol, id);
    """,
    12: """
    CREATE TABLE IF NOT EXISTS ict_ai_model_tombstones (
        model TEXT PRIMARY KEY COLLATE NOCASE,
        removed_at TEXT NOT NULL
    );
    CREATE TRIGGER IF NOT EXISTS ict_ai_reviews_removed_insert
    BEFORE INSERT ON ict_ai_reviews
    WHEN EXISTS (SELECT 1 FROM ict_ai_model_tombstones WHERE model = trim(NEW.model) COLLATE NOCASE)
    BEGIN SELECT RAISE(ABORT, 'removed model'); END;
    CREATE TRIGGER IF NOT EXISTS ict_ai_reviews_removed_update
    BEFORE UPDATE OF model ON ict_ai_reviews
    WHEN EXISTS (SELECT 1 FROM ict_ai_model_tombstones WHERE model = trim(NEW.model) COLLATE NOCASE)
    BEGIN SELECT RAISE(ABORT, 'removed model'); END;
    """,
    13: """
    CREATE TABLE ai_call_attempts (
        attempt_id TEXT PRIMARY KEY,
        arm TEXT NOT NULL, model TEXT NOT NULL, base_url TEXT NOT NULL,
        source TEXT NOT NULL, started_at_epoch REAL NOT NULL,
        status TEXT NOT NULL DEFAULT 'started', finished_at_epoch REAL,
        tokens INTEGER NOT NULL DEFAULT 0, latency_ms INTEGER
    );
    CREATE INDEX idx_ai_attempts_time ON ai_call_attempts(started_at_epoch);
    CREATE INDEX idx_ai_attempts_arm ON ai_call_attempts(arm, started_at_epoch);
    CREATE TABLE ai_runtime_metadata (key TEXT PRIMARY KEY, value REAL NOT NULL);
    INSERT INTO ai_runtime_metadata VALUES ('coverage_started_at', CAST(strftime('%s','now') AS REAL));
    CREATE TABLE ai_circuits (
        base_url TEXT NOT NULL, model TEXT NOT NULL,
        failures INTEGER NOT NULL DEFAULT 0, open_until REAL,
        probe_until REAL, PRIMARY KEY(base_url, model)
    );
    """,
    14: """
    ALTER TABLE ict_ai_reviews ADD COLUMN cohort_id TEXT NOT NULL DEFAULT 'legacy';
    ALTER TABLE ict_ai_reviews ADD COLUMN review_stage TEXT NOT NULL DEFAULT 'legacy';
    ALTER TABLE ict_ai_reviews ADD COLUMN comparison_id TEXT;
    ALTER TABLE ict_ai_reviews ADD COLUMN created_at_epoch REAL;
    ALTER TABLE ict_ai_reviews ADD COLUMN snapshot_hash TEXT;
    ALTER TABLE ict_ai_reviews ADD COLUMN comparison_eligible INTEGER NOT NULL DEFAULT 0;
    CREATE INDEX idx_ai_reviews_cohort ON ict_ai_reviews(cohort_id, model, created_at_epoch);
    CREATE INDEX idx_ai_reviews_epoch ON ict_ai_reviews(created_at_epoch);
    """,
    15: """
    ALTER TABLE ict_ai_reviews ADD COLUMN dispatch_started_at_epoch REAL;
    ALTER TABLE ict_ai_reviews ADD COLUMN prospective_eligible INTEGER NOT NULL DEFAULT 0;
    """,
    16: """
    CREATE TABLE IF NOT EXISTS ict_vp_runs (
        run_id TEXT PRIMARY KEY,
        status TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        payload TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_ict_vp_runs_status ON ict_vp_runs(status, created_at);
    CREATE UNIQUE INDEX IF NOT EXISTS idx_ict_vp_runs_one_active ON ict_vp_runs((1))
        WHERE status IN ('queued', 'running');
    CREATE TABLE IF NOT EXISTS ict_vp_profiles (
        profile_id TEXT PRIMARY KEY,
        created_at TEXT NOT NULL,
        payload TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS ict_vp_observations (
        run_id TEXT NOT NULL,
        idea_id TEXT NOT NULL,
        status TEXT NOT NULL,
        group_key TEXT,
        profile_id TEXT,
        detected_at TEXT,
        payload TEXT NOT NULL,
        PRIMARY KEY(run_id, idea_id)
    );
    CREATE INDEX IF NOT EXISTS idx_ict_vp_observations_filter
        ON ict_vp_observations(run_id, status, group_key, detected_at);
    CREATE INDEX IF NOT EXISTS idx_ict_vp_observations_group
        ON ict_vp_observations(run_id, group_key, detected_at);
    CREATE INDEX IF NOT EXISTS idx_ict_vp_observations_idea
        ON ict_vp_observations(idea_id, run_id);
    """,
    17: """
    CREATE TABLE IF NOT EXISTS backtest_runs (
        run_id TEXT PRIMARY KEY,
        strategy TEXT NOT NULL,
        symbol TEXT NOT NULL,
        timeframe TEXT NOT NULL,
        status TEXT NOT NULL,
        unit TEXT NOT NULL,
        input_hash TEXT,
        created_at TEXT NOT NULL,
        closed_trades INTEGER,
        win_rate REAL,
        profit_factor REAL,
        total_r REAL,
        payload TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_backtest_runs_filter
        ON backtest_runs(strategy, symbol, timeframe, created_at);
    CREATE TABLE IF NOT EXISTS backtest_bars_snapshots (
        input_hash TEXT PRIMARY KEY,
        created_at TEXT NOT NULL,
        bars TEXT NOT NULL
    );
    """,
    18: """
    -- Convergence migration (2026-12-12): integration/consolidate-features
    -- already shipped these same DDLs as its migration 17 (backtest_*),
    -- while this branch first shipped alert_keys_seen as 17. Re-executing
    -- both idempotent DDL sets at 18 makes every database converge
    -- regardless of which 17 it applied; the backfill stays INSERT OR IGNORE.
    CREATE TABLE IF NOT EXISTS backtest_runs (
        run_id TEXT PRIMARY KEY,
        strategy TEXT NOT NULL,
        symbol TEXT NOT NULL,
        timeframe TEXT NOT NULL,
        status TEXT NOT NULL,
        unit TEXT NOT NULL,
        input_hash TEXT,
        created_at TEXT NOT NULL,
        closed_trades INTEGER,
        win_rate REAL,
        profit_factor REAL,
        total_r REAL,
        payload TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_backtest_runs_filter
        ON backtest_runs(strategy, symbol, timeframe, created_at);
    CREATE TABLE IF NOT EXISTS backtest_bars_snapshots (
        input_hash TEXT PRIMARY KEY,
        created_at TEXT NOT NULL,
        bars TEXT NOT NULL
    );
    -- Permanent IDEA_* dedupe keys, independent of the alerts retention
    -- prune: a pruned IDEA_* row must never re-notify when its transition is
    -- re-emitted. Backfilled from live IDEA_* rows; never pruned.
    CREATE TABLE IF NOT EXISTS alert_keys_seen (
        alert_key TEXT PRIMARY KEY,
        first_seen TEXT NOT NULL
    );
    INSERT OR IGNORE INTO alert_keys_seen(alert_key, first_seen)
        SELECT alert_key, MIN(created_at) FROM alerts
        WHERE type GLOB 'IDEA_*' GROUP BY alert_key;
    """,
}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _json_clean(value: Any) -> Any:
    """Recursively make a value strictly JSON-encodable.

    Non-finite floats become None (never a bare NaN/Infinity token), numpy-
    style scalars unwrap via ``item()``, dates use isoformat. Anything else
    falls through to ``default=str`` in _dumps (with a warning there).
    """
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {k: _json_clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_clean(v) for v in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    item = getattr(value, "item", None)
    if callable(item) and not isinstance(value, (str, bytes)):
        try:
            return _json_clean(item())
        except (TypeError, ValueError):
            pass
    return value


def _dumps_default(obj: Any) -> str:
    logger.warning("JSON payload: converting %s to str (unsupported type)", type(obj).__name__)
    return str(obj)


def _dumps(value: Any) -> str:
    return json.dumps(_json_clean(value), ensure_ascii=False, allow_nan=False, default=_dumps_default)


def _loads(value: Any, row_id: Any = None) -> Any:
    if value is None:
        return None  # NULL column, not corruption: no error spam
    try:
        return json.loads(value)
    except (TypeError, ValueError) as exc:
        logger.error("Corrupt JSON payload (row id=%s): %s", row_id, exc)
        return None


class SQLiteStore:
    """Thread-safe, multi-process-tolerant operational store."""

    def __init__(self, path: Optional[Path | str] = None):
        if path is None:
            env = os.getenv("OPS_SQLITE_PATH")
            if env:
                path = Path(env)
            else:
                from config import DATA_DIR
                path = Path(DATA_DIR) / "ops.sqlite"
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._migrate()

    # ----------------------------------------------------------- connection
    def _connect(self, write: bool = False) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=10.0, check_same_thread=False, isolation_level=None)
        conn.row_factory = sqlite3.Row
        # Writes are FULL (zero-loss on power loss); reads stay NORMAL.
        conn.execute("PRAGMA synchronous=FULL" if write else "PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=10000")
        # journal_mode=WAL needs a brief exclusive lock; only set it when not
        # already WAL, otherwise a concurrent writer makes the pragma itself
        # fail with "database is locked" (seen live in the alert worker).
        try:
            mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
            if str(mode).lower() != "wal":
                for attempt in range(5):
                    try:
                        conn.execute("PRAGMA journal_mode=WAL")
                        break
                    except sqlite3.OperationalError as exc:
                        if "locked" in str(exc).lower() and attempt < 4:
                            time.sleep(0.2 * (attempt + 1))
                            continue
                        raise
        except sqlite3.OperationalError:
            pass  # a read-only failure here must not kill the caller
        return conn

    def _migrate(self) -> None:
        with self._lock, closing(self._connect()) as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
            applied = {row["version"] for row in conn.execute("SELECT version FROM schema_migrations")}
            for version in sorted(_MIGRATIONS):
                if version in applied:
                    continue
                if version == 13:
                    # Older runners committed individual DDL statements before
                    # the marker. Recover their prefixes without replacing any
                    # attempts, circuits or the original coverage timestamp.
                    conn.execute("BEGIN IMMEDIATE")
                    try:
                        if not conn.execute("SELECT 1 FROM schema_migrations WHERE version=13").fetchone():
                            for statement in _MIGRATIONS[13].split(";"):
                                if not statement.strip():
                                    continue
                                statement = statement.replace("CREATE TABLE ", "CREATE TABLE IF NOT EXISTS ", 1)
                                statement = statement.replace("CREATE INDEX ", "CREATE INDEX IF NOT EXISTS ", 1)
                                statement = statement.replace("INSERT INTO ai_runtime_metadata ", "INSERT OR IGNORE INTO ai_runtime_metadata ", 1)
                                conn.execute(statement)
                            conn.execute("INSERT INTO schema_migrations VALUES (13,?)", (_now(),))
                        conn.execute("COMMIT")
                    except Exception:
                        conn.execute("ROLLBACK")
                        raise
                    continue
                if version in (14, 15):
                    # The review producer used _now(): local naive wall time,
                    # never the MT5/server-clock timestamps in idea payloads.
                    # Python's local timestamp conversion honors local DST.
                    conn.execute("BEGIN IMMEDIATE")
                    try:
                        if not conn.execute("SELECT 1 FROM schema_migrations WHERE version=?", (version,)).fetchone():
                            existing_columns = {row["name"] for row in conn.execute("PRAGMA table_info(ict_ai_reviews)")}
                            for statement in _MIGRATIONS[version].split(";"):
                                if not statement.strip():
                                    continue
                                alter = re.match(r"ALTER TABLE ict_ai_reviews ADD COLUMN (\w+)", statement.strip())
                                if alter and alter.group(1) in existing_columns:
                                    continue
                                statement = statement.replace("CREATE INDEX ", "CREATE INDEX IF NOT EXISTS ", 1)
                                conn.execute(statement)
                                if alter:
                                    existing_columns.add(alter.group(1))
                            if version == 14:
                                for row in conn.execute("SELECT review_id,created_at FROM ict_ai_reviews").fetchall():
                                    epoch = self._review_epoch(row["created_at"])
                                    conn.execute("UPDATE ict_ai_reviews SET created_at_epoch=? WHERE review_id=?",
                                                 (epoch, row["review_id"]))
                            conn.execute("INSERT INTO schema_migrations VALUES (?,?)", (version, _now()))
                        conn.execute("COMMIT")
                    except Exception:
                        conn.execute("ROLLBACK")
                        raise
                    continue
                # Preserve the legacy migration path; runtime/cohort migrations
                # above explicitly encompass both DDL and marker in one lock.
                conn.executescript(_MIGRATIONS[version])
                conn.execute("INSERT OR REPLACE INTO schema_migrations(version, applied_at) VALUES (?, ?)", (version, _now()))
                logger.info("SQLite migration %s applied (%s)", version, self.path)
            conn.execute("BEGIN IMMEDIATE")
            try:
                self._migrate_legacy_dst_blob(conn)
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def _migrate_legacy_dst_blob(self, conn: sqlite3.Connection) -> None:
        """Move the pre-v7 DST snapshot into the append-only archive once.

        The operational cursor remains in ``kv`` while completed and open trade
        payloads are archived in ``dst_trades``.  A marker makes reopening the
        store idempotent and keeps the migration safe when the worker restarts.
        """
        state_row = conn.execute("SELECT value FROM kv WHERE key=?", ("dst_trades_state",)).fetchone()
        if state_row is None:
            return
        state = _loads(state_row["value"])
        if not isinstance(state, dict) or state.get("ledger_schema_version") == 2:
            return
        candidates = [*(state.get("trades") or []), *(state.get("open") or {}).values()]
        trades = {str(item["id"]): item for item in candidates if isinstance(item, dict) and item.get("id")}
        now = _now()
        for trade in trades.values():
            payload = _dumps(trade)
            fingerprint = hashlib.sha256(json.dumps(trade, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()
            previous = conn.execute(
                "SELECT 1 FROM dst_trades WHERE trade_id=? LIMIT 1", (str(trade["id"]),)
            ).fetchone()
            if previous is None:
                conn.execute(
                    "INSERT INTO dst_trades(trade_id,fingerprint,symbol,timeframe,direction,entry_time,exit_time,payload,recorded_at) VALUES (?,?,?,?,?,?,?,?,?)",
                    (str(trade["id"]), fingerprint, trade.get("symbol"), trade.get("timeframe"), trade.get("direction"),
                     trade.get("entry_time"), trade.get("exit_time"), payload, now),
                )
        migrated = dict(state)
        migrated.pop("trades", None)
        migrated["ledger_schema_version"] = 2
        conn.execute("UPDATE kv SET value=?, updated_at=? WHERE key=?", (_dumps(migrated), now, "dst_trades_state"))

    def _write(self, sql: str, params: Iterable[Any] = ()) -> int:
        for attempt in range(5):
            try:
                with self._lock, closing(self._connect(write=True)) as conn:
                    affected = conn.execute(sql, tuple(params)).rowcount
                return affected
            except sqlite3.OperationalError as exc:
                if "locked" in str(exc).lower() and attempt < 4:
                    time.sleep(0.1 * (attempt + 1))
                    continue
                raise

    def _write_many(self, sql: str, rows: list[tuple[Any, ...]]) -> None:
        if not rows:
            return
        for attempt in range(5):
            try:
                with self._lock, closing(self._connect(write=True)) as conn:
                    conn.execute("BEGIN")
                    try:
                        conn.executemany(sql, rows)
                        conn.execute("COMMIT")
                    except sqlite3.Error:
                        conn.execute("ROLLBACK")
                        raise
                return
            except sqlite3.OperationalError as exc:
                if "locked" in str(exc).lower() and attempt < 4:
                    time.sleep(0.1 * (attempt + 1))
                    continue
                raise

    def _rows(self, sql: str, params: Iterable[Any] = ()) -> list[sqlite3.Row]:
        # Reads retry too: _connect's pragmas and the read itself can hit a
        # "database is locked" while a sibling process writes (retention prune,
        # bulk inserts). Same backoff contract as _write.
        last_exc: Optional[sqlite3.OperationalError] = None
        for attempt in range(5):
            try:
                with closing(self._connect()) as conn:
                    return list(conn.execute(sql, tuple(params)))
            except sqlite3.OperationalError as exc:
                if "locked" in str(exc).lower() and attempt < 4:
                    last_exc = exc
                    time.sleep(0.1 * (attempt + 1))
                    continue
                raise
        raise last_exc  # pragma: no cover - loop always returns or raises

    def health(self) -> dict[str, Any]:
        counts = {}
        for table in ("snapshots", "trades", "zones", "ict_bars", "setups", "alerts", "commands_audit", "ict_ideas", "ict_ai_reviews", "dst_trades", "alert_keys_seen"):
            counts[table] = self._rows(f"SELECT COUNT(*) AS n FROM {table}")[0]["n"]
        live = counts.get("snapshots", 0)
        earliest = None
        if live:
            row = self._rows("SELECT MIN(timestamp) AS ts FROM snapshots")[0]
            earliest = row["ts"] if row else None
        try:
            disk_free = shutil.disk_usage(self.path.parent).free
        except OSError:
            disk_free = None
        # Backup invariant (T3.8): reference total from the backup CSV next
        # to the DB (data/integrity/snapshots_total.csv in production).
        # ACK rows (acknowledged loss) reset the baseline: reference is the
        # max of the last ACK baseline and totals recorded after it.
        backup_max = None
        backup_last_ts = None
        totals_csv = self.path.parent / "integrity" / "snapshots_total.csv"
        if totals_csv.exists():
            import csv as _csv

            baseline = 0
            after_ack: list[int] = []
            seen_any = False
            for row in _csv.reader(totals_csv.read_text(encoding="utf-8", errors="ignore").splitlines()):
                if not row:
                    continue
                backup_last_ts = row[0]
                if len(row) >= 3 and row[1] == "ACK":
                    try:
                        baseline = int(row[2])
                    except ValueError:
                        continue
                    after_ack = []
                    seen_any = True
                    continue
                try:
                    after_ack.append(int(row[-1]))
                    seen_any = True
                except (ValueError, IndexError):
                    continue
            if seen_any:
                backup_max = max([baseline, *after_ack])
        backup_age_hours = None
        if backup_last_ts:
            try:
                backup_age_hours = (datetime.now() - datetime.fromisoformat(backup_last_ts)).total_seconds() / 3600.0
            except ValueError:
                backup_age_hours = None
        spool_dir = self.path.parent / "spool"
        spool_pending = 0
        spool_corrupt = 0
        if spool_dir.exists():
            for spool_file in spool_dir.glob("snapshots-*.jsonl"):
                try:
                    spool_pending += sum(
                        1 for line in spool_file.read_text(encoding="utf-8", errors="ignore").splitlines()
                        if line.strip()
                    )
                except OSError:
                    pass
            corrupt_dir = spool_dir / "corrupt"
            if corrupt_dir.exists():
                for bad_file in corrupt_dir.glob("*.bad"):
                    try:
                        spool_corrupt += sum(
                            1 for line in bad_file.read_text(encoding="utf-8", errors="ignore").splitlines()
                            if line.strip()
                        )
                    except OSError:
                        pass
        return {"path": str(self.path), "schema_version": SCHEMA_VERSION, "journal_mode": "wal", "counts": counts,
                "snapshots_live": live, "snapshots_archived": 0, "snapshots_total": live,
                "earliest_live_ts": earliest, "disk_free_bytes": disk_free,
                "disk_alert": disk_free is not None and disk_free < 1_000_000_000,
                "spool_pending_lines": spool_pending, "spool_corrupt_lines": spool_corrupt,
                "backup_total_max": backup_max,
                "backup_total_alert": backup_max is not None and live < backup_max,
                "backup_last_ts": backup_last_ts,
                "backup_age_hours": backup_age_hours,
                "backup_stale_alert": backup_age_hours is not None and backup_age_hours > 24,
                "size_bytes": self.path.stat().st_size if self.path.exists() else 0, "outbox": self.outbox_summary()}

    # ------------------------------------------------------------- snapshots
    def append_snapshot(self, snapshot: dict[str, Any], keep: int = 0) -> None:
        # keep=0 (default): never trim. Account history is zero-loss (R1);
        # retention/archival, when ever enabled, moves rows to verified
        # monthly files first (see consolidated plan Phase 3).
        account = snapshot.get("account") or {}
        symbols = ",".join(sorted({str(p.get("symbol")) for p in snapshot.get("positions", []) if p.get("symbol")}))
        self._write(
            "INSERT INTO snapshots(timestamp, account_key, profit, equity, balance, symbols, payload) VALUES (?,?,?,?,?,?,?)",
            (snapshot.get("timestamp"), account.get("account_key"), snapshot.get("profit"), snapshot.get("equity"), snapshot.get("balance"), symbols, _dumps(snapshot)),
        )
        # Trim every 500 inserts: keeps the table bounded without rewriting a file.
        self._snapshot_inserts = getattr(self, "_snapshot_inserts", 0) + 1
        if keep and self._snapshot_inserts % 500 == 0:
            self.trim_snapshots(keep)

    def trim_snapshots(self, keep: int) -> None:
        self._write("DELETE FROM snapshots WHERE id NOT IN (SELECT id FROM snapshots ORDER BY id DESC LIMIT ?)", (int(keep),))

    def clear_snapshots(self, allow_destructive: bool = False) -> None:
        """Remove all persisted snapshots so a new operation cycle starts with
        a clean curve. Callers should immediately append a baseline snapshot.

        Destructive by design: requires allow_destructive=True explicitly
        (zero-loss history is the default; see Phase 0/3 of the consolidated
        plan). The explicit call is logged at WARNING with the caller.
        """
        if not allow_destructive:
            raise RuntimeError(
                "clear_snapshots is destructive; pass allow_destructive=True to confirm"
            )
        logger.warning("clear_snapshots: DELETE FROM snapshots (allow_destructive=True)")
        self._write("DELETE FROM snapshots", ())

    def list_snapshots(self, limit: int = 1000, start: Optional[str] = None, end: Optional[str] = None, symbol: Optional[str] = None) -> list[dict[str, Any]]:
        clauses, params = [], []
        if start:
            clauses.append("timestamp >= ?"); params.append(start)
        if end:
            clauses.append("timestamp <= ?"); params.append(end)
        if symbol:
            clauses.append("(',' || symbols || ',') LIKE ?"); params.append(f"%,{symbol},%")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        # Chronological by timestamp (id only as tiebreak): spool-replayed
        # and imported rows carry old timestamps with newer ids.
        rows = self._rows(f"SELECT id, payload FROM snapshots {where} ORDER BY timestamp DESC, id DESC LIMIT ?", (*params, int(limit)))
        return [_loads(r["payload"], row_id=r["id"]) for r in rows]

    def list_curve(self, limit: int = 1000, start: Optional[str] = None, end: Optional[str] = None) -> list[dict[str, Any]]:
        """Curve rows from indexed columns only — never reads payload blobs.

        Same ordering/filter semantics as list_snapshots (newest first,
        timestamp string bounds). Non-finite numbers (SQLite stores NaN as
        NULL; Infinity can survive in a REAL column) become None.
        """
        clauses, params = [], []
        if start:
            clauses.append("timestamp >= ?"); params.append(start)
        if end:
            clauses.append("timestamp <= ?"); params.append(end)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._rows(
            f"SELECT timestamp, account_key, profit, equity, balance FROM snapshots {where} ORDER BY timestamp DESC, id DESC LIMIT ?",
            (*params, int(limit)),
        )
        out = []
        for r in rows:
            row = {}
            for key in ("timestamp", "account_key", "profit", "equity", "balance"):
                value = r[key]
                if isinstance(value, float) and not math.isfinite(value):
                    value = None
                row[key] = value
            out.append(row)
        return out

    # ---------------------------------------------------------------- trades
    def upsert_trades(self, trades: list[dict[str, Any]]) -> int:
        rows = []
        for item in trades:
            trade_id = str(item.get("trade_id") or "")
            if not trade_id:
                continue
            account = item.get("account") or {}
            rows.append((trade_id, account.get("account_key"), account.get("broker"), item.get("canonical_symbol"), item.get("broker_symbol") or item.get("symbol"),
                         item.get("direction"), item.get("entry_time"), item.get("exit_time"), item.get("net_profit"), item.get("outcome"),
                          (item.get("source") or {}).get("origin") if isinstance(item.get("source"), dict) else item.get("source"), _now(), _dumps(item)))
        self._write_many(
            "INSERT INTO trades(trade_id, account_key, broker, canonical_symbol, broker_symbol, direction, entry_time, exit_time, net_profit, outcome, source, updated_at, payload) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(trade_id) DO UPDATE SET account_key=excluded.account_key, broker=excluded.broker, "
            "canonical_symbol=excluded.canonical_symbol, broker_symbol=excluded.broker_symbol, direction=excluded.direction, entry_time=excluded.entry_time, "
            "exit_time=excluded.exit_time, net_profit=excluded.net_profit, outcome=excluded.outcome, source=excluded.source, updated_at=excluded.updated_at, payload=excluded.payload",
            rows,
        )
        return len(rows)

    def list_trades(self, limit: int = 50000, account_key: Optional[str] = None, canonical_symbol: Optional[str] = None) -> list[dict[str, Any]]:
        clauses, params = [], []
        if account_key:
            clauses.append("account_key = ?"); params.append(account_key)
        if canonical_symbol:
            clauses.append("canonical_symbol = ?"); params.append(canonical_symbol.upper())
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._rows(f"SELECT payload FROM trades {where} ORDER BY COALESCE(exit_time, entry_time) ASC LIMIT ?", (*params, int(limit)))
        return [_loads(r["payload"]) for r in rows]

    def count_trades(self) -> int:
        return int(self._rows("SELECT COUNT(*) AS n FROM trades")[0]["n"])

    # ----------------------------------------------------------------- zones
    def upsert_zones(self, zones: list[dict[str, Any]]) -> int:
        now = _now()
        rows = [(z["zone_id"], z.get("symbol"), z.get("canonical_symbol"), z.get("timeframe"), z.get("kind"), z.get("bias"), z.get("top"), z.get("bottom"), z.get("ce"),
                 z.get("status"), int(z.get("score") or 0), z.get("time"), now, now, _dumps(z)) for z in zones if z.get("zone_id")]
        self._write_many(
            "INSERT INTO zones(zone_id, symbol, canonical_symbol, timeframe, kind, bias, top, bottom, ce, status, score, created_bar_time, first_seen_at, updated_at, payload) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(zone_id) DO UPDATE SET status=excluded.status, score=excluded.score, updated_at=excluded.updated_at, "
            "payload=excluded.payload, canonical_symbol=excluded.canonical_symbol",
            rows,
        )
        return len(rows)

    def mark_zones_missing(self, symbol: str, timeframe: str, keep_ids: set[str], status: str = "expired") -> int:
        rows = self._rows("SELECT zone_id FROM zones WHERE symbol = ? AND timeframe = ? AND status IN ('active','mitigated','partial')", (symbol, timeframe))
        missing = [r["zone_id"] for r in rows if r["zone_id"] not in keep_ids]
        if missing:
            self._write_many("UPDATE zones SET status = ?, updated_at = ? WHERE zone_id = ?", [(status, _now(), zid) for zid in missing])
        return len(missing)

    def count_zones(self, status: Optional[str] = "active") -> int:
        # F7: total real de zonas abertas (o export declara truncamento contra este total).
        if status and status != "all":
            if status == "active":
                rows = self._rows("SELECT COUNT(*) AS n FROM zones WHERE status IN ('active','mitigated','partial')")
            else:
                rows = self._rows("SELECT COUNT(*) AS n FROM zones WHERE status = ?", (status,))
        else:
            rows = self._rows("SELECT COUNT(*) AS n FROM zones")
        return int(rows[0]["n"]) if rows else 0

    def prune_retention(self, days: int = 7) -> dict[str, int]:
        """F5: expurgo das tabelas de maior crescimento (alerts, commands_audit).

        Cutoff em ISO-8601 (comparacao lexicografica valida). Zonas/setups
        expiram por estado no worker, nao por idade — nao sao tocadas aqui.
        Snapshots (account history) are NEVER pruned here. No VACUUM: it
        rewrites the whole database under an exclusive lock on every daily
        run; reclaim space with a manual VACUUM in a maintenance window.
        """
        from datetime import timedelta
        cutoff = (datetime.now() - timedelta(days=int(days))).isoformat(timespec="seconds")
        out = {}
        with self._lock, closing(self._connect()) as conn:
            for table in ("alerts", "commands_audit"):
                try:
                    cur = conn.execute(f"DELETE FROM {table} WHERE created_at < ?", (cutoff,))
                    out[table] = cur.rowcount or 0
                except Exception:
                    out[table] = 0
        try:
            # F6/F8: JSONL diarios antigos + .tmp orfaos (restos de crash).
            from config import DATA_DIR
            import time as _time
            ict_dir = DATA_DIR / "ict"
            if ict_dir.exists():
                for path in ict_dir.glob("alerts-*.v1.jsonl"):
                    try:
                        if path.stat().st_mtime < _time.time() - int(days) * 86400:
                            path.unlink()
                            out["jsonl_files"] = out.get("jsonl_files", 0) + 1
                    except OSError:
                        pass
            # So o padrao da escrita atomica (<nome>.json.<uuid>.tmp), com teto
            # por rodada: nunca varre .tmp generico (blast radius).
            removed = 0
            for path in DATA_DIR.glob("*.json.*.tmp"):
                if removed >= 100:
                    break
                try:
                    if path.stat().st_mtime < _time.time() - 86400:
                        path.unlink()
                        removed += 1
                except OSError:
                    pass
            if removed:
                out["tmp_files"] = removed
        except Exception:
            pass
        logger.info("Retention prune (>%sd): %s", days, out)
        return out

    def list_zones(self, symbol: Optional[str] = None, timeframe: Optional[str] = None, status: Optional[str] = "active", limit: int = 500, min_score: int = 0) -> list[dict[str, Any]]:
        clauses, params = [], []
        if symbol:
            clauses.append("(symbol = ? OR canonical_symbol = ?)"); params.extend([symbol, symbol.upper()])
        if timeframe:
            clauses.append("timeframe = ?"); params.append(timeframe.upper())
        if status and status != "all":
            if status == "active":
                clauses.append("status IN ('active','mitigated','partial')")
            else:
                clauses.append("status = ?"); params.append(status)
        if min_score:
            clauses.append("score >= ?"); params.append(int(min_score))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._rows(f"SELECT payload, status, score, updated_at FROM zones {where} ORDER BY score DESC, updated_at DESC LIMIT ?", (*params, int(limit)))
        out = []
        for r in rows:
            payload = _loads(r["payload"]) or {}
            payload["status"] = r["status"]
            payload["score"] = r["score"]
            payload["updated_at"] = r["updated_at"]
            out.append(payload)
        return out

    # ---------------------------------------------------------------- setups
    def upsert_bars(self, symbol: str, timeframe: str, bars: list[dict[str, Any]], keep: int = 2000) -> int:
        """Persist a bounded closed-bar window for MT5-independent ICT charts."""
        rows = []
        for bar in bars:
            timestamp = str(bar.get("time") or "")
            if not timestamp:
                continue
            rows.append((symbol, timeframe.upper(), timestamp, _dumps(bar), _now()))
        self._write_many(
            "INSERT INTO ict_bars(symbol, timeframe, timestamp, payload, updated_at) VALUES (?,?,?,?,?) "
            "ON CONFLICT(symbol, timeframe, timestamp) DO UPDATE SET payload=excluded.payload, updated_at=excluded.updated_at",
            rows,
        )
        if keep > 0:
            self._write("DELETE FROM ict_bars WHERE symbol = ? AND timeframe = ? AND timestamp NOT IN "
                        "(SELECT timestamp FROM ict_bars WHERE symbol = ? AND timeframe = ? ORDER BY timestamp DESC LIMIT ?)",
                        (symbol, timeframe.upper(), symbol, timeframe.upper(), int(keep)))
        return len(rows)

    def list_bars(self, symbol: str, timeframe: str, limit: int = 2000) -> list[dict[str, Any]]:
        tf = timeframe.upper()
        rows = self._rows("SELECT payload FROM ict_bars WHERE symbol = ? AND timeframe = ? ORDER BY timestamp DESC LIMIT ?",
                          (symbol, tf, int(limit)))
        if not rows and symbol:
            # Broker-symbol case mismatch: the cache stores the broker case
            # (e.g. 'SpotBrent') while canonical callers ask for 'SPOTBRENT'.
            # Resolve once, case-insensitively (expression index keeps this
            # off the hot path), and retry with the stored case.
            found = self._rows("SELECT symbol FROM ict_bars WHERE timeframe = ? AND UPPER(symbol) = UPPER(?) LIMIT 1",
                               (tf, symbol))
            if found and found[0]["symbol"] != symbol:
                return self.list_bars(found[0]["symbol"], timeframe, limit)
        return list(reversed([_loads(row["payload"]) for row in rows if _loads(row["payload"]) is not None]))

    def list_bars_since(self, symbol: str, timeframe: str, since: str, limit: int = 10000) -> list[dict[str, Any]]:
        """Closed bars opened at or after ``since`` (server-clock ISO text, compared lexicographically)."""
        rows = self._rows("SELECT payload FROM ict_bars WHERE symbol = ? AND timeframe = ? AND timestamp >= ? ORDER BY timestamp ASC LIMIT ?",
                          (symbol, timeframe.upper(), str(since), int(limit)))
        return [payload for payload in (_loads(row["payload"]) for row in rows) if payload is not None]

    def last_bar_time(self, symbol: str, timeframe: str) -> Optional[str]:
        rows = self._rows("SELECT MAX(timestamp) AS t FROM ict_bars WHERE symbol = ? AND timeframe = ?", (symbol, timeframe.upper()))
        return rows[0]["t"] if rows and rows[0]["t"] else None

    # ----------------------------------------------------------------- ideas
    _IDEA_COLUMNS = ("idea_id", "source", "symbol", "canonical_symbol", "timeframe", "direction", "state", "tracking", "score", "tier",
                     "probability", "detected_at", "resolved_at", "outcome", "result_r", "limit_outcome", "limit_r", "engine_version")

    def upsert_ideas(self, ideas: list[dict[str, Any]]) -> int:
        """Upsert under a writer lock; indexed columns and payload stay consistent."""
        valid = [idea for idea in ideas if idea.get("idea_id")]
        if not valid:
            return 0
        for attempt in range(5):
            try:
                with self._lock, closing(self._connect()) as conn:
                    conn.execute("BEGIN IMMEDIATE")
                    try:
                        for idea in valid:
                            self._upsert_idea(conn, idea, _now())
                        conn.execute("COMMIT")
                    except Exception:
                        conn.execute("ROLLBACK")
                        raise
                return len(valid)
            except sqlite3.OperationalError as exc:
                if "locked" in str(exc).lower() and attempt < 4:
                    time.sleep(0.1 * (attempt + 1))
                    continue
                raise
        return 0

    def _upsert_idea(self, conn: sqlite3.Connection, idea: dict[str, Any], now: str) -> None:
        """Merge monotonic lifecycle fields inside the same transaction as the write."""
        idea = dict(idea)
        row = conn.execute("SELECT payload FROM ict_ideas WHERE idea_id=?", (idea["idea_id"],)).fetchone()
        existing = (_loads(row["payload"]) or {}) if row else {}
        final_states = {"alvo", "stop", "tempo", "expirada", "invalidada", "descartada", "sem_m5"}
        stages = {"armada": 0, "na_zona": 1, "confirmada": 2, **{state: 3 for state in final_states}}
        stale = (stages.get(existing.get("state"), -1) > stages.get(idea.get("state"), -1)
                 or len(existing.get("events") or []) > len(idea.get("events") or []))
        if existing.get("state") in final_states or stale:
            # Protect the complete published M5 lifecycle, not just the SQL
            # state column. The independent limit arm may still complete.
            for key in ("state", "state_reason", "events", "zone_entry", "confirmation", "trade",
                        "outcome", "result_r", "resolved_at", "m5_coverage", "window"):
                if key in existing:
                    idea[key] = existing[key]
            if stale:
                for key in ("limit_trade", "limit_outcome", "limit_r", "tracking"):
                    if key in existing:
                        idea[key] = existing[key]
            else:
                idea["tracking"] = bool(existing.get("tracking") and (idea.get("limit_trade") or {}).get("status") == "open")
        # The parallel limit arm is monotonic independently of the M5 state.
        if existing.get("limit_outcome") in {"alvo", "stop", "tempo"}:
            for key in ("limit_trade", "limit_outcome", "limit_r"):
                idea[key] = existing.get(key)
        # A stale writer must not erase delivery acknowledgements.
        if existing.get("notified"):
            idea["notified"] = list(dict.fromkeys([*existing["notified"], *(idea.get("notified") or [])]))
        values = [idea.get(column) for column in self._IDEA_COLUMNS]
        values[self._IDEA_COLUMNS.index("tracking")] = 1 if idea.get("tracking") else 0
        score = idea.get("score")
        values[self._IDEA_COLUMNS.index("score")] = int(score) if score is not None else None
        probability = idea.get("probability")
        values[self._IDEA_COLUMNS.index("probability")] = (probability or {}).get("p") if isinstance(probability, dict) else probability
        columns = ", ".join(self._IDEA_COLUMNS)
        updates = ", ".join(f"{c}=excluded.{c}" for c in self._IDEA_COLUMNS if c != "idea_id")
        conn.execute(
            f"INSERT INTO ict_ideas({columns}, created_at, updated_at, payload) VALUES ({', '.join('?' * (len(self._IDEA_COLUMNS) + 3))}) "
            f"ON CONFLICT(idea_id) DO UPDATE SET {updates}, updated_at=excluded.updated_at, payload=excluded.payload",
            (*values, now, now, _dumps(idea)),
        )

    @staticmethod
    def _idea_row(row: sqlite3.Row) -> dict[str, Any]:
        payload = _loads(row["payload"]) or {}
        payload["created_at"] = row["created_at"]
        payload["updated_at"] = row["updated_at"]
        if "_sqlite_detected_at" in row.keys():
            payload["_sqlite_detected_at"] = row["_sqlite_detected_at"]
            payload["_sqlite_idea_id"] = row["_sqlite_idea_id"]
        return payload

    def get_idea(self, idea_id: str) -> Optional[dict[str, Any]]:
        rows = self._rows("SELECT payload, created_at, updated_at FROM ict_ideas WHERE idea_id = ?", (idea_id,))
        return self._idea_row(rows[0]) if rows else None

    def list_ideas(self, source: Optional[str] = "live", states: Optional[Iterable[str]] = None, symbol: Optional[str] = None,
                   timeframe: Optional[str] = None, tracking: Optional[bool] = None, since: Optional[str] = None,
                   until: Optional[str] = None, min_score: int = 0, limit: int = 500, ascending: bool = False,
                   resolved_since: Optional[str] = None, board_order: Optional[str] = None,
                   after: Optional[tuple[Optional[str], str]] = None,
                   include_cursor: bool = False) -> list[dict[str, Any]]:
        clauses, params = [], []
        if after is not None and not ascending:
            raise ValueError("idea cursor pagination requires ascending ordering")
        if source:
            clauses.append("source = ?"); params.append(source)
        states = [s for s in (states or []) if s]
        if states:
            clauses.append(f"state IN ({', '.join('?' * len(states))})"); params.extend(states)
        if symbol:
            clauses.append("(symbol = ? OR canonical_symbol = ?)"); params.extend([symbol, symbol.upper()])
        if timeframe:
            clauses.append("timeframe = ?"); params.append(timeframe.upper())
        if tracking is not None:
            clauses.append("tracking = ?"); params.append(1 if tracking else 0)
        if since:
            clauses.append("detected_at >= ?"); params.append(since)
        if until:
            clauses.append("detected_at < ?"); params.append(until)
        if after is not None:
            after_detected, after_id = after
            if after_detected is None:
                clauses.append("(detected_at IS NOT NULL OR (detected_at IS NULL AND idea_id > ?))")
                params.append(after_id)
            else:
                clauses.append("(detected_at > ? OR (detected_at = ? AND idea_id > ?))")
                params.extend([after_detected, after_detected, after_id])
        if resolved_since:
            clauses.append("resolved_at >= ?"); params.append(resolved_since)
        if min_score:
            clauses.append("score >= ?"); params.append(int(min_score))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        order = "ASC" if ascending else "DESC"
        ordering = f"detected_at {order}, idea_id"
        if board_order == "active":
            ordering = ("CASE state WHEN 'confirmada' THEN 0 WHEN 'na_zona' THEN 1 WHEN 'armada' THEN 2 ELSE 9 END, "
                        "COALESCE(json_extract(payload, '$.eligible'), 0) DESC, COALESCE(score, 0) DESC, "
                        "COALESCE(json_extract(payload, '$.probability.exp_r'), -9) DESC, detected_at DESC, idea_id")
        elif board_order == "resolved":
            ordering = "COALESCE(resolved_at, detected_at) DESC, idea_id"
        elif board_order is not None:
            raise ValueError("unknown board ordering")
        cursor_columns = ", detected_at AS _sqlite_detected_at, idea_id AS _sqlite_idea_id" if include_cursor else ""
        rows = self._rows(f"SELECT payload, created_at, updated_at{cursor_columns} FROM ict_ideas {where} ORDER BY {ordering} LIMIT ?",
                          (*params, int(limit)))
        return [self._idea_row(r) for r in rows]

    def idea_counts(self, source: str = "live") -> dict[str, int]:
        rows = self._rows("SELECT state, COUNT(*) AS n FROM ict_ideas WHERE source = ? GROUP BY state", (source,))
        return {r["state"]: int(r["n"]) for r in rows}

    def known_setup_ids(self, source: str = "live") -> set[str]:
        """Every setup already turned into an idea or attached to one as a confluence."""
        known = {r["setup_id"] for r in self._rows("SELECT json_extract(payload, '$.setup_id') AS setup_id FROM ict_ideas WHERE source = ?", (source,))}
        rows = self._rows("SELECT json_extract(c.value, '$.setup_id') AS setup_id FROM ict_ideas i, json_each(i.payload, '$.confluent') c "
                          "WHERE i.source = ?", (source,))
        known.update(r["setup_id"] for r in rows)
        known.discard(None)
        return known

    def ideas_for_training(self, sources: Iterable[str] = ("live", "replay")) -> list[dict[str, Any]]:
        """Resolved ideas reduced to what the calibration reads (parsing full payloads is slow).

        Includes ``canonical_symbol`` and ``resolved_at`` so consumers such as
        ``services.ict.protections`` can group and order without extra queries.
        """
        sources = list(sources)
        rows = self._rows(
            "SELECT idea_id, source, canonical_symbol, timeframe, direction, score, detected_at, resolved_at, "
            "outcome, result_r, limit_outcome, limit_r, "
            "json_extract(payload, '$.features') AS features, json_extract(payload, '$.trade.rr') AS trade_rr, "
            "json_extract(payload, '$.limit_trade') AS limit_trade, json_array_length(payload, '$.confluent') AS confluent "
            f"FROM ict_ideas WHERE source IN ({', '.join('?' * len(sources))}) AND (outcome IS NOT NULL OR limit_outcome IS NOT NULL) "
            "ORDER BY detected_at", sources)
        out = []
        for r in rows:
            out.append({"idea_id": r["idea_id"], "source": r["source"], "canonical_symbol": r["canonical_symbol"],
                        "timeframe": r["timeframe"], "direction": r["direction"],
                        "score": r["score"], "detected_at": r["detected_at"], "resolved_at": r["resolved_at"],
                        "outcome": r["outcome"], "result_r": r["result_r"],
                        "limit_outcome": r["limit_outcome"], "limit_r": r["limit_r"], "features": _loads(r["features"]) or {},
                        "trade": {"rr": r["trade_rr"]}, "limit_trade": _loads(r["limit_trade"]) or {}, "confluent": [None] * int(r["confluent"] or 0)})
        return out

    def replace_replay_ideas(self, symbol: str, ideas: list[dict[str, Any]]) -> int:
        """Replace one validated replay dataset atomically, without live stickiness.

        A replay is a recomputation, not a series of operational transitions.
        Delete+insert in one transaction permits corrected outcomes while keeping
        the previous complete dataset visible if any insert fails.
        """
        if not isinstance(ideas, list) or not ideas:
            raise ValueError("replay must contain a non-empty list of ideas")
        seen: set[str] = set()
        states = {"armada", "na_zona", "confirmada", "alvo", "stop", "tempo", "expirada", "invalidada", "descartada", "sem_m5"}
        for idea in ideas:
            if not isinstance(idea, dict):
                raise ValueError("replay idea must be an object")
            iid = idea.get("idea_id")
            if not isinstance(iid, str) or not iid.strip() or iid in seen:
                raise ValueError("replay idea_id must be non-empty and unique")
            seen.add(iid)
            if idea.get("source") != "replay" or idea.get("symbol") != symbol:
                raise ValueError("replay source/symbol mismatch")
            if idea.get("timeframe") not in {"M1", "M5", "M15", "M30", "H1", "H4", "D1"} or idea.get("direction") not in {"long", "short"} or idea.get("state") not in states:
                raise ValueError("invalid replay timeframe/direction/state")
            try:
                datetime.fromisoformat(idea.get("detected_at") or "")
            except (ValueError, TypeError) as exc:
                raise ValueError("invalid replay detected_at") from exc
            _dumps(idea)  # reject serialization errors before deleting anything
        with self._lock, closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                for iid in seen:
                    row = conn.execute("SELECT source, symbol FROM ict_ideas WHERE idea_id=?", (iid,)).fetchone()
                    if row and (row["source"] != "replay" or row["symbol"] != symbol):
                        raise ValueError("replay idea_id collides with another dataset")
                conn.execute("DELETE FROM ict_ideas WHERE source='replay' AND symbol=?", (symbol,))
                now = _now()
                for idea in ideas:
                    self._upsert_idea(conn, idea, now)
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return len(ideas)

    def delete_ideas(self, source: str, symbol: Optional[str] = None) -> int:
        """Remove the ideas of one source (the backfill rebuilds ``replay`` from scratch)."""
        if source == "live":
            raise ValueError("live ideas are a record and are never bulk-deleted")
        where, params = "source = ?", [source]
        if symbol:
            where += " AND symbol = ?"
            params.append(symbol)
        rows = self._rows(f"SELECT COUNT(*) AS n FROM ict_ideas WHERE {where}", params)
        self._write(f"DELETE FROM ict_ideas WHERE {where}", params)
        return int(rows[0]["n"]) if rows else 0

    # ------------------------------------------- value-profile diagnostic
    _VP_ACTIVE_STATUSES = ("queued", "running")
    _VP_RUN_MUTABLE = frozenset({
        "status", "processed", "included", "excluded", "failed", "current_idea_id",
        "heartbeat_at", "summary", "error", "started_at", "completed_at",
    })

    @staticmethod
    def _vp_run_row(row: sqlite3.Row) -> dict[str, Any]:
        payload = _loads(row["payload"]) or {}
        payload["run_id"] = row["run_id"]
        payload["status"] = row["status"]
        payload["created_at"] = row["created_at"]
        payload["updated_at"] = row["updated_at"]
        return payload

    def _ensure_vp_run_available(self, conn: sqlite3.Connection, status: Any,
                                 exclude_run_id: Optional[str] = None) -> None:
        if status not in self._VP_ACTIVE_STATUSES:
            return
        params: list[Any] = []
        sql = "SELECT run_id FROM ict_vp_runs WHERE status IN ('queued','running')"
        if exclude_run_id is not None:
            sql += " AND run_id<>?"
            params.append(exclude_run_id)
        conflict = conn.execute(sql + " LIMIT 1", params).fetchone()
        if conflict:
            raise RuntimeError(f"active value-profile run already exists: {conflict['run_id']}")

    def create_vp_run(self, run: dict) -> dict:
        run_id = str(run.get("run_id") or "")
        if not run_id:
            raise ValueError("value-profile run_id is required")
        payload = dict(run)
        now = _now()
        payload["run_id"] = run_id
        payload.setdefault("status", "queued")
        payload.setdefault("created_at", now)
        payload["updated_at"] = payload.get("updated_at") or now
        encoded = _dumps(payload)
        with self._lock, closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                self._ensure_vp_run_available(conn, payload["status"])
                conn.execute(
                    "INSERT INTO ict_vp_runs(run_id,status,created_at,updated_at,payload) VALUES (?,?,?,?,?)",
                    (run_id, payload["status"], payload["created_at"], payload["updated_at"], encoded),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return payload

    def get_vp_run(self, run_id: str) -> Optional[dict[str, Any]]:
        rows = self._rows("SELECT * FROM ict_vp_runs WHERE run_id=?", (run_id,))
        return self._vp_run_row(rows[0]) if rows else None

    def latest_vp_run(self) -> Optional[dict[str, Any]]:
        rows = self._rows("SELECT * FROM ict_vp_runs ORDER BY created_at DESC, run_id DESC LIMIT 1")
        return self._vp_run_row(rows[0]) if rows else None

    def list_vp_runs(self, limit: int = 20) -> list[dict]:
        rows = self._rows(
            "SELECT * FROM ict_vp_runs ORDER BY created_at DESC, run_id DESC LIMIT ?", (int(limit),),
        )
        return [self._vp_run_row(row) for row in rows]

    def _apply_vp_run_patch(self, conn: sqlite3.Connection, run_id: str, patch: dict) -> bool:
        unknown = sorted(set(patch) - self._VP_RUN_MUTABLE)
        if unknown:
            raise ValueError(f"value-profile run columns are not mutable: {', '.join(unknown)}")
        row = conn.execute("SELECT * FROM ict_vp_runs WHERE run_id=?", (run_id,)).fetchone()
        if row is None:
            return False
        payload = _loads(row["payload"]) or {}
        payload.update(patch)
        payload["run_id"] = run_id
        payload["created_at"] = row["created_at"]
        payload["updated_at"] = _now()
        self._ensure_vp_run_available(conn, payload.get("status"), exclude_run_id=run_id)
        conn.execute(
            "UPDATE ict_vp_runs SET status=?,updated_at=?,payload=? WHERE run_id=?",
            (payload.get("status"), payload["updated_at"], _dumps(payload), run_id),
        )
        return True

    def update_vp_run(self, run_id: str, patch: dict) -> None:
        with self._lock, closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                self._apply_vp_run_patch(conn, run_id, patch)
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def find_vp_profile(self, profile_id: str) -> Optional[dict[str, Any]]:
        rows = self._rows("SELECT payload FROM ict_vp_profiles WHERE profile_id=?", (profile_id,))
        return _loads(rows[0]["payload"]) if rows else None

    @staticmethod
    def _vp_observation_group(observation: dict) -> Optional[str]:
        if observation.get("status") == "excluded":
            reason = observation.get("exclusion_reason")
            return str(reason) if reason else None
        diagnostics = observation.get("diagnostics") or {}
        if diagnostics.get("zone_in_value") is True:
            return "inside"
        if diagnostics.get("zone_in_value") is False:
            return "outside"
        return None

    def save_vp_observation(self, profile: Optional[dict], observation: dict, run_patch: dict) -> None:
        run_id = str(observation.get("run_id") or "")
        idea_id = str(observation.get("idea_id") or "")
        if not run_id or not idea_id:
            raise ValueError("value-profile observation run_id and idea_id are required")
        profile_id = observation.get("profile_id")
        if profile is not None and not profile_id:
            raise ValueError("an included value-profile observation requires profile_id")
        profile_payload = _dumps(profile) if profile is not None else None
        observation_payload = _dumps(observation)
        with self._lock, closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                if profile is not None:
                    # Profile identity includes all algorithm/session inputs. An
                    # existing artifact is immutable; retries only add the row.
                    conn.execute(
                        "INSERT OR IGNORE INTO ict_vp_profiles(profile_id,created_at,payload) VALUES (?,?,?)",
                        (profile_id, _now(), profile_payload),
                    )
                conn.execute(
                    "INSERT INTO ict_vp_observations(run_id,idea_id,status,group_key,profile_id,detected_at,payload) "
                    "VALUES (?,?,?,?,?,?,?) ON CONFLICT(run_id,idea_id) DO UPDATE SET "
                    "status=excluded.status,group_key=excluded.group_key,profile_id=excluded.profile_id,"
                    "detected_at=excluded.detected_at,payload=excluded.payload",
                    (run_id, idea_id, observation.get("status"), self._vp_observation_group(observation),
                     profile_id, observation.get("detected_at"), observation_payload),
                )
                if not self._apply_vp_run_patch(conn, run_id, run_patch):
                    raise ValueError(f"value-profile run does not exist: {run_id}")
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

    @staticmethod
    def _vp_observation_filters(run_id: str, status: Optional[str], group: Optional[str]) -> tuple[str, list[Any]]:
        clauses = ["run_id=?"]
        params: list[Any] = [run_id]
        if status is not None:
            clauses.append("status=?")
            params.append(status)
        if group is not None:
            clauses.append("group_key=?")
            params.append(group)
        return " AND ".join(clauses), params

    def list_vp_observations(self, run_id: str, *, status: Optional[str] = None,
                             group: Optional[str] = None, limit: int = 50) -> list[dict]:
        where, params = self._vp_observation_filters(run_id, status, group)
        rows = self._rows(
            f"SELECT payload FROM ict_vp_observations WHERE {where} "
            "ORDER BY detected_at DESC, idea_id LIMIT ?", (*params, int(limit)),
        )
        return [_loads(row["payload"]) for row in rows]

    def count_vp_observations(self, run_id: str, *, status: Optional[str] = None,
                              group: Optional[str] = None) -> int:
        where, params = self._vp_observation_filters(run_id, status, group)
        rows = self._rows(f"SELECT COUNT(*) AS n FROM ict_vp_observations WHERE {where}", params)
        return int(rows[0]["n"])

    def get_vp_observation(self, run_id: str, idea_id: str) -> Optional[dict[str, Any]]:
        rows = self._rows(
            "SELECT payload FROM ict_vp_observations WHERE run_id=? AND idea_id=?", (run_id, idea_id),
        )
        return _loads(rows[0]["payload"]) if rows else None

    def latest_vp_observation_for_idea(self, idea_id: str, run_id: Optional[str] = None) -> Optional[dict[str, Any]]:
        if run_id is not None:
            return self.get_vp_observation(run_id, idea_id)
        rows = self._rows(
            "SELECT o.payload FROM ict_vp_observations o "
            "JOIN ict_vp_runs r ON r.run_id=o.run_id WHERE o.idea_id=? "
            "ORDER BY r.created_at DESC, o.run_id DESC LIMIT 1", (idea_id,),
        )
        return _loads(rows[0]["payload"]) if rows else None

    def prune_vp_runs(self, keep: int = 20) -> None:
        keep = max(0, int(keep))
        with self._lock, closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                expired = [row["run_id"] for row in conn.execute(
                    "SELECT run_id FROM ict_vp_runs WHERE status NOT IN ('queued','running') "
                    "AND run_id NOT IN (SELECT run_id FROM ict_vp_runs "
                    "WHERE status NOT IN ('queued','running') ORDER BY created_at DESC, run_id DESC LIMIT ?)",
                    (keep,),
                ).fetchall()]
                if expired:
                    marks = ",".join("?" * len(expired))
                    conn.execute(f"DELETE FROM ict_vp_observations WHERE run_id IN ({marks})", expired)
                    conn.execute(f"DELETE FROM ict_vp_runs WHERE run_id IN ({marks})", expired)
                conn.execute(
                    "DELETE FROM ict_vp_profiles WHERE NOT EXISTS "
                    "(SELECT 1 FROM ict_vp_observations o WHERE o.profile_id=ict_vp_profiles.profile_id)"
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

    # ------------------------------------------- persistent transport policy
    def reserve_ai_attempt(self, *, arm: str, model: str, base_url: str, source: str,
                           daily_limit: int, hourly_limit: int, per_arm_limit: int,
                           now_epoch: Optional[float] = None, probe_seconds: float = 900) -> str:
        """Reserve before dispatch; uncompleted reservations still consume budget.

        BEGIN IMMEDIATE serializes the check/insert AND half-open probe claim
        across connections/processes, not merely threads sharing this instance.
        """
        base_url = base_url.rstrip('/')
        attempt_id = uuid.uuid4().hex
        with self._lock, closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                # The clock must be sampled after waiting for competing writers.
                # Explicit instants support deterministic callers/tests, but even
                # an older instant must not hide already-committed reservations.
                now = time.time() if now_epoch is None else float(now_epoch)
                day = (now // 86400) * 86400
                circuit = conn.execute("SELECT * FROM ai_circuits WHERE base_url=? AND model=?",
                                       (base_url, model)).fetchone()
                if circuit and ((circuit['open_until'] or 0) > now or (circuit['probe_until'] or 0) > now):
                    raise ValueError('circuit_open')
                daily = conn.execute("SELECT COUNT(*) FROM ai_call_attempts WHERE started_at_epoch>=?", (day,)).fetchone()[0]
                hourly = conn.execute("SELECT COUNT(*) FROM ai_call_attempts WHERE started_at_epoch>?", (now - 3600,)).fetchone()[0]
                per_arm = conn.execute("SELECT COUNT(*) FROM ai_call_attempts WHERE arm=? AND started_at_epoch>=?", (arm, day)).fetchone()[0]
                for code, count, limit in (("daily_limit", daily, daily_limit), ("hourly_limit", hourly, hourly_limit), ("arm_daily_limit", per_arm, per_arm_limit)):
                    if limit and count >= int(limit):
                        raise ValueError(code)
                if circuit and circuit['open_until'] is not None:
                    conn.execute("UPDATE ai_circuits SET probe_until=? WHERE base_url=? AND model=?",
                                 (now + max(1, probe_seconds), base_url, model))
                conn.execute("INSERT INTO ai_call_attempts(attempt_id,arm,model,base_url,source,started_at_epoch) VALUES (?,?,?,?,?,?)",
                             (attempt_id, arm, model, base_url, source, now))
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return attempt_id

    def finish_ai_attempt(self, attempt_id: str, *, status: str, latency_ms: int, tokens: int = 0,
                          breaker_threshold: int = 5, breaker_cooldown: int = 900,
                          now_epoch: Optional[float] = None) -> None:
        now = time.time() if now_epoch is None else float(now_epoch)
        with self._lock, closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                attempt = conn.execute("SELECT * FROM ai_call_attempts WHERE attempt_id=?", (attempt_id,)).fetchone()
                if not attempt:
                    raise ValueError('unknown_attempt')
                if attempt['status'] == 'started':
                    conn.execute("UPDATE ai_call_attempts SET status=?,finished_at_epoch=?,tokens=?,latency_ms=? WHERE attempt_id=?",
                                 (status, now, max(0, int(tokens)), max(0, int(latency_ms)), attempt_id))
                    key = (attempt['base_url'], attempt['model'])
                    row = conn.execute("SELECT failures FROM ai_circuits WHERE base_url=? AND model=?", key).fetchone()
                    failures = 0 if status == 'success' else int(row['failures'] if row else 0) + 1
                    until = now + breaker_cooldown if failures >= breaker_threshold else None
                    conn.execute("INSERT INTO ai_circuits(base_url,model,failures,open_until,probe_until) VALUES (?,?,?,?,NULL) "
                                 "ON CONFLICT(base_url,model) DO UPDATE SET failures=excluded.failures,open_until=excluded.open_until,probe_until=NULL",
                                 (*key, failures, until))
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def ai_circuit_state(self, base_url: str, model: str, *, now_epoch: float) -> dict[str, Any]:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM ai_circuits WHERE base_url=? AND model=?", (base_url.rstrip('/'), model)).fetchone()
        state = dict(row) if row else {'failures': 0, 'open_until': None, 'probe_until': None}
        state['open'] = bool((state['open_until'] or 0) > now_epoch or (state['probe_until'] or 0) > now_epoch)
        return state

    def ai_budget_snapshot(self, *, now_epoch: float) -> dict[str, Any]:
        now = float(now_epoch)
        day = (now // 86400) * 86400
        with closing(self._connect()) as conn:
            # One read transaction: all fields describe the same snapshot.
            conn.execute('BEGIN')
            daily = conn.execute("SELECT arm,COUNT(*) n FROM ai_call_attempts WHERE started_at_epoch>=? AND started_at_epoch<=? GROUP BY arm", (day, now)).fetchall()
            hourly = conn.execute("SELECT COUNT(*) FROM ai_call_attempts WHERE started_at_epoch>? AND started_at_epoch<=?", (now - 3600, now)).fetchone()[0]
            coverage = conn.execute("SELECT value FROM ai_runtime_metadata WHERE key='coverage_started_at'").fetchone()[0]
            conn.execute('COMMIT')
        by_arm = {row['arm']: row['n'] for row in daily}
        return {'client_calls_today': sum(by_arm.values()), 'calls_last_hour': hourly,
                'calls_by_arm': by_arm, 'coverage_started_at': coverage, 'timezone': 'UTC'}

    # ------------------------------------------------------------- ai reviews
    _REVIEW_COLUMNS = ("review_id", "idea_id", "prompt_version", "model", "input_hash", "verdict", "conviction",
                       "reasons", "risks", "wait_for", "invalidation", "target", "missing", "summary",
                       "status", "error", "source", "tokens", "latency_ms", "via_fallback",
                       "cohort_id", "review_stage", "comparison_id", "created_at_epoch", "snapshot_hash", "comparison_eligible",
                       "dispatch_started_at_epoch", "prospective_eligible")

    @staticmethod
    def _review_epoch(value: Any) -> Optional[float]:
        """Reviews only: legacy naive values are the producer's local time."""
        try:
            return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
        except (ValueError, TypeError, OverflowError, OSError):
            return None

    def insert_ai_review(self, review: dict[str, Any]) -> str:
        """One review row. ``review_id`` defaults to
        ``<idea_id>:<input_hash[:12]>:<model-slug>``.

        The model slug is part of the identity on purpose: in the model race
        every arm reviews the same payload, and without it ``INSERT OR REPLACE``
        made each arm erase the previous arm's row (the last arm to write won,
        silently zeroing the sample of every earlier arm).
        """
        slug = re.sub(r"[^A-Za-z0-9]+", "-", str(review.get("model") or "")).strip("-").lower()[:32] or "default"
        review_id = review.get("review_id") or f"{review['idea_id']}:{review['input_hash'][:12]}:{slug}"
        if not review.get("review_id") and review.get("cohort_id"):
            import hashlib
            identity = [review.get(k) for k in ("model", "cohort_id", "review_stage", "prompt_version", "comparison_id")]
            review_id += ":" + hashlib.sha256(_dumps(identity).encode()).hexdigest()[:16]
        created = review.get("created_at") or _now()
        review = {"source": "worker", "cohort_id": "legacy", "review_stage": "legacy",
                  "comparison_eligible": False, **review}
        # Unknown historical dispatch provenance never becomes prospective.
        review["prospective_eligible"] = False
        review["created_at_epoch"] = review.get("created_at_epoch") if review.get("created_at_epoch") is not None else self._review_epoch(created)
        values = [review.get(column) for column in self._REVIEW_COLUMNS]
        values[self._REVIEW_COLUMNS.index("review_id")] = review_id
        values[self._REVIEW_COLUMNS.index("reasons")] = _dumps(review.get("reasons") or [])
        values[self._REVIEW_COLUMNS.index("risks")] = _dumps(review.get("risks") or [])
        values[self._REVIEW_COLUMNS.index("missing")] = _dumps(review.get("missing") or [])
        with self._lock, closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                dispatch = review.get("dispatch_started_at_epoch")
                if isinstance(dispatch, (int, float)) and not isinstance(dispatch, bool) and 0 < dispatch <= time.time():
                    current = conn.execute("SELECT state,outcome,resolved_at FROM ict_ideas WHERE idea_id=?",
                                           (review["idea_id"],)).fetchone()
                    # Conservative completion rule: resolution or a stage change
                    # during transport excludes the row from financial evidence.
                    values[self._REVIEW_COLUMNS.index("prospective_eligible")] = bool(
                        current and current["state"] == review["review_stage"]
                        and current["state"] in ("armada", "na_zona")
                        and not current["outcome"] and not current["resolved_at"])
                conn.execute(
                    f"INSERT OR REPLACE INTO ict_ai_reviews({', '.join(self._REVIEW_COLUMNS)}, created_at) "
                    f"VALUES ({', '.join('?' * (len(self._REVIEW_COLUMNS) + 1))})", (*values, created))
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return review_id

    @staticmethod
    def _review_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "review_id": row["review_id"], "idea_id": row["idea_id"], "prompt_version": row["prompt_version"],
            "model": row["model"], "input_hash": row["input_hash"],
            "verdict": row["verdict"], "conviction": row["conviction"],
            "reasons": _loads(row["reasons"]) or [], "risks": _loads(row["risks"]) or [],
            "wait_for": row["wait_for"], "invalidation": row["invalidation"], "target": row["target"],
            "missing": _loads(row["missing"]) or [], "summary": row["summary"],
            "status": row["status"], "error": row["error"], "source": row["source"],
            "tokens": row["tokens"], "latency_ms": row["latency_ms"], "created_at": row["created_at"],
            "via_fallback": bool(row["via_fallback"]) if "via_fallback" in row.keys() else False,
            **{key: row[key] for key in ("cohort_id", "review_stage", "comparison_id", "created_at_epoch", "snapshot_hash", "comparison_eligible",
                                       "dispatch_started_at_epoch", "prospective_eligible")},
        }

    def ai_review_window(self, *, since_epoch: float, until_epoch: float, models: Iterable[str]) -> dict[str, Any]:
        """Complete stored-review window; no feed LIMIT can truncate a total.

        Latencies describe valid reviews only, not transport attempts. Unknown
        timestamps are excluded explicitly. All queries share one read snapshot.
        """
        names = sorted(set(models))
        if not names:
            return {"models": {}, "agreement_rows": [], "unknown_timestamps": 0}
        marks = ','.join('?' for _ in names)
        where = f"model IN ({marks}) AND created_at_epoch>=? AND created_at_epoch<=?"
        params = (*names, float(since_epoch), float(until_epoch))
        with closing(self._connect()) as conn:
            conn.execute('BEGIN')
            totals = conn.execute(f"""SELECT model, COUNT(*) review_total,
                SUM(status='valid') valid, SUM(status='invalid') invalid,
                SUM(status LIKE 'error%') failed, SUM(COALESCE(tokens,0)) tokens,
                SUM(COALESCE(via_fallback,0)) fallback_count,
                MIN(created_at_epoch) coverage_first_epoch
                FROM ict_ai_reviews WHERE {where} GROUP BY model""", params).fetchall()
            arms = {r['model']: dict(r) for r in totals}
            latest = conn.execute(f"""SELECT * FROM (
                SELECT *, ROW_NUMBER() OVER(PARTITION BY model ORDER BY created_at_epoch DESC, review_id DESC) rn
                FROM ict_ai_reviews WHERE {where}) WHERE rn=1""", params).fetchall()
            historical = conn.execute(f"""SELECT * FROM (
                SELECT *, ROW_NUMBER() OVER(PARTITION BY model ORDER BY created_at_epoch DESC, review_id DESC) rn
                FROM ict_ai_reviews WHERE {where} AND status!='valid') WHERE rn=1""", params).fetchall()
            latencies = conn.execute(f"""SELECT model, COUNT(*) latency_n, AVG(latency_ms) latency_ms_avg,
                MAX(CASE WHEN rn=(n+1)/2 THEN latency_ms END) latency_ms_p50,
                MAX(CASE WHEN rn=MIN(n,CAST(n*0.95 AS INTEGER)+1) THEN latency_ms END) latency_ms_p95
                FROM (SELECT model, latency_ms,
                    ROW_NUMBER() OVER(PARTITION BY model ORDER BY latency_ms,review_id) rn,
                    COUNT(*) OVER(PARTITION BY model) n FROM ict_ai_reviews
                    WHERE {where} AND status='valid' AND latency_ms IS NOT NULL) GROUP BY model""", params).fetchall()
            errors = conn.execute(f"""SELECT model,status,COUNT(*) n FROM ict_ai_reviews
                WHERE {where} AND status LIKE 'error%' GROUP BY model,status""", params).fetchall()
            attempts = conn.execute(f"""SELECT arm,COUNT(*) n FROM ai_call_attempts
                WHERE arm IN ({marks}) AND started_at_epoch>=? AND started_at_epoch<=? GROUP BY arm""", params).fetchall()
            comparable = conn.execute(f"""SELECT * FROM (
                SELECT *,ROW_NUMBER() OVER(PARTITION BY idea_id,model,cohort_id,review_stage
                    ORDER BY created_at_epoch DESC,review_id DESC) rn
                FROM ict_ai_reviews WHERE {where} AND status='valid')
                WHERE rn=1 AND snapshot_hash IS NOT NULL AND snapshot_hash!=''
                    AND review_stage IN ('armada','na_zona') AND cohort_id NOT IN ('','legacy')""", params).fetchall()
            unknown = conn.execute(f"SELECT COUNT(*) FROM ict_ai_reviews WHERE model IN ({marks}) AND created_at_epoch IS NULL", names).fetchone()[0]
            conn.execute('COMMIT')
        for row in latest:
            arms[row['model']]['latest'] = self._review_row(row)
        for row in historical:
            arms[row['model']]['historical_error'] = self._review_row(row)
        for row in latencies:
            arms[row['model']].update(dict(row))
        for row in errors:
            arms[row['model']].setdefault('errors', {})[row['status'].split(':', 1)[-1]] = row['n']
        for row in attempts:
            arms.setdefault(row['arm'], {'model': row['arm']})['attempts'] = row['n']
        return {'models': arms, 'agreement_rows': [self._review_row(r) for r in comparable],
                'unknown_timestamps': unknown}

    def latest_ai_reviews(self, limit: int = 500, since: Optional[str] = None, status: Optional[str] = None,
                          models: Optional[Iterable[str]] = None) -> list[dict[str, Any]]:
        """Newest reviews; joined with ideas by the API, not here. P2-04: status filtered before LIMIT."""
        where, params = [], []
        if since:
            where.append("created_at_epoch >= ?")
            params.append(self._review_epoch(since))
        if status:
            where.append("status = ?")
            params.append(status)
        if models is not None:
            names = sorted(set(models))
            if not names:
                return []
            where.append(f"model IN ({','.join('?' for _ in names)})")
            params.extend(names)
        sql = f"SELECT * FROM ict_ai_reviews {'WHERE ' + ' AND '.join(where) if where else ''} ORDER BY created_at_epoch DESC, review_id DESC LIMIT ?"
        return [self._review_row(r) for r in self._rows(sql, (*params, int(limit)))]

    def latest_ai_review_for_idea(self, idea_id: str) -> Optional[dict[str, Any]]:
        rows = self._rows("SELECT * FROM ict_ai_reviews WHERE idea_id = ? ORDER BY created_at DESC, review_id LIMIT 1", (idea_id,))
        return self._review_row(rows[0]) if rows else None

    def ai_review_by_input_hash(self, input_hash: str, model: Optional[str] = None) -> Optional[dict[str, Any]]:
        """Cache lookup for one input. Prefers a valid review; falls back to the
        latest attempt of any status (invalid/error) so a deterministic failure
        on the same input is not paid for again on every cycle. The reviewer
        ignores cached attempts from another prompt version, so a prompt change
        still triggers a fresh review."""
        if model:
            rows = self._rows("SELECT * FROM ict_ai_reviews WHERE input_hash = ? AND model = ? "
                              "ORDER BY (status = 'valid') DESC, created_at DESC LIMIT 1", (input_hash, model))
        else:
            rows = self._rows("SELECT * FROM ict_ai_reviews WHERE input_hash = ? AND status = 'valid' "
                              "ORDER BY created_at DESC LIMIT 1", (input_hash,))
        return self._review_row(rows[0]) if rows else None

    def ai_review_counts(self, day_prefix: Optional[str] = None) -> dict[str, int]:
        """Counts by status; ``day_prefix`` (``YYYY-MM-DD``) scopes to one local day."""
        where, params = [], []
        if day_prefix:
            where.append("created_at LIKE ?")
            params.append(f"{day_prefix}%")
        sql = f"SELECT status, COUNT(*) AS n FROM ict_ai_reviews {'WHERE ' + ' AND '.join(where) if where else ''} GROUP BY status"
        rows = self._rows(sql, params)
        out = {r["status"]: int(r["n"]) for r in rows}
        out["total"] = sum(out.values())
        return out

    def ai_review_error_counts(self, since: Optional[str] = None) -> list[dict[str, Any]]:
        """Technical-failure counts per (model, error code), newest window first.

        Statuses like ``error:timeout``, ``error:empty_content`` or ``invalid``
        come straight from the stored rows; used by the technical-health ranking.
        """
        where, params = ["status LIKE 'error%'"], []
        if since:
            where.append("created_at >= ?")
            params.append(since)
        sql = (f"SELECT model, status, COUNT(*) AS n, MAX(created_at) AS last_at FROM ict_ai_reviews "
               f"WHERE {' AND '.join(where)} GROUP BY model, status ORDER BY n DESC")
        return [dict(r) for r in self._rows(sql, (*params,))]

    def retire_ai_review_models(self, models: Iterable[str], *, normalize_verdicts: bool = True,
                                dry_run: bool = False) -> dict[str, Any]:
        """Delete rows only for an explicit non-empty list of retired arms.

        Race data is operational evidence, so cleanup is an opt-in maintenance
        task rather than an automatic migration. ``guardar`` was a short-lived
        Drex spelling and is normalized without deleting its valid decisions.
        """
        names = sorted({str(name).strip().lower() for name in models if str(name).strip()})
        if not names:
            raise ValueError("at least one explicit retired model is required")
        with self._lock, closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE" if not dry_run else "BEGIN")
            try:
                marks = ", ".join("?" * len(names))
                inventory = {r["model"]: r["n"] for r in conn.execute(
                    f"SELECT model, COUNT(*) AS n FROM ict_ai_reviews WHERE lower(trim(model)) IN ({marks}) GROUP BY model", names)}
                deleted = sum(inventory.values())
                normalized = int(conn.execute("SELECT COUNT(*) FROM ict_ai_reviews WHERE verdict='guardar'").fetchone()[0]) if normalize_verdicts else 0
                if not dry_run:
                    conn.executemany("INSERT OR IGNORE INTO ict_ai_model_tombstones(model,removed_at) VALUES (?,?)", [(n, _now()) for n in names])
                    if normalize_verdicts:
                        conn.execute("UPDATE ict_ai_reviews SET verdict='aguardar' WHERE verdict='guardar'")
                    conn.execute(f"DELETE FROM ict_ai_reviews WHERE lower(trim(model)) IN ({marks})", names)
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return {"deleted": deleted, "normalized_guardar": normalized, "dry_run": dry_run,
                "models": names, "tables": {"ict_ai_reviews": inventory}}

    def insert_drex_decision(self, decision: dict[str, Any]) -> str:
        """Persist one Drex call decision (state, questions, answers).

        Best-effort: a SQLite failure must never break the Drex caller itself.
        Returns the decision id, or '' when persistence failed.
        """
        try:
            decision_id = decision.get("id") or self._new_decision_id()
            values = [
                decision_id,
                decision.get("idea_id"),
                decision.get("symbol"),
                decision.get("timeframe"),
                decision.get("call_kind"),
                _dumps(decision.get("state") or {}),
                _dumps(decision.get("questions") or {}),
                _dumps(decision.get("answers")),
                _dumps(decision.get("probabilities")),
                decision.get("error"),
                decision.get("latency_ms"),
                decision.get("request_id"),
                decision.get("as_of"),
                decision.get("state_schema_version", 1),
                decision.get("model"),
                decision.get("verdict"),
                decision.get("conviction"),
                decision.get("created_at") or _now(),
            ]
            self._write_many(
                f"INSERT OR REPLACE INTO drex_decisions("
                f"id, idea_id, symbol, timeframe, call_kind, state, questions, "
                f"answers, probabilities, error, latency_ms, request_id, as_of, "
                f"state_schema_version, model, verdict, conviction, created_at) "
                f"VALUES ({', '.join('?' * 18)})",
                [values],
            )
            return decision_id
        except Exception:  # noqa: BLE001 - telemetry never breaks the caller
            logger.debug("drex decision persistence failed", exc_info=True)
            return ""

    def list_drex_decisions(
        self,
        *,
        call_kind: Optional[str] = None,
        limit: int = 5000,
    ) -> list[dict[str, Any]]:
        """Drex decision triples, newest first; ``call_kind`` filters."""
        clauses, params = [], []
        if call_kind:
            clauses.append("call_kind = ?")
            params.append(call_kind)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._rows(
            f"SELECT * FROM drex_decisions {where} ORDER BY created_at DESC, rowid DESC "
            f"LIMIT ?", (*params, int(limit)))
        return [self._decision_row(r) for r in rows]

    @staticmethod
    def _new_decision_id() -> str:
        import uuid
        return uuid.uuid4().hex[:24]

    @staticmethod
    def _decision_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"], "idea_id": row["idea_id"], "symbol": row["symbol"],
            "timeframe": row["timeframe"], "call_kind": row["call_kind"],
            "state": _loads(row["state"]), "questions": _loads(row["questions"]),
            "answers": _loads(row["answers"]),
            "probabilities": _loads(row["probabilities"]), "error": row["error"],
            "latency_ms": row["latency_ms"], "request_id": row["request_id"],
            "as_of": row["as_of"], "state_schema_version": row["state_schema_version"],
            "model": row["model"], "verdict": row["verdict"],
            "conviction": row["conviction"], "created_at": row["created_at"],
        }

    def confirm_ai_comparison(self, comparison_id: str, *, idea_id: str, review_stage: str) -> bool:
        """Commit eligibility for both new rows atomically, before resolution only."""
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            idea = conn.execute("SELECT state,outcome,resolved_at FROM ict_ideas WHERE idea_id=?", (idea_id,)).fetchone()
            rows = conn.execute("SELECT * FROM ict_ai_reviews WHERE comparison_id=?", (comparison_id,)).fetchall()
            eligible = bool(idea and idea["state"] == review_stage and review_stage in ("armada", "na_zona")
                            and not idea["outcome"] and not idea["resolved_at"] and len(rows) == 2
                            and {r["prompt_version"] for r in rows} == {"ict-review-v2", "ict-review-v3"}
                            and all(r["status"] == "valid" and r["prospective_eligible"] and r["idea_id"] == idea_id
                                    and r["review_stage"] == review_stage for r in rows)
                            and len({(r["model"], r["cohort_id"], r["snapshot_hash"]) for r in rows}) == 1
                            and all(r["snapshot_hash"] for r in rows))
            if eligible:
                conn.execute("UPDATE ict_ai_reviews SET comparison_eligible=1 WHERE comparison_id=?", (comparison_id,))
            conn.commit()
            return eligible

    def ai_reviews_for_training(self, limit: Optional[int] = 2000, *, models=None, cohort_id=None, since_epoch=None) -> list[dict[str, Any]]:
        """Valid reviews joined with the idea outcome, for the shadow comparison (§3.5)."""
        clauses, params = ["r.status = 'valid'"], []
        if models is not None:
            names = sorted(set(models))
            if not names:
                return []
            clauses.append(f"r.model IN ({','.join('?' for _ in names)})")
            params.extend(names)
        if cohort_id is not None:
            clauses.append("r.cohort_id = ?")
            params.append(cohort_id)
        if since_epoch is not None:
            clauses.append("r.created_at_epoch >= ?")
            params.append(float(since_epoch))
        sql = (
            "SELECT r.review_id,r.idea_id,r.input_hash,r.status,r.cohort_id,r.review_stage,r.comparison_id, "
            "r.created_at_epoch,r.snapshot_hash,r.comparison_eligible,r.dispatch_started_at_epoch,r.prospective_eligible, "
            "r.verdict, r.conviction, r.created_at, r.model, r.prompt_version, "
            "i.outcome, i.result_r, i.limit_outcome, i.limit_r, i.resolved_at "
            "FROM ict_ai_reviews r LEFT JOIN ict_ideas i ON i.idea_id = r.idea_id "
            f"WHERE {' AND '.join(clauses)} ORDER BY r.created_at_epoch DESC, r.created_at DESC, r.review_id DESC")
        if limit is not None:
            sql += " LIMIT ?"
            params.append(int(limit))
        rows = self._rows(sql, params)
        return [dict(r) for r in rows]

    def bar_symbols(self, timeframe: str) -> list[str]:
        return [r["symbol"] for r in self._rows("SELECT DISTINCT symbol FROM ict_bars WHERE timeframe = ? ORDER BY symbol", (timeframe.upper(),))]

    def upsert_setups(self, setups: list[dict[str, Any]]) -> int:
        now = _now()
        rows = [(s["setup_id"], s.get("symbol"), s.get("canonical_symbol"), s.get("timeframe"), s.get("direction"), int(s.get("score") or 0), s.get("status", "active"),
                 s.get("zone_id"), s.get("created_bar_time"), now, now, _dumps(s)) for s in setups if s.get("setup_id")]
        self._write_many(
            "INSERT INTO setups(setup_id, symbol, canonical_symbol, timeframe, direction, score, status, zone_id, created_bar_time, first_seen_at, updated_at, payload) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(setup_id) DO UPDATE SET score=excluded.score, status=excluded.status, updated_at=excluded.updated_at, payload=excluded.payload",
            rows,
        )
        return len(rows)

    def expire_setups(self, symbol: str, timeframe: str, keep_ids: set[str]) -> int:
        rows = self._rows("SELECT setup_id FROM setups WHERE symbol = ? AND timeframe = ? AND status = 'active'", (symbol, timeframe))
        missing = [r["setup_id"] for r in rows if r["setup_id"] not in keep_ids]
        if missing:
            self._write_many("UPDATE setups SET status = 'expired', updated_at = ? WHERE setup_id = ?", [(_now(), sid) for sid in missing])
        return len(missing)

    def expire_setups_for_canonical_except(self, canonical_symbol: str, keep_symbol: str, keep_ids: set[str]) -> int:
        """Expire stale broker-symbol variants for the same canonical asset."""
        rows = self._rows("SELECT setup_id FROM setups WHERE canonical_symbol = ? AND symbol != ? AND status = 'active'",
                          (canonical_symbol.upper(), keep_symbol))
        stale = [row["setup_id"] for row in rows if row["setup_id"] not in keep_ids]
        if stale:
            self._write_many("UPDATE setups SET status = 'expired', updated_at = ? WHERE setup_id = ?",
                             [(_now(), setup_id) for setup_id in stale])
        return len(stale)

    def list_setups(self, limit: int = 100, min_score: int = 0, status: str = "active", symbol: Optional[str] = None) -> list[dict[str, Any]]:
        clauses, params = [], []
        if status and status != "all":
            clauses.append("status = ?"); params.append(status)
        if min_score:
            clauses.append("score >= ?"); params.append(int(min_score))
        if symbol:
            clauses.append("(symbol = ? OR canonical_symbol = ?)"); params.extend([symbol, symbol.upper()])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._rows(f"SELECT payload, status, updated_at FROM setups {where} ORDER BY score DESC, updated_at DESC LIMIT ?", (*params, int(limit)))
        out = []
        for r in rows:
            payload = _loads(r["payload"]) or {}
            payload["status"] = r["status"]
            payload["updated_at"] = r["updated_at"]
            out.append(payload)
        return out

    # ---------------------------------------------------------------- alerts
    def last_alert_at(self, alert_key: str) -> Optional[str]:
        rows = self._rows("SELECT created_at FROM alerts WHERE alert_key = ? ORDER BY id DESC LIMIT 1", (alert_key,))
        return rows[0]["created_at"] if rows else None

    def append_alert(self, alert: dict[str, Any], cooldown_seconds: int = 0) -> bool:
        """Insert unless the same key fired within ``cooldown_seconds``. Returns True when stored."""
        key = str(alert.get("alert_key") or "")
        if cooldown_seconds and key:
            last = self.last_alert_at(key)
            if last:
                try:
                    elapsed = (datetime.now() - datetime.fromisoformat(last)).total_seconds()
                    if elapsed < cooldown_seconds:
                        return False
                except (ValueError, TypeError):
                    logger.warning("Corrupt last_alert_at timestamp %r — treating cooldown as expired", last)
        created = alert.get("created_at") or _now()
        alert = {**alert, "created_at": created}
        is_idea = bool(key) and str(alert.get("type") or "").startswith("IDEA_")
        # IDEA_* transitions are permanently unique events: dedupe against
        # alert_keys_seen (never pruned), so a pruned row cannot re-notify
        # when the same transition is re-emitted. Other types recur freely
        # once their cooldown expires. Check (not insert) first: the key is
        # only burned after the alert itself is stored, so a failed insert
        # never permanently suppresses a transition that never landed.
        if is_idea and self._rows(
            "SELECT 1 FROM alert_keys_seen WHERE alert_key = ?", (key,)
        ):
            return False
        inserted = self._write(
            "INSERT OR IGNORE INTO alerts(alert_key, type, severity, symbol, canonical_symbol, timeframe, zone_id, score, created_at, payload) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (key, alert.get("type"), alert.get("severity"), alert.get("symbol"), alert.get("canonical_symbol"), alert.get("timeframe"), alert.get("zone_id"),
             int(alert.get("score") or 0), created, _dumps(alert)),
        )
        if inserted and is_idea:
            try:
                self._write(
                    "INSERT OR IGNORE INTO alert_keys_seen(alert_key, first_seen) VALUES (?,?)",
                    (key, created),
                )
            except Exception as exc:  # noqa: BLE001 - alert is stored; unique index still guards it while live
                logger.error(f"alert_keys_seen record failed for {key}: {exc}")
        return inserted > 0

    @staticmethod
    def _alert_filter(since=None, symbol=None, alert_type=None, min_score=0, category="all", snapshot_id=None):
        clauses, params = [], []
        if since:
            clauses.append("created_at > ?"); params.append(since)
        if symbol:
            clauses.append("(symbol = ? OR canonical_symbol = ?)"); params.extend([symbol, symbol.upper()])
        if alert_type:
            clauses.append("type = ?"); params.append(alert_type)
        if min_score:
            clauses.append("score >= ?"); params.append(int(min_score))
        if category == "ideas":
            clauses.append("type GLOB 'IDEA_*'")
        elif category == "structure":
            clauses.append("type NOT GLOB 'IDEA_*'")
        elif category != "all":
            raise ValueError("invalid alert category")
        if snapshot_id is not None:
            clauses.append("id <= ?"); params.append(int(snapshot_id))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        return where, params

    @staticmethod
    def _alert_payloads(rows):
        return [{**(_loads(r["payload"]) or {}), "id": r["id"]} for r in rows]

    @staticmethod
    def _alert_source(category="all", symbol=None, alert_type=None, **_):
        # A type-range index sorts by type before ID. For whole-category pages
        # the partial ID index avoids that temporary sort and table-wide counts.
        if not symbol and not alert_type and category in {"ideas", "structure"}:
            return f"alerts INDEXED BY idx_alerts_feed_{category}"
        return "alerts"

    def list_alerts(self, since: Optional[str] = None, limit: int = 200, symbol: Optional[str] = None, alert_type: Optional[str] = None, min_score: int = 0) -> list[dict[str, Any]]:
        where, params = self._alert_filter(since, symbol, alert_type, min_score)
        rows = self._rows(f"SELECT id, payload FROM alerts {where} ORDER BY id DESC LIMIT ?", (*params, int(limit)))
        return self._alert_payloads(rows)

    def alerts_page(self, *, since=None, limit=50, offset=0, symbol=None, alert_type=None,
                    min_score=0, category="all", snapshot_id=None) -> dict[str, Any]:
        """Anchored newest-first page. Retention/deletion can still shrink the set.

        Count and rows share one SQLite snapshot; new IDs do not shift later
        pages when the caller retains snapshot_id. Existing list callers stay lists.
        """
        limit, offset = int(limit), int(offset)
        if limit < 1 or offset < 0 or (snapshot_id is not None and int(snapshot_id) < 0):
            raise ValueError("invalid alert pagination")
        with self._lock, closing(self._connect()) as conn:
            conn.execute("BEGIN")
            try:
                if snapshot_id is None:
                    snapshot_id = conn.execute("SELECT COALESCE(MAX(id),0) FROM alerts").fetchone()[0]
                snapshot_id = int(snapshot_id)
                where, params = self._alert_filter(since, symbol, alert_type, min_score, category, snapshot_id)
                source = self._alert_source(category=category, symbol=symbol, alert_type=alert_type)
                total = conn.execute(f"SELECT COUNT(*) FROM {source} {where}", params).fetchone()[0]
                rows = conn.execute(f"SELECT id, payload FROM {source} {where} ORDER BY id DESC LIMIT ? OFFSET ?",
                                    (*params, limit, offset)).fetchall()
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        items = self._alert_payloads(rows)
        return {"items": items, "total": total, "limit": limit, "offset": offset,
                "snapshot_id": snapshot_id, "has_more": offset + len(items) < total}

    # ----------------------------------------------------------------- audit
    def append_audit(self, entry: dict[str, Any]) -> None:
        self._write("INSERT INTO commands_audit(command_id, action, success, error, created_at, payload) VALUES (?,?,?,?,?,?)",
                    (entry.get("id") or entry.get("command_id"), entry.get("action"), 1 if entry.get("success") else 0, entry.get("error"), entry.get("at") or _now(), _dumps(entry)))

    def list_audit(self, limit: int = 200) -> list[dict[str, Any]]:
        return [_loads(r["payload"]) for r in self._rows("SELECT payload FROM commands_audit ORDER BY id DESC LIMIT ?", (int(limit),))]

    # ----------------------------------------------------------- ict health
    def set_ict_health(self, symbol: str, payload: dict[str, Any]) -> None:
        self._write("INSERT INTO ict_health(symbol, canonical_symbol, status, updated_at, payload) VALUES (?,?,?,?,?) ON CONFLICT(symbol) DO UPDATE SET "
                    "canonical_symbol=excluded.canonical_symbol, status=excluded.status, updated_at=excluded.updated_at, payload=excluded.payload",
                    (symbol, payload.get("canonical_symbol"), payload.get("status"), _now(), _dumps(payload)))

    def list_ict_health(self) -> list[dict[str, Any]]:
        out = []
        for r in self._rows("SELECT payload, updated_at FROM ict_health ORDER BY symbol"):
            payload = _loads(r["payload"]) or {}
            payload["updated_at"] = r["updated_at"]
            out.append(payload)
        return out

    # --------------------------------------------------------------- watermark
    def set_watermark(self, symbol: str, timeframe: str, payload: dict[str, Any]) -> None:
        self._write(
            "INSERT INTO ict_watermarks(symbol, timeframe, last_attempt, last_success, last_closed_bar, ok, error, updated_at, payload) "
            "VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(symbol, timeframe) DO UPDATE SET "
            "last_attempt=excluded.last_attempt, last_success=excluded.last_success, "
            "last_closed_bar=excluded.last_closed_bar, ok=excluded.ok, error=excluded.error, "
            "updated_at=excluded.updated_at, payload=excluded.payload",
            (symbol, str(timeframe or "").upper(), payload.get("last_attempt"), payload.get("last_success"),
             payload.get("last_closed_bar"), 1 if payload.get("ok") else 0, payload.get("error"), _now(), _dumps(payload)),
        )

    def list_watermarks(self) -> list[dict[str, Any]]:
        out = []
        for r in self._rows("SELECT payload, updated_at FROM ict_watermarks ORDER BY symbol, timeframe"):
            payload = _loads(r["payload"]) or {}
            payload["updated_at"] = r["updated_at"]
            out.append(payload)
        return out

    # ------------------------------------------------------------------ outbox
    def commit_idea_event(self, idea: dict[str, Any], alert: Optional[dict[str, Any]] = None,
                          outbox: Optional[dict[str, Any]] = None) -> bool:
        """Single-event form of the same atomic, idempotent batch contract."""
        return self.commit_idea_batch(idea, [(alert, outbox)] if alert is not None or outbox is not None else [])

    def commit_idea_batch(self, idea: dict[str, Any], pairs: list[tuple[Optional[dict[str, Any]], Optional[dict[str, Any]]]]) -> bool:
        """Atomically: upsert da ideia + N alertas + N outboxes (P0-01).

        Toda a transicao deve durar ou nada dura: nunca persistir eventos
        sem os alertas/outboxes correspondentes.
        """
        if not idea.get("idea_id"):
            return False
        now = _now()
        for attempt in range(5):
            try:
                with self._lock, closing(self._connect()) as conn:
                    conn.execute("BEGIN IMMEDIATE")
                    try:
                        self._upsert_idea(conn, idea, now)
                        for alert, outbox in pairs:
                            # Permanent IDEA_* dedupe, in this transaction:
                            # claim the key before outbox/alert inserts, so a
                            # rollback un-burns it and a pruned alert row can
                            # never re-notify via this path (see append_alert).
                            alert_key = str(alert.get("alert_key") or "") if alert is not None else ""
                            if alert is not None and alert_key and str(alert.get("type") or "").startswith("IDEA_"):
                                seen_cur = conn.execute(
                                    "INSERT OR IGNORE INTO alert_keys_seen(alert_key, first_seen) VALUES (?,?)",
                                    (alert_key, alert.get("created_at") or now),
                                )
                                if seen_cur.rowcount == 0:
                                    continue
                            if outbox is not None:
                                oid = str(outbox.get("id") or "")
                                key = str(outbox.get("transition_key") or "")
                                owner = conn.execute("SELECT idea_id, transition_key FROM ict_outbox WHERE id=?", (oid,)).fetchone()
                                if not oid or not key or (owner and (owner["idea_id"], owner["transition_key"]) != (idea["idea_id"], key)):
                                    conn.execute("ROLLBACK")
                                    return False
                                previous = conn.execute("SELECT 1 FROM ict_outbox WHERE idea_id=? AND transition_key=?", (idea["idea_id"], key)).fetchone()
                                if previous:
                                    continue  # claim the transition BEFORE inserting its alert
                                outbox = {**outbox, "idea_id": idea["idea_id"]}
                                conn.execute(
                                    "INSERT INTO ict_outbox(id, idea_id, transition_key, state, mode, status, pushed, created_at, updated_at, payload) "
                                    "VALUES (?,?,?,?,?,?,?,?,?,?)",
                                    (oid, idea["idea_id"], key, str(outbox.get("state") or ""), str(outbox.get("mode") or "live"),
                                     str(outbox.get("status") or "pending"), outbox.get("pushed"), now, now, _dumps(outbox)),
                                )
                            if alert is not None:
                                alert = {**alert, "created_at": alert.get("created_at") or now}
                                conn.execute(
                                    "INSERT INTO alerts(alert_key, type, severity, symbol, canonical_symbol, timeframe, zone_id, score, created_at, payload) VALUES (?,?,?,?,?,?,?,?,?,?) "
                                    "ON CONFLICT DO NOTHING",
                                    (str(alert.get("alert_key") or ""), alert.get("type"), alert.get("severity"), alert.get("symbol"),
                                     alert.get("canonical_symbol"), alert.get("timeframe"), alert.get("zone_id"),
                                     int(alert.get("score") or 0), alert["created_at"], _dumps(alert)),
                                )
                        conn.execute("COMMIT")
                    except Exception:
                        conn.execute("ROLLBACK")
                        raise
                return True
            except sqlite3.OperationalError as exc:
                if "locked" in str(exc).lower() and attempt < 4:
                    time.sleep(0.1 * (attempt + 1))
                    continue
                raise
        return False

    def update_outbox(self, idea_id: str, transition_key: str, status: str, pushed: Optional[bool] = None,
                      *, delivery: Optional[dict[str, Any]] = None, claim_token: Optional[str] = None) -> None:
        with self._lock, closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute("SELECT payload, status, pushed FROM ict_outbox WHERE idea_id=? AND transition_key=?", (idea_id, transition_key)).fetchone()
                if row:
                    payload = _loads(row["payload"]) or {}
                    if claim_token is not None and payload.get("claim_token") != claim_token:
                        conn.execute("COMMIT")
                        return  # an expired owner cannot release or ACK a newer claim
                    if row["status"] == "delivered":
                        status, pushed = "delivered", True
                    elif pushed is None:
                        pushed = bool(row["pushed"]) if row["pushed"] is not None else None
                    payload.update({"status": status, "pushed": pushed, "lease_until": 0})
                    if delivery is not None and row["status"] != "delivered":
                        payload["delivery"] = delivery
                    conn.execute("UPDATE ict_outbox SET status=?, pushed=?, updated_at=?, payload=? WHERE idea_id=? AND transition_key=?",
                                 (status, None if pushed is None else int(pushed), _now(), _dumps(payload), idea_id, transition_key))
                    if status == "delivered":
                        idea_row = conn.execute("SELECT payload FROM ict_ideas WHERE idea_id=?", (idea_id,)).fetchone()
                        if idea_row:
                            idea = _loads(idea_row["payload"]) or {}
                            idea["notified"] = list(dict.fromkeys([*(idea.get("notified") or []), payload["state"]]))
                            self._upsert_idea(conn, idea, _now())
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def claim_outbox(self, idea_id: str, transition_key: str, *, now: Optional[float] = None, lease_seconds: float = 300) -> Optional[dict[str, Any]]:
        """One sender owns a pending event; a crash releases it after the lease."""
        now = time.time() if now is None else now
        with self._lock, closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute("SELECT payload, status FROM ict_outbox WHERE idea_id=? AND transition_key=?", (idea_id, transition_key)).fetchone()
                payload = (_loads(row["payload"]) or {}) if row else {}
                if not row or row["status"] not in {"pending", "sending"} or float(payload.get("lease_until") or 0) > now:
                    conn.execute("COMMIT")
                    return None
                payload.update({"status": "sending", "lease_until": now + lease_seconds,
                                "attempts": int(payload.get("attempts") or 0) + 1, "claim_token": uuid.uuid4().hex})
                conn.execute("UPDATE ict_outbox SET status='sending', updated_at=?, payload=? WHERE idea_id=? AND transition_key=?",
                             (_now(), _dumps(payload), idea_id, transition_key))
                conn.execute("COMMIT")
                return payload
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def pending_outbox(self, limit: int = 200) -> list[dict[str, Any]]:
        return [_loads(r["payload"]) for r in self._rows(
            "SELECT payload FROM ict_outbox WHERE status IN ('pending','sending') ORDER BY created_at, rowid LIMIT ?", (int(limit),))]

    def pending_notification_states(self, idea_id: str) -> set[str]:
        """Durable delivery intentions/ACKs, including dependencies from earlier batches."""
        return {r["state"] for r in self._rows(
            "SELECT state FROM ict_outbox WHERE idea_id=? AND mode='live' "
            "AND status IN ('pending','sending','delivery_unknown','delivered') AND json_extract(payload, '$.notify')=1", (idea_id,))}

    def outbox_summary(self) -> dict[str, Any]:
        # One read snapshot, one alias per row; aggregate inside SQLite rather
        # than loading the entire outbox's payloads into worker memory.
        rows = self._rows("""
            WITH safe AS (
                SELECT status, CASE WHEN json_valid(payload) THEN payload ELSE '{}' END AS doc FROM ict_outbox
            ), receipts AS (
                SELECT status, CASE
                    WHEN json_type(doc,'$.delivery.channel_status')='object' THEN json_extract(doc,'$.delivery.channel_status')
                    WHEN json_type(doc,'$.delivery.channel_receipts')='object' THEN json_extract(doc,'$.delivery.channel_receipts')
                    ELSE '{}' END AS channels FROM safe
            ), observed AS (
                SELECT j.key AS channel, CASE WHEN j.type='object' THEN
                    CASE WHEN json_type(j.value,'$.status')='text' AND json_extract(j.value,'$.status')<>''
                    THEN json_extract(j.value,'$.status') ELSE 'unknown' END ELSE 'unknown' END AS state
                FROM receipts, json_each(receipts.channels) j
            )
            SELECT 'status' AS kind, status AS name, '' AS state, COUNT(*) AS n FROM receipts GROUP BY status
            UNION ALL
            SELECT 'channel', channel, state, COUNT(*) FROM observed GROUP BY channel,state
            UNION ALL
            SELECT 'missing', 'unknown', 'unknown', COUNT(*) FROM receipts
                WHERE NOT EXISTS (SELECT 1 FROM json_each(receipts.channels))
        """)
        by_status, by_channel, missing = {}, {}, 0
        for row in rows:
            if row["kind"] == "status":
                by_status[row["name"]] = row["n"]
            elif row["kind"] == "channel":
                by_channel.setdefault(row["name"], {})[row["state"]] = row["n"]
            else:
                missing = row["n"]
        if missing:
            unknown = by_channel.setdefault("unknown", {})
            unknown["unknown"] = unknown.get("unknown", 0) + missing
        return {"total": sum(by_status.values()), "by_status": by_status,
                "by_channel": by_channel, "without_channel_receipts": missing}

    def list_outbox(self, limit: int = 200) -> list[dict[str, Any]]:
        out = []
        for r in self._rows("SELECT payload, updated_at FROM ict_outbox ORDER BY created_at DESC LIMIT ?", (int(limit),)):
            payload = _loads(r["payload"]) or {}
            payload["updated_at"] = r["updated_at"]
            out.append(payload)
        return out

    # -------------------------------------------------------------------- kv
    def save_dst_state(self, trades: list[dict[str, Any]], state: dict[str, Any]) -> None:
        """Append changed trade versions and checkpoint the cursor atomically."""
        import hashlib

        with self._lock, closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                for trade in trades:
                    payload = json.dumps(trade, sort_keys=True, ensure_ascii=False, default=str)
                    fingerprint = hashlib.sha256(payload.encode("utf-8")).hexdigest()
                    previous = conn.execute(
                        "SELECT fingerprint FROM dst_trades WHERE trade_id=? ORDER BY event_id DESC LIMIT 1",
                        (str(trade["id"]),),
                    ).fetchone()
                    if previous is None or previous["fingerprint"] != fingerprint:
                        conn.execute(
                            "INSERT INTO dst_trades(trade_id,fingerprint,symbol,timeframe,direction,entry_time,exit_time,payload,recorded_at) VALUES (?,?,?,?,?,?,?,?,?)",
                            (str(trade["id"]), fingerprint, trade.get("symbol"), trade.get("timeframe"), trade.get("direction"),
                             trade.get("entry_time"), trade.get("exit_time"), payload, _now()),
                        )
                conn.execute("INSERT OR REPLACE INTO kv(key,value,updated_at) VALUES (?,?,?)",
                             ("dst_trades_state", _dumps(state), _now()))
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def dst_history(self, *, limit: int = 50, offset: int = 0, symbol: Optional[str] = None,
                    timeframe: Optional[str] = None, direction: Optional[str] = None) -> dict[str, Any]:
        """Latest trade versions, with stable pagination across the full archive."""
        conditions, params = [], []
        for column, value in (("symbol", symbol), ("timeframe", timeframe), ("direction", direction)):
            if value:
                conditions.append(f"{column}=?")
                params.append(value)
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        latest = "WITH latest AS (SELECT * FROM dst_trades WHERE event_id IN (SELECT MAX(event_id) FROM dst_trades GROUP BY trade_id)) "
        with closing(self._connect()) as conn:
            total = conn.execute(latest + "SELECT COUNT(*) FROM latest" + where, params).fetchone()[0]
            rows = conn.execute(latest + "SELECT payload FROM latest" + where +
                                " ORDER BY COALESCE(exit_time,entry_time) DESC, trade_id DESC LIMIT ? OFFSET ?",
                                [*params, max(1, int(limit)), max(0, int(offset))]).fetchall()
        return {"items": [_loads(row["payload"]) for row in rows], "total": total,
                "limit": max(1, int(limit)), "offset": max(0, int(offset))}

    def set_value(self, key: str, value: Any) -> None:
        self._write("INSERT INTO kv(key, value, updated_at) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                    (key, _dumps(value), _now()))

    def get_value(self, key: str, default: Any = None) -> Any:
        rows = self._rows("SELECT value FROM kv WHERE key = ?", (key,))
        return _loads(rows[0]["value"]) if rows else default

    # ------------------------------------------------------------ backtests
    def save_backtest_bars_snapshot(self, bars: list[dict[str, Any]]) -> str:
        """Store bars once per content hash (N12) and return the hash."""
        blob = json.dumps(bars, sort_keys=True, default=str).encode("utf-8")
        input_hash = hashlib.sha256(blob).hexdigest()
        self._write(
            "INSERT OR IGNORE INTO backtest_bars_snapshots(input_hash, created_at, bars) VALUES (?,?,?)",
            (input_hash, _now(), _dumps(bars)),
        )
        return input_hash

    def count_backtest_snapshots(self) -> int:
        rows = self._rows("SELECT COUNT(*) AS n FROM backtest_bars_snapshots")
        return int(rows[0]["n"]) if rows else 0

    def get_backtest_bars_snapshot(self, input_hash: str) -> list[dict[str, Any]]:
        rows = self._rows("SELECT bars FROM backtest_bars_snapshots WHERE input_hash = ?", (input_hash,))
        return _loads(rows[0]["bars"]) if rows else []

    def save_backtest_run(self, envelope: dict[str, Any]) -> None:
        """Persist the indexed run envelope; detail remains in kv.

        The envelope references ``input_hash``; bars live once in
        ``backtest_bars_snapshots`` (N12), never inline per run.
        """
        stats = envelope.get("canonical_stats") or {}
        payload = {k: v for k, v in envelope.items() if k != "bars"}
        self._write(
            """INSERT INTO backtest_runs(
                   run_id, strategy, symbol, timeframe, status, unit, input_hash,
                   created_at, closed_trades, win_rate, profit_factor, total_r, payload
               ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(run_id) DO UPDATE SET
                   status=excluded.status, closed_trades=excluded.closed_trades,
                   win_rate=excluded.win_rate, profit_factor=excluded.profit_factor,
                   total_r=excluded.total_r, payload=excluded.payload""",
            (
                str(envelope["run_id"]), str(envelope.get("strategy") or ""),
                str(envelope.get("symbol") or ""),
                str(envelope.get("timeframe") or ""),
                str(envelope.get("status") or "succeeded"),
                str(envelope.get("unit") or "R"),
                envelope.get("input_hash"),
                str(envelope.get("created_at") or _now()),
                stats.get("closed_trades"), stats.get("win_rate"),
                stats.get("profit_factor"), stats.get("total_r"),
                _dumps(payload),
            ),
        )
        self.set_value(f"backtest_run:{envelope['run_id']}", payload)

    def get_backtest_run(self, run_id: str) -> Optional[dict[str, Any]]:
        rows = self._rows("SELECT payload, input_hash FROM backtest_runs WHERE run_id = ?", (run_id,))
        if rows:
            payload = _loads(rows[0]["payload"])
            input_hash = rows[0]["input_hash"] or payload.get("input_hash")
            snapshot_hash = payload.get("data_snapshot") or input_hash
            if snapshot_hash:
                payload["bars"] = self.get_backtest_bars_snapshot(snapshot_hash)
            return payload
        legacy = self.get_value(f"backtest_run:{run_id}")
        if legacy is None:
            return None
        return {**legacy, "bars": legacy.get("input_bars") or [], "legacy": True}

    def list_backtest_runs(self, *, strategy: Optional[str] = None,
                           symbol: Optional[str] = None,
                           timeframe: Optional[str] = None,
                           status: Optional[str] = None,
                           limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        conditions: list[str] = []
        params: list[Any] = []
        for column, value in (("strategy", strategy), ("symbol", symbol),
                              ("timeframe", timeframe), ("status", status)):
            if value:
                conditions.append(f"{column} = ?")
                params.append(value)
        where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
        limit = max(1, int(limit))
        offset = max(0, int(offset))
        rows = self._rows(
            "SELECT payload FROM backtest_runs" + where
            + " ORDER BY created_at DESC, run_id DESC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        )
        return [_loads(row["payload"]) for row in rows]

    def count_backtest_runs(self, *, strategy: Optional[str] = None,
                            symbol: Optional[str] = None,
                            timeframe: Optional[str] = None,
                            status: Optional[str] = None) -> int:
        conditions: list[str] = []
        params: list[Any] = []
        for column, value in (("strategy", strategy), ("symbol", symbol),
                              ("timeframe", timeframe), ("status", status)):
            if value:
                conditions.append(f"{column} = ?")
                params.append(value)
        where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
        rows = self._rows("SELECT COUNT(*) AS n FROM backtest_runs" + where, params)
        return int(rows[0]["n"]) if rows else 0
    def import_legacy_json(self, history_file: Path, trade_history_file: Path) -> dict[str, int]:
        """One-shot import of the legacy JSON files (idempotent by content keys)."""
        imported = {"snapshots": 0, "trades": 0}
        if self.get_value("legacy_import_done"):
            return imported
        try:
            if trade_history_file.exists():
                payload = json.loads(trade_history_file.read_text(encoding="utf-8"))
                trades = payload.get("trades", []) if isinstance(payload, dict) else []
                imported["trades"] = self.upsert_trades([t for t in trades if isinstance(t, dict)])
            if history_file.exists() and self._rows("SELECT COUNT(*) AS n FROM snapshots")[0]["n"] == 0:
                items = json.loads(history_file.read_text(encoding="utf-8"))
                if isinstance(items, list):
                    rows = []
                    for snap in items:
                        if not isinstance(snap, dict):
                            continue
                        account = snap.get("account") or {}
                        symbols = ",".join(sorted({str(p.get("symbol")) for p in snap.get("positions", []) if isinstance(p, dict) and p.get("symbol")}))
                        rows.append((snap.get("timestamp"), account.get("account_key"), snap.get("profit"), snap.get("equity"), snap.get("balance"), symbols, _dumps(snap)))
                    self._write_many("INSERT INTO snapshots(timestamp, account_key, profit, equity, balance, symbols, payload) VALUES (?,?,?,?,?,?,?)", rows)
                    imported["snapshots"] = len(rows)
            self.set_value("legacy_import_done", {"at": _now(), **imported})
            logger.info("Legacy JSON imported into SQLite: %s", imported)
        except (OSError, ValueError) as exc:
            logger.warning("Legacy JSON import skipped: %s", exc)
        return imported

    def export_trades_contract(self, path: Path) -> Path:
        """Write ``trade_history.v1.json`` (§3.2) for the EdgeFinder (optional consumer)."""
        trades = self.list_trades()
        payload = {
            "schema_version": 1,
            "contract": "trade_history",
            "generated_at": _now(),
            "source": "metatrader-dash/ops.sqlite",
            "status": "live" if trades else "empty",
            "count": len(trades),
            "trades": [{k: t.get(k) for k in ("trade_id", "account", "broker_symbol", "canonical_symbol", "direction", "entry_time", "entry_time_utc", "exit_time", "exit_time_utc",
                                              "entry_session", "entry_killzone", "net_profit", "outcome", "volume", "duration_seconds")} for t in trades],
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(payload, ensure_ascii=False, default=str), encoding="utf-8")
        os.replace(temp, path)
        return path


_DEFAULT: Optional[SQLiteStore] = None
_DEFAULT_LOCK = threading.Lock()


def get_store(path: Optional[Path | str] = None) -> SQLiteStore:
    global _DEFAULT
    if path is not None:
        return SQLiteStore(path)
    with _DEFAULT_LOCK:
        if _DEFAULT is None:
            _DEFAULT = SQLiteStore()
        return _DEFAULT
