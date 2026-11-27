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
import os
import re
import sqlite3
from contextlib import closing
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Optional

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 9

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
    -- P1-07: alert_key must be unique for idempotent outbox retries.
    DELETE FROM alerts WHERE id NOT IN (SELECT MIN(id) FROM alerts GROUP BY alert_key);
    CREATE UNIQUE INDEX IF NOT EXISTS idx_alerts_key_unique ON alerts(alert_key);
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
}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _loads(value: Any) -> Any:
    try:
        return json.loads(value)
    except (TypeError, ValueError):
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
    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=10.0, check_same_thread=False, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA synchronous=NORMAL")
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
                # executescript manages its own transaction boundaries; every
                # statement is IF NOT EXISTS, so a partial run is safely re-applied.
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

    def _write(self, sql: str, params: Iterable[Any] = ()) -> None:
        for attempt in range(5):
            try:
                with self._lock, closing(self._connect()) as conn:
                    conn.execute(sql, tuple(params))
                return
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
                with self._lock, closing(self._connect()) as conn:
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
        for table in ("snapshots", "trades", "zones", "ict_bars", "setups", "alerts", "commands_audit", "ict_ideas", "ict_ai_reviews", "dst_trades"):
            counts[table] = self._rows(f"SELECT COUNT(*) AS n FROM {table}")[0]["n"]
        return {"path": str(self.path), "schema_version": SCHEMA_VERSION, "journal_mode": "wal", "counts": counts,
                "size_bytes": self.path.stat().st_size if self.path.exists() else 0}

    # ------------------------------------------------------------- snapshots
    def append_snapshot(self, snapshot: dict[str, Any], keep: int = 10000) -> None:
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

    def clear_snapshots(self) -> None:
        """Remove all persisted snapshots so a new operation cycle starts with
        a clean curve. Callers should immediately append a baseline snapshot."""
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
        rows = self._rows(f"SELECT payload FROM snapshots {where} ORDER BY id DESC LIMIT ?", (*params, int(limit)))
        return [_loads(r["payload"]) for r in rows]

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

    def prune_retention(self, days: int = 90) -> dict[str, int]:
        """F5: expurgo das tabelas de maior crescimento (alerts, commands_audit).

        Cutoff em ISO-8601 (comparacao lexicografica valida). Zonas/setups
        expiram por estado no worker, nao por idade — nao sao tocadas aqui.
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
                conn.execute("VACUUM")
            except Exception:
                pass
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
        """Insert or replace ideas; ``created_at`` is kept from the first write."""
        now = _now()
        rows = []
        for idea in ideas:
            if not idea.get("idea_id"):
                continue
            idea = dict(idea)
            # Payload-level final-state protection (readers parse payload).
            try:
                existing = self.get_idea(str(idea["idea_id"]))
            except Exception:
                existing = None
            if existing and existing.get("state") in ("alvo", "stop", "tempo", "expirada", "invalidada", "descartada", "sem_m5"):
                # Keep the FINAL state itself always; outcome/result/resolved
                # only fill gaps (explicit later values still win).
                idea["state"] = existing["state"]
                if existing.get("outcome") is not None and idea.get("outcome") is None:
                    idea["outcome"] = existing.get("outcome")
                if existing.get("result_r") is not None and idea.get("result_r") is None:
                    idea["result_r"] = existing.get("result_r")
                if existing.get("resolved_at") is not None and idea.get("resolved_at") is None:
                    idea["resolved_at"] = existing.get("resolved_at")
            values = [idea.get(column) for column in self._IDEA_COLUMNS]
            values[self._IDEA_COLUMNS.index("tracking")] = 1 if idea.get("tracking") else 0
            score = idea.get("score")
            values[self._IDEA_COLUMNS.index("score")] = int(score) if score is not None else None
            probability = idea.get("probability")
            values[self._IDEA_COLUMNS.index("probability")] = (probability or {}).get("p") if isinstance(probability, dict) else probability
            rows.append((*values, now, now, _dumps(idea)))
        columns = ", ".join(self._IDEA_COLUMNS)
        # Never regress a final state: alvo/stop/tempo/expirada/etc. are sticky.
        _FINAL = "('alvo','stop','tempo','expirada','invalidada','descartada','sem_m5')"
        updates = ", ".join(f"{c}=excluded.{c}" for c in self._IDEA_COLUMNS if c != "idea_id")
        updates = updates.replace("state=excluded.state", f"state=CASE WHEN ict_ideas.state IN {_FINAL} THEN ict_ideas.state ELSE excluded.state END")
        updates = updates.replace("resolved_at=excluded.resolved_at", "resolved_at=CASE WHEN excluded.resolved_at IS NULL AND ict_ideas.resolved_at IS NOT NULL THEN ict_ideas.resolved_at ELSE excluded.resolved_at END")
        self._write_many(
            f"INSERT INTO ict_ideas({columns}, created_at, updated_at, payload) VALUES ({', '.join('?' * (len(self._IDEA_COLUMNS) + 3))}) "
            f"ON CONFLICT(idea_id) DO UPDATE SET {updates}, updated_at=excluded.updated_at, payload=excluded.payload",
            rows,
        )
        return len(rows)

    @staticmethod
    def _idea_row(row: sqlite3.Row) -> dict[str, Any]:
        payload = _loads(row["payload"]) or {}
        payload["created_at"] = row["created_at"]
        payload["updated_at"] = row["updated_at"]
        return payload

    def get_idea(self, idea_id: str) -> Optional[dict[str, Any]]:
        rows = self._rows("SELECT payload, created_at, updated_at FROM ict_ideas WHERE idea_id = ?", (idea_id,))
        return self._idea_row(rows[0]) if rows else None

    def list_ideas(self, source: Optional[str] = "live", states: Optional[Iterable[str]] = None, symbol: Optional[str] = None,
                   timeframe: Optional[str] = None, tracking: Optional[bool] = None, since: Optional[str] = None,
                   until: Optional[str] = None, min_score: int = 0, limit: int = 500, ascending: bool = False,
                   resolved_since: Optional[str] = None) -> list[dict[str, Any]]:
        clauses, params = [], []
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
        if resolved_since:
            clauses.append("resolved_at >= ?"); params.append(resolved_since)
        if min_score:
            clauses.append("score >= ?"); params.append(int(min_score))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        order = "ASC" if ascending else "DESC"
        rows = self._rows(f"SELECT payload, created_at, updated_at FROM ict_ideas {where} ORDER BY detected_at {order}, idea_id LIMIT ?",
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
            "json_extract(payload, '$.limit_trade.rr') AS limit_rr, json_array_length(payload, '$.confluent') AS confluent "
            f"FROM ict_ideas WHERE source IN ({', '.join('?' * len(sources))}) AND (outcome IS NOT NULL OR limit_outcome IS NOT NULL) "
            "ORDER BY detected_at", sources)
        out = []
        for r in rows:
            out.append({"idea_id": r["idea_id"], "source": r["source"], "canonical_symbol": r["canonical_symbol"],
                        "timeframe": r["timeframe"], "direction": r["direction"],
                        "score": r["score"], "detected_at": r["detected_at"], "resolved_at": r["resolved_at"],
                        "outcome": r["outcome"], "result_r": r["result_r"],
                        "limit_outcome": r["limit_outcome"], "limit_r": r["limit_r"], "features": _loads(r["features"]) or {},
                        "trade": {"rr": r["trade_rr"]}, "limit_trade": {"rr": r["limit_rr"]}, "confluent": [None] * int(r["confluent"] or 0)})
        return out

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

    # ------------------------------------------------------------- ai reviews
    _REVIEW_COLUMNS = ("review_id", "idea_id", "prompt_version", "model", "input_hash", "verdict", "conviction",
                       "reasons", "risks", "wait_for", "invalidation", "target", "missing", "summary",
                       "status", "error", "source", "tokens", "latency_ms", "via_fallback")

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
        values = [review.get(column) for column in self._REVIEW_COLUMNS]
        values[self._REVIEW_COLUMNS.index("review_id")] = review_id
        values[self._REVIEW_COLUMNS.index("reasons")] = _dumps(review.get("reasons") or [])
        values[self._REVIEW_COLUMNS.index("risks")] = _dumps(review.get("risks") or [])
        values[self._REVIEW_COLUMNS.index("missing")] = _dumps(review.get("missing") or [])
        self._write_many(
            f"INSERT OR REPLACE INTO ict_ai_reviews({', '.join(self._REVIEW_COLUMNS)}, created_at) "
            f"VALUES ({', '.join('?' * (len(self._REVIEW_COLUMNS) + 1))})",
            [(*values, _now())],
        )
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
        }

    def latest_ai_reviews(self, limit: int = 500, since: Optional[str] = None, status: Optional[str] = None) -> list[dict[str, Any]]:
        """Newest reviews; joined with ideas by the API, not here. P2-04: status filtered before LIMIT."""
        where, params = [], []
        if since:
            where.append("created_at >= ?")
            params.append(since)
        if status:
            where.append("status = ?")
            params.append(status)
        sql = f"SELECT * FROM ict_ai_reviews {'WHERE ' + ' AND '.join(where) if where else ''} ORDER BY created_at DESC, review_id LIMIT ?"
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

    def retire_ai_review_models(self, models: Iterable[str], *, normalize_verdicts: bool = True) -> dict[str, int]:
        """Delete rows only for an explicit non-empty list of retired arms.

        Race data is operational evidence, so cleanup is an opt-in maintenance
        task rather than an automatic migration. ``guardar`` was a short-lived
        Drex spelling and is normalized without deleting its valid decisions.
        """
        names = sorted({str(name).strip() for name in models if str(name).strip()})
        if not names:
            raise ValueError("at least one explicit retired model is required")
        with self._lock, closing(self._connect()) as conn:
            normalized = 0
            if normalize_verdicts:
                cur = conn.execute("UPDATE ict_ai_reviews SET verdict = 'aguardar' WHERE verdict = 'guardar'")
                normalized = int(cur.rowcount or 0)
            marks = ", ".join("?" * len(names))
            cur = conn.execute(f"DELETE FROM ict_ai_reviews WHERE model IN ({marks})", names)
            deleted = int(cur.rowcount or 0)
        return {"deleted": deleted, "normalized_guardar": normalized}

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

    def ai_reviews_for_training(self, limit: int = 2000) -> list[dict[str, Any]]:
        """Valid reviews joined with the idea outcome, for the shadow comparison (§3.5)."""
        rows = self._rows(
            "SELECT r.idea_id, r.verdict, r.conviction, r.created_at, r.model, r.prompt_version, "
            "i.outcome, i.result_r, i.limit_outcome, i.limit_r, i.resolved_at "
            "FROM ict_ai_reviews r LEFT JOIN ict_ideas i ON i.idea_id = r.idea_id "
            "WHERE r.status = 'valid' ORDER BY r.created_at DESC LIMIT ?", (int(limit),))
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
        self._write(
            "INSERT OR IGNORE INTO alerts(alert_key, type, severity, symbol, canonical_symbol, timeframe, zone_id, score, created_at, payload) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (key, alert.get("type"), alert.get("severity"), alert.get("symbol"), alert.get("canonical_symbol"), alert.get("timeframe"), alert.get("zone_id"),
             int(alert.get("score") or 0), created, _dumps(alert)),
        )
        return True

    def list_alerts(self, since: Optional[str] = None, limit: int = 200, symbol: Optional[str] = None, alert_type: Optional[str] = None, min_score: int = 0) -> list[dict[str, Any]]:
        clauses, params = [], []
        if since:
            clauses.append("created_at > ?"); params.append(since)
        if symbol:
            clauses.append("(symbol = ? OR canonical_symbol = ?)"); params.extend([symbol, symbol.upper()])
        if alert_type:
            clauses.append("type = ?"); params.append(alert_type)
        if min_score:
            clauses.append("score >= ?"); params.append(int(min_score))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._rows(f"SELECT id, payload FROM alerts {where} ORDER BY id DESC LIMIT ?", (*params, int(limit)))
        out = []
        for r in rows:
            payload = _loads(r["payload"]) or {}
            payload["id"] = r["id"]
            out.append(payload)
        return out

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
        """Atomically: upsert da ideia + insert do alerta + insert do outbox.

        Na falha (ex.: disco/lock), nada é persistido — o chamador NÃO deve
        disparar o push externo. `idea`/`alert`/`outbox` são os payloads já
        montados pelo chamador; o outbox é ignorado quando ausente.
        """
        if not idea.get("idea_id"):
            return False
        now = _now()
        values = [idea.get(column) for column in self._IDEA_COLUMNS]
        values[self._IDEA_COLUMNS.index("tracking")] = 1 if idea.get("tracking") else 0
        score = idea.get("score")
        values[self._IDEA_COLUMNS.index("score")] = int(score) if score is not None else None
        probability = idea.get("probability")
        values[self._IDEA_COLUMNS.index("probability")] = (probability or {}).get("p") if isinstance(probability, dict) else probability
        columns = ", ".join(self._IDEA_COLUMNS)
        updates = ", ".join(f"{c}=excluded.{c}" for c in self._IDEA_COLUMNS if c != "idea_id")
        _FINAL_C = "('alvo','stop','tempo','expirada','invalidada','descartada','sem_m5')"
        updates = updates.replace("state=excluded.state", f"state=CASE WHEN ict_ideas.state IN {_FINAL_C} THEN ict_ideas.state ELSE excluded.state END")
        updates = updates.replace("resolved_at=excluded.resolved_at", "resolved_at=CASE WHEN excluded.resolved_at IS NULL AND ict_ideas.resolved_at IS NOT NULL THEN ict_ideas.resolved_at ELSE excluded.resolved_at END")
        for attempt in range(5):
            try:
                with self._lock, closing(self._connect()) as conn:
                    conn.execute("BEGIN IMMEDIATE")
                    try:
                        conn.execute(
                            f"INSERT INTO ict_ideas({columns}, created_at, updated_at, payload) VALUES ({', '.join('?' * (len(self._IDEA_COLUMNS) + 3))}) "
                            f"ON CONFLICT(idea_id) DO UPDATE SET {updates}, updated_at=excluded.updated_at, payload=excluded.payload",
                            (*values, now, now, _dumps(idea)),
                        )
                        if alert is not None:
                            alert = {**alert, "created_at": alert.get("created_at") or now}
                            conn.execute(
                                "INSERT OR IGNORE INTO alerts(alert_key, type, severity, symbol, canonical_symbol, timeframe, zone_id, score, created_at, payload) VALUES (?,?,?,?,?,?,?,?,?,?)",
                                (str(alert.get("alert_key") or ""), alert.get("type"), alert.get("severity"), alert.get("symbol"),
                                 alert.get("canonical_symbol"), alert.get("timeframe"), alert.get("zone_id"),
                                 int(alert.get("score") or 0), alert["created_at"], _dumps(alert)),
                            )
                        if outbox is not None:
                            conn.execute(
                                "INSERT OR IGNORE INTO ict_outbox(id, idea_id, transition_key, state, mode, status, pushed, created_at, updated_at, payload) "
                                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                                (str(outbox.get("id") or ""), idea.get("idea_id"), str(outbox.get("transition_key") or ""),
                                 str(outbox.get("state") or ""), str(outbox.get("mode") or "live"),
                                 str(outbox.get("status") or "pending"), outbox.get("pushed"), now, now, _dumps(outbox)),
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

    def commit_idea_batch(self, idea: dict[str, Any], pairs: list[tuple[dict[str, Any], dict[str, Any]]]) -> bool:
        """Atomically: upsert da ideia + N alertas + N outboxes (P0-01).

        Toda a transicao deve durar ou nada dura: nunca persistir eventos
        sem os alertas/outboxes correspondentes.
        """
        if not idea.get("idea_id"):
            return False
        now = _now()
        values = [idea.get(column) for column in self._IDEA_COLUMNS]
        values[self._IDEA_COLUMNS.index("tracking")] = 1 if idea.get("tracking") else 0
        score = idea.get("score")
        values[self._IDEA_COLUMNS.index("score")] = int(score) if score is not None else None
        probability = idea.get("probability")
        values[self._IDEA_COLUMNS.index("probability")] = (probability or {}).get("p") if isinstance(probability, dict) else probability
        columns = ", ".join(self._IDEA_COLUMNS)
        updates = ", ".join(f"{c}=excluded.{c}" for c in self._IDEA_COLUMNS if c != "idea_id")
        _FINAL_C = "('alvo','stop','tempo','expirada','invalidada','descartada','sem_m5')"
        updates = updates.replace("state=excluded.state", f"state=CASE WHEN ict_ideas.state IN {_FINAL_C} THEN ict_ideas.state ELSE excluded.state END")
        updates = updates.replace("resolved_at=excluded.resolved_at", "resolved_at=CASE WHEN excluded.resolved_at IS NULL AND ict_ideas.resolved_at IS NOT NULL THEN ict_ideas.resolved_at ELSE excluded.resolved_at END")
        for attempt in range(5):
            try:
                with self._lock, closing(self._connect()) as conn:
                    conn.execute("BEGIN IMMEDIATE")
                    try:
                        conn.execute(
                            f"INSERT INTO ict_ideas({columns}, created_at, updated_at, payload) VALUES ({', '.join('?' * (len(self._IDEA_COLUMNS) + 3))}) "
                            f"ON CONFLICT(idea_id) DO UPDATE SET {updates}, updated_at=excluded.updated_at, payload=excluded.payload",
                            (*values, now, now, _dumps(idea)),
                        )
                        for alert, outbox in pairs:
                            if alert is not None:
                                alert = {**alert, "created_at": alert.get("created_at") or now}
                                conn.execute(
                                    "INSERT OR IGNORE INTO alerts(alert_key, type, severity, symbol, canonical_symbol, timeframe, zone_id, score, created_at, payload) VALUES (?,?,?,?,?,?,?,?,?,?)",
                                    (str(alert.get("alert_key") or ""), alert.get("type"), alert.get("severity"), alert.get("symbol"),
                                     alert.get("canonical_symbol"), alert.get("timeframe"), alert.get("zone_id"),
                                     int(alert.get("score") or 0), alert["created_at"], _dumps(alert)),
                                )
                            if outbox is not None:
                                conn.execute(
                                    "INSERT OR IGNORE INTO ict_outbox(id, idea_id, transition_key, state, mode, status, pushed, created_at, updated_at, payload) "
                                    "VALUES (?,?,?,?,?,?,?,?,?,?)",
                                    (str(outbox.get("id") or ""), idea.get("idea_id"), str(outbox.get("transition_key") or ""),
                                     str(outbox.get("state") or ""), str(outbox.get("mode") or "live"),
                                     str(outbox.get("status") or "pending"), outbox.get("pushed"), now, now, _dumps(outbox)),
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

    def update_outbox(self, idea_id: str, transition_key: str, status: str, pushed: Optional[bool] = None) -> None:
        rows = self._rows("SELECT payload, status, pushed FROM ict_outbox WHERE idea_id=? AND transition_key=?", (idea_id, transition_key))
        payload = (_loads(rows[0]["payload"]) or {}) if rows else {}
        # Preserve explicitly: omitted pushed must not nullify a delivered mark.
        effective_pushed = pushed if pushed is not None else (payload.get("pushed") if isinstance(payload.get("pushed"), bool) else (bool(rows[0]["pushed"]) if rows and rows[0]["pushed"] is not None else None))
        payload.update({"status": status, "pushed": effective_pushed})
        self._write("UPDATE ict_outbox SET status=?, pushed=?, updated_at=?, payload=? WHERE idea_id=? AND transition_key=?",
                    (status, None if effective_pushed is None else (1 if effective_pushed else 0), _now(), _dumps(payload), idea_id, transition_key))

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

    # ---------------------------------------------------------------- import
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
                    for snap in items[-10000:]:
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
