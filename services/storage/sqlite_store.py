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
import logging
import os
import sqlite3
from contextlib import closing
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Optional

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 2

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
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=10000")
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
        with closing(self._connect()) as conn:
            return list(conn.execute(sql, tuple(params)))

    def health(self) -> dict[str, Any]:
        counts = {}
        for table in ("snapshots", "trades", "zones", "ict_bars", "setups", "alerts", "commands_audit"):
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
                         item.get("source"), _now(), _dumps(item)))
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
        rows = self._rows("SELECT payload FROM ict_bars WHERE symbol = ? AND timeframe = ? ORDER BY timestamp DESC LIMIT ?",
                          (symbol, timeframe.upper(), int(limit)))
        return list(reversed([_loads(row["payload"]) for row in rows if _loads(row["payload"]) is not None]))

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
            "INSERT INTO alerts(alert_key, type, severity, symbol, canonical_symbol, timeframe, zone_id, score, created_at, payload) VALUES (?,?,?,?,?,?,?,?,?,?)",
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

    # -------------------------------------------------------------------- kv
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
