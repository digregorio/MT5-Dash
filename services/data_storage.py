import hashlib
import json
import os
import sqlite3
import time
import uuid
import shutil
from datetime import datetime
from typing import List, Dict, Any, Optional
from pathlib import Path
from contextlib import contextmanager
import logging

logger = logging.getLogger(__name__)

# Use absolute path relative to this file's location to avoid CWD issues
_PROJECT_ROOT = Path(__file__).parent.parent.resolve()
DATA_DIR = _PROJECT_ROOT / "data"
HISTORY_FILE = DATA_DIR / "trading_history.json"
ALERTS_FILE = DATA_DIR / "alerts_config.json"
PROFIT_TRACKING_FILE = DATA_DIR / "profit_tracking.json"
ACCOUNT_RECORDS_FILE = DATA_DIR / "account_records.json"
ALERT_HISTORY_FILE = DATA_DIR / "alert_history.json"
WATCHLIST_FILE = DATA_DIR / "watchlist.json"
PRICE_ALERTS_FILE = DATA_DIR / "price_alerts.json"
SMART_MONEY_CONFIG_FILE = DATA_DIR / "smart_money_config.json"
SMART_MONEY_SIGNALS_FILE = DATA_DIR / "smart_money_signals.json"
TRADE_JOURNAL_FILE = DATA_DIR / "trade_journal.json"
TRADE_HISTORY_FILE = DATA_DIR / "trade_history.json"
TRADE_HISTORY_SYNC_FILE = DATA_DIR / "trade_history_sync.json"
OPERATION_CYCLE_FILE = DATA_DIR / "operation_cycle.json"
WITHDRAWAL_REMINDER_FILE = DATA_DIR / "withdrawal_reminder.json"

class FileLock:
    """Cross-platform File Locking using atomic file creation
    
    Features stale lock detection - if a lock file is older than STALE_THRESHOLD
    seconds, it's assumed to be from a crashed process and is removed.
    """
    # A legitimate JSON write may include fsync and serialization of a large
    # journal. Never steal a lock after only a few seconds.
    STALE_THRESHOLD = 60.0
    
    def __init__(self, lock_file: Path, timeout: float = 1.0, check_interval: float = 0.05):
        self.lock_file = str(lock_file) + ".lock"
        self.timeout = timeout
        self.check_interval = check_interval
        self._is_locked = False
        
    def _is_lock_stale(self) -> bool:
        """Check if existing lock file is stale (from crashed process)."""
        try:
            if os.path.exists(self.lock_file):
                lock_age = time.time() - os.path.getmtime(self.lock_file)
                return lock_age > self.STALE_THRESHOLD
        except (OSError, IOError):
            # File system errors while checking stale lock
            pass
        return False
    
    def _force_remove_stale_lock(self) -> bool:
        """Attempt to remove a stale lock file."""
        try:
            if os.path.exists(self.lock_file):
                os.remove(self.lock_file)
                logger.warning(f"Removed stale lock file: {self.lock_file}")
                return True
        except Exception as e:
            logger.error(f"Failed to remove stale lock: {e}")
        return False
        
    def acquire(self):
        import errno
        start_time = time.time()
        while True:
            try:
                # Atomic creation of lock file (fails if exists)
                fd = os.open(self.lock_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.close(fd)
                self._is_locked = True
                return True
            except FileExistsError:
                pass  # handled below as contention
            except OSError as exc:
                # Windows raises PermissionError (EACCES) instead of
                # FileExistsError when another process holds the lock file
                # open (or an AV scan has it). Treat as contention, not fatal.
                if exc.errno not in (errno.EACCES,):
                    logger.error(f"Error acquiring lock: {exc}")
                    raise
            except Exception as e:
                logger.error(f"Error acquiring lock: {e}")
                raise
            # Lock exists - check if it's stale
            if self._is_lock_stale():
                self._force_remove_stale_lock()
                continue  # Try again

            # Lock is fresh, wait
            if time.time() - start_time > self.timeout:
                logger.warning(f"Timeout acquiring lock for {self.lock_file}")
                raise TimeoutError(f"Could not acquire lock for {self.lock_file}")

            time.sleep(self.check_interval)

    def release(self):
        if self._is_locked:
            try:
                if os.path.exists(self.lock_file):
                    os.remove(self.lock_file)
                self._is_locked = False
            except Exception as e:
                logger.error(f"Error releasing lock: {e}")

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.release()

class DataStorage:
    """Manages persistent data storage with Atomic Writes and Locking"""
    
    def __init__(self):
        # Ensure data directory exists
        DATA_DIR.mkdir(exist_ok=True)
        # In-memory ring of recent trade snapshots so the operational snapshot
        # never re-reads the whole history file every poll cycle.
        from collections import deque
        self._recent_trade_snapshots = deque(maxlen=30)
        # High-frequency data (snapshots, historical trades) lives in SQLite WAL;
        # small configuration files stay in JSON. Legacy JSON is imported once.
        self._sql = None

    @property
    def sql(self):
        if self._sql is None:
            from services.storage.sqlite_store import get_store
            self._sql = get_store()
            try:
                self._sql.import_legacy_json(HISTORY_FILE, TRADE_HISTORY_FILE)
            except Exception as exc:  # noqa: BLE001 - import is best effort, never blocks startup
                logger.warning(f"Legacy import failed: {exc}")
            try:
                self._replay_snapshot_spool()
            except Exception as exc:  # noqa: BLE001 - replay retries on next save
                logger.warning(f"Snapshot spool replay on startup failed: {exc}")
        return self._sql
    
    # --- Internal Raw IO (No Locking) ---
    def _read_json_raw(self, filepath: Path, default: Any = None) -> Any:
        try:
            if filepath.exists():
                if filepath.stat().st_size == 0:
                    return default
                with open(filepath, 'r', encoding='utf-8') as f:
                    return json.load(f)
            return default
        except (json.JSONDecodeError, OSError, IOError) as e:
            logger.error(f"Corrupted or unreadable {filepath}: {e} — returning default", exc_info=True)
            return default
        except Exception as e:
            logger.error(f"Unexpected error reading {filepath}: {e}", exc_info=True)
            return default
            
    def _write_json_raw(self, filepath: Path, data: Any):
        # Atomic Write Pattern (Write -> Sync -> Rename)
        try:
            tmp_path = f"{filepath}.{uuid.uuid4()}.tmp"
            with open(tmp_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=2, ensure_ascii=False, default=str)
                f.flush()
                os.fsync(f.fileno())
            
            if os.path.exists(filepath):
                retries = 3
                for i in range(retries):
                    try:
                        os.replace(tmp_path, filepath)
                        break
                    except OSError:
                        if i == retries - 1: raise
                        time.sleep(0.1)
            else:
                os.rename(tmp_path, filepath)
        except (json.JSONDecodeError, OSError, IOError) as e:
            logger.error(f"Error writing raw {filepath}: {e}")
            if 'tmp_path' in locals() and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            raise


    # --- Public Locking Methods ---
    def _load_json(self, filepath: Path, default: Any = None) -> Any:
        """Load JSON file with locking"""
        if default is None: default = []
        try:
            with FileLock(filepath, timeout=1.0):
                return self._read_json_raw(filepath, default)
        except Exception as e:
            logger.error(f"Error loading {filepath}: {e}")
            return default
    
    def _save_json(self, filepath: Path, data: Any):
        """Save JSON file with locking"""
        try:
            with FileLock(filepath, timeout=1.0):
                self._write_json_raw(filepath, data)
        except Exception as e:
            logger.error(f"Error saving {filepath}: {e}")
            raise

    def _update_json_transaction(self, filepath: Path, update_func, default: Any = None):
        """Atomic Read-Modify-Write Transaction"""
        if default is None: default = []
        try:
            with FileLock(filepath, timeout=1.0):
                data = self._read_json_raw(filepath, default)
                # Apply update
                # update_func should modify data in-place or return new data
                result = update_func(data)
                
                # Use returned data if provided, else assume in-place modification
                new_data = result if result is not None else data
                
                self._write_json_raw(filepath, new_data)
                return new_data
        except Exception as e:
            logger.error(f"Error during transaction on {filepath}: {e}")
            raise e

    # --- Generic Atomic Helpers ---
    def _atomic_list_append(self, filepath: Path, item: Any, limit: Optional[int] = None, 
                          default: Optional[List] = None):
        """Atomically append item to a list in a JSON file"""
        def update(data):
            if not isinstance(data, list): data = []
            data.append(item)
            if limit and len(data) > limit:
                data = data[-limit:]
            return data
        return self._update_json_transaction(filepath, update, default=default or [])

    def _atomic_list_remove(self, filepath: Path, predicate_func, default: Optional[List] = None):
        """Atomically remove items from a list matching a predicate"""
        def update(data):
            if not isinstance(data, list): return []
            return [x for x in data if not predicate_func(x)]
        return self._update_json_transaction(filepath, update, default=default or [])

    def _atomic_dict_update(self, filepath: Path, updates: Dict, default: Optional[Dict] = None):
        """Atomically update a dictionary JSON file"""
        def update(data):
            if not isinstance(data, dict): data = {}
            data.update(updates)
            return data
        return self._update_json_transaction(filepath, update, default=default or {})

    def _atomic_dict_list_append(self, filepath: Path, list_key: str, item: Any, default: Optional[Dict] = None):
        """Atomically append to a list nested inside a dictionary"""
        def update(data):
            if not isinstance(data, dict): data = {}
            if list_key not in data: data[list_key] = []
            data[list_key].append(item)
            return data
        return self._update_json_transaction(filepath, update, default=default or {})

    def _atomic_dict_list_remove(self, filepath: Path, list_key: str, id_key: str, id_value: Any, default: Optional[Dict] = None):
        """Atomically remove from a list nested inside a dictionary"""
        def update(data):
            if not isinstance(data, dict) or list_key not in data: return data
            data[list_key] = [x for x in data[list_key] if x.get(id_key) != id_value]
            return data
        return self._update_json_transaction(filepath, update, default=default or {})
    
    def _atomic_dict_list_update_item(self, filepath: Path, list_key: str, id_key: str, id_value: Any, updates: Dict, default: Optional[Dict] = None):
        """Atomically update an item in a list nested inside a dictionary"""
        def update(data):
            if not isinstance(data, dict) or list_key not in data: return data
            for item in data[list_key]:
                if item.get(id_key) == id_value:
                    item.update(updates)
                    break
            return data
        return self._update_json_transaction(filepath, update, default=default or {})

    def _atomic_list_update_item(self, filepath: Path, id_key: str, id_value: Any, updates: Dict, default: Optional[List] = None):
        """Atomically update an item in a top-level list"""
        def update(data):
            if not isinstance(data, list): return []
            for item in data:
                if item.get(id_key) == id_value:
                    item.update(updates)
                    break
            return data
        return self._update_json_transaction(filepath, update, default=default or [])

    # Trading History Management
    def save_trade_snapshot(self, account_info: Dict, positions: List[Dict], profit: float):
        """Save a snapshot of current trading state"""
        snapshot = {
            'timestamp': self._unique_snapshot_timestamp(),
            'account': account_info,
            'positions': positions,
            'profit': profit,
            'equity': account_info.get('equity', 0),
            'balance': account_info.get('balance', 0),
        }
        
        self._recent_trade_snapshots.append(snapshot)
        # Replay any spooled snapshots from earlier DB write failures first,
        # so the durable order stays append-only and nothing is lost.
        try:
            self._replay_snapshot_spool()
        except Exception as exc:  # noqa: BLE001 - replay retries next save
            logger.warning(f"Snapshot spool replay failed: {exc}")
        # Append-only insert (no read-modify-write of a 10k-item JSON file).
        # keep=0: zero-loss history — never trim snapshots (operator R1).
        try:
            self.sql.append_snapshot(snapshot, keep=0)
        except sqlite3.DatabaseError as exc:
            # Any DB-level failure (locked, malformed, I/O): spool durably
            # instead of losing the snapshot or breaking the poll loop.
            logger.error(f"Snapshot DB write failed ({exc}); spooling for replay")
            self._spool_snapshot(snapshot)
        return snapshot

    # --- Durable snapshot spool (zero-loss writes, Phase 3 / spec 6.6) ---
    def _snapshot_spool_dir(self) -> Path:
        return Path(getattr(self, "spool_dir", None) or (DATA_DIR / "spool"))

    def _spool_snapshot(self, snapshot: Dict[str, Any]) -> None:
        from services.storage.sqlite_store import _dumps

        # Store the canonical _dumps form (parsed back to plain JSON types):
        # datetimes/numpy scalars round-trip exactly as a normal DB write
        # would store them, instead of lossy default=str conversions.
        payload_text = _dumps(snapshot)
        sha = hashlib.sha256(payload_text.encode("utf-8")).hexdigest()
        day = str(snapshot.get("timestamp") or datetime.now().isoformat())[:10]
        spool_dir = self._snapshot_spool_dir()
        spool_dir.mkdir(parents=True, exist_ok=True)
        path = spool_dir / f"snapshots-{day}.jsonl"
        entry = {
            "v": 1, "timestamp": snapshot.get("timestamp"), "sha256": sha,
            "snapshot": json.loads(payload_text),
        }
        line = json.dumps(entry, ensure_ascii=False)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
            fh.flush()
            os.fsync(fh.fileno())

    def _replay_snapshot_spool(self) -> int:
        """Insert spooled snapshots not yet in the DB; move finished files
        to spool/done/. Idempotent by (timestamp, canonical payload hash).

        Rate-limited to one attempt per 60 s so a locked DB cannot stall
        every save. Corrupt/torn lines are quarantined to spool/corrupt/
        and never block later valid lines in the same file; a DB lock
        aborts the file untouched for the next attempt window.
        Returns the number of rows inserted."""
        now_mono = time.monotonic()
        # None sentinel: time.monotonic() is machine uptime, so a 0.0 default
        # would skip the first replay for 60 s right after boot.
        last_replay = getattr(self, "_spool_last_replay_at", None)
        if last_replay is not None and now_mono - last_replay < 60:
            return 0
        self._spool_last_replay_at = now_mono
        spool_dir = self._snapshot_spool_dir()
        if not spool_dir.exists() or self._sql is None:
            return 0
        from services.storage.sqlite_store import _dumps, _loads

        def canonical_sha(snap: Any) -> str:
            return hashlib.sha256(_dumps(snap).encode("utf-8")).hexdigest()

        inserted = 0
        for path in sorted(spool_dir.glob("snapshots-*.jsonl")):
            bad_lines: list[str] = []
            entries: list[tuple[int, str, dict]] = []
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if not line.strip():
                    continue
                try:
                    entry = json.loads(line)
                except ValueError as exc:
                    logger.error(f"Snapshot spool {path.name}:{lineno} corrupt ({exc}); quarantining")
                    bad_lines.append(line)
                    continue
                entries.append((lineno, line, entry))
            # One BEGIN IMMEDIATE transaction per file: the check-then-insert
            # sequence is atomic against concurrent writers/replays (a second
            # replayer blocks on busy_timeout, then sees the committed rows).
            aborted = False
            conn = self._sql._connect(write=True)
            try:
                conn.execute("BEGIN IMMEDIATE")
                for lineno, line, entry in entries:
                    try:
                        snap = entry.get("snapshot") or {}
                        wanted = canonical_sha(snap)
                        if entry.get("sha256") and entry["sha256"] != wanted:
                            logger.error(f"Snapshot spool {path.name}:{lineno} sha mismatch; quarantining")
                            bad_lines.append(line)
                            continue
                        rows = conn.execute(
                            "SELECT payload FROM snapshots WHERE timestamp = ?",
                            (entry.get("timestamp"),),
                        ).fetchall()
                        existing = set()
                        for r in rows:
                            loaded = _loads(r["payload"])
                            if loaded is not None:
                                existing.add(canonical_sha(loaded))
                        if wanted not in existing:
                            account = snap.get("account") or {}
                            symbols = ",".join(sorted({
                                str(p.get("symbol")) for p in snap.get("positions", [])
                                if isinstance(p, dict) and p.get("symbol")
                            }))
                            conn.execute(
                                "INSERT INTO snapshots(timestamp, account_key, profit, equity, balance, symbols, payload) VALUES (?,?,?,?,?,?,?)",
                                (snap.get("timestamp"), account.get("account_key"), snap.get("profit"),
                                 snap.get("equity"), snap.get("balance"), symbols, _dumps(snap)),
                            )
                            inserted += 1
                    except sqlite3.DatabaseError:
                        raise  # DB-level failure: abort whole file (outer handler), never quarantine
                    except Exception as exc:  # noqa: BLE001 - quarantine this line only
                        logger.error(f"Snapshot spool {path.name}:{lineno} failed ({exc}); quarantining")
                        bad_lines.append(line)
                        continue
                conn.execute("COMMIT")
            except sqlite3.DatabaseError as exc:
                logger.error(f"Snapshot spool replay hit DB failure on {path.name}: {exc}; retry next window")
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                aborted = True
            finally:
                conn.close()
            if aborted:
                continue
            if bad_lines:
                corrupt_dir = spool_dir / "corrupt"
                corrupt_dir.mkdir(parents=True, exist_ok=True)
                with open(corrupt_dir / (path.name + ".bad"), "a", encoding="utf-8") as fh:
                    fh.write("\n".join(bad_lines) + "\n")
            done_dir = spool_dir / "done"
            done_dir.mkdir(parents=True, exist_ok=True)
            try:
                os.replace(path, done_dir / path.name)
            except FileNotFoundError:
                pass  # a concurrent replayer already moved it
        return inserted

    def _unique_snapshot_timestamp(self) -> str:
        """Return a monotonic, ISO-parseable timestamp.

        Windows ``datetime.now()`` has ~15ms clock resolution, so two snapshots
        written in the same tick would share a timestamp and break ordering.
        The previous timestamp is bumped by 1 microsecond when the clock has
        not advanced, keeping the value valid ISO (parseable by the UI).
        """
        from datetime import timedelta as _timedelta
        if not hasattr(self, '_snapshot_ts_last'):
            self._snapshot_ts_last = ""
        ts = datetime.now().isoformat(timespec='microseconds')
        if self._snapshot_ts_last and ts <= self._snapshot_ts_last:
            bumped = datetime.fromisoformat(self._snapshot_ts_last) + _timedelta(microseconds=1)
            ts = bumped.isoformat(timespec='microseconds')
        self._snapshot_ts_last = ts
        return ts

    def get_recent_trade_snapshots(self, limit: int = 15) -> List[Dict]:
        """Return the most recent trade snapshots from memory (no disk read)."""
        items = list(self._recent_trade_snapshots)
        items.reverse()
        return items[:limit]
    
    def get_trade_history(self, 
                         start_date: Optional[str] = None,
                         end_date: Optional[str] = None,
                         symbol: Optional[str] = None,
                         limit: int = 1000) -> List[Dict]:
        """Get trading history with filters (newest first)"""
        return self.sql.list_snapshots(limit=limit, start=start_date, end=end_date, symbol=symbol)
    
    # Persistent Trade Journal
    def save_trade_journal(self, data: Dict[str, Any]) -> None:
        """Atomically persist the complete per-ticket trade diary."""
        self._save_json(TRADE_JOURNAL_FILE, data)

    def load_trade_journal(self) -> Dict[str, Any]:
        """Load the trade diary, returning an empty schema for first use."""
        return self._load_json(
            TRADE_JOURNAL_FILE,
            {'schema_version': 1, 'updated_at': None, 'trades': []},
        )

    def get_trade_journal(self, limit: int = 50, status: Optional[str] = None, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        """Read journal entries for API/reporting consumers."""
        payload = self.load_trade_journal()
        trades = payload.get('trades', []) if isinstance(payload, dict) else []
        if status and status.lower() != 'all':
            trades = [item for item in trades if item.get('status') == status.lower()]
        if symbol:
            trades = [item for item in trades if str(item.get('symbol', '')).upper() == symbol.upper()]
        trades.sort(key=lambda item: item.get('exit', {}).get('time') or item.get('updated_at') or item.get('created_at') or '', reverse=True)
        return trades[:max(1, min(int(limit), 200))]

    def get_daily_summary(self, date: Optional[str] = None) -> Dict:
        if not date: date = datetime.now().strftime("%Y-%m-%d")
        # Snapshots live in SQLite now (newest first); restore chronological order for the day.
        # Column-only curve read: the summary needs profit/equity counts only,
        # never the full payloads (which embed position rows).
        day_history = list(reversed(self.sql.list_curve(limit=20000, start=f"{date}T00:00:00", end=f"{date}T23:59:59.999999")))
        if not day_history: return {}
        profits = [(h.get('profit') if h.get('profit') is not None else 0) for h in day_history]
        equities = [(h.get('equity') if h.get('equity') is not None else 0) for h in day_history]
        return {
            'date': date,
            'snapshots_count': len(day_history),
            'max_profit': max(profits) if profits else 0,
            'min_profit': min(profits) if profits else 0,
            'final_profit': profits[-1] if profits else 0,
            'max_equity': max(equities) if equities else 0,
            'min_equity': min(equities) if equities else 0,
        }
    
    # Alerts Configuration Management
    def load_alerts_config(self) -> Dict:
        default = {
            'financial_alerts': [],
            'alert_settings': {'margin_threshold': 200.0},
            # Lembrete de saque: o critério é o lucro da OPERAÇÃO encerrada
            # (equity flat − equity no início da operação), nunca o P/L do dia.
            'withdrawal_reminder': {'enabled': True, 'min_profit': 25.0},
            'sound_settings': {
                'profit_threshold': {'enabled': True, 'frequency': 1000, 'duration': 500},
                'loss_threshold': {'enabled': True, 'frequency': 500, 'duration': 1000},
                'margin_warning': {'enabled': True, 'frequency': 2000, 'duration': 1000},
                'negative_margin': {'enabled': True, 'frequency': 3000, 'duration': 1000},
                'margin_recovered': {'enabled': True, 'frequency': 1200, 'duration': 500},
                'new_position': {'enabled': True, 'frequency': 800, 'duration': 300},
                'new_max_profit': {'enabled': True},
                'new_min_profit': {'enabled': True},
                'profit_cross_zero_up': {'enabled': True},
                'profit_cross_zero_down': {'enabled': True},
                'tp_hit': {'enabled': True},
                'sl_hit': {'enabled': True},
                'all_positions_closed_profit': {'enabled': True},
                'all_positions_closed_loss': {'enabled': True},
                'withdrawal_reminder': {'enabled': True},
            },
        }
        config = self._load_json(ALERTS_FILE, default)
        if not isinstance(config, dict):
            config = dict(default)
        # Lightweight schema normalization keeps legacy files readable while
        # making the persisted contract explicit for future migrations.
        config.setdefault("schema_version", 1)
        config.setdefault("financial_alerts", [])
        config.setdefault("alert_settings", {})
        # Lembrete de saque: merge dos defaults para que um arquivo legado
        # ganhe as chaves novas sem perder o que o operador já configurou.
        reminder = config.get("withdrawal_reminder")
        if not isinstance(reminder, dict):
            reminder = {}
            config["withdrawal_reminder"] = reminder
        for key, value in default["withdrawal_reminder"].items():
            reminder.setdefault(key, value)
        sound_settings = config.get("sound_settings")
        if not isinstance(sound_settings, dict):
            sound_settings = {}
            config["sound_settings"] = sound_settings

        # Migrate old aliases before pruning retired channels. Existing values
        # win over aliases; aliases only fill a missing canonical key.
        for legacy, canonical in (
            ("max_profit", "new_max_profit"),
            ("min_profit", "new_min_profit"),
            ("zero_cross_up", "profit_cross_zero_up"),
            ("zero_cross_down", "profit_cross_zero_down"),
        ):
            if legacy in sound_settings:
                value = sound_settings.pop(legacy)
                if canonical not in sound_settings:
                    sound_settings[canonical] = value

        # Retired sound channels: they no longer have a code path, so keeping
        # their keys only confuses API/UI consumers.
        for retired in (
            "price_alert",
            "indicator_critical",
            "indicator_warning",
            "indicator_info",
            "economic_urgent",
            "economic_info",
            "smart_money_signal",
            "profit_cross_0",
            "all_positions_closed",
        ):
            sound_settings.pop(retired, None)

        # Merge new defaults into legacy files so every active sound type is
        # visible/editable without overwriting the operator's existing values.
        for alert_type, settings in default["sound_settings"].items():
            if not isinstance(sound_settings.get(alert_type), dict):
                sound_settings[alert_type] = dict(settings)
        return config
    
    def save_alerts_config(self, config: Dict):
        if not isinstance(config, dict):
            raise ValueError("alerts config must be an object")
        config = dict(config)
        config.setdefault("schema_version", 1)
        self._save_json(ALERTS_FILE, config)

    # Withdrawal reminder runtime state. Persisted separately from the config
    # so a worker restart inside the 1h window does not lose a pending reminder
    # (and does not lose the equity anchor of an operation still open).
    @staticmethod
    def _withdrawal_state_default() -> Dict:
        return {
            "operation_start_equity": None,
            "scheduled_at": None,
            "fired_count": 0,
            "operation_profit": 0.0,
            "start_equity": None,
            "last_alert_at": None,
        }

    def load_withdrawal_state(self) -> Dict:
        default = self._withdrawal_state_default()
        state = self._load_json(WITHDRAWAL_REMINDER_FILE, default)
        if not isinstance(state, dict):
            return dict(default)
        merged = dict(default)
        merged.update({key: state[key] for key in default if key in state})
        return merged

    def save_withdrawal_state(self, state: Dict):
        if not isinstance(state, dict):
            raise ValueError("withdrawal state must be an object")
        self._save_json(WITHDRAWAL_REMINDER_FILE, dict(state))
    
    def add_financial_alert(self, alert_type: str, value: float, sound_config: Dict):
        alert_id = f"{alert_type}_{datetime.now().timestamp()}"
        alert = {
            'id': alert_id,
            'type': alert_type,
            'value': value,
            'sound': sound_config,
            'enabled': True,
            'created_at': datetime.now().isoformat(),
        }
        
        self._atomic_dict_list_append(ALERTS_FILE, 'financial_alerts', alert, default={})
        return alert_id
    
    def remove_financial_alert(self, alert_id: str):
        self._atomic_dict_list_remove(ALERTS_FILE, 'financial_alerts', 'id', alert_id, default={})
    
    def update_financial_alert(self, alert_id: str, updates: Dict):
        self._atomic_dict_list_update_item(ALERTS_FILE, 'financial_alerts', 'id', alert_id, updates, default={})
    
    def disable_all_financial_alerts(self):
        def update(config):
            for alert in config.get('financial_alerts', []):
                alert['enabled'] = False
            return config
        self._update_json_transaction(ALERTS_FILE, update, default={})
    
    def clear_all_financial_alerts(self):
        self._atomic_dict_update(ALERTS_FILE, {'financial_alerts': []}, default={})
    
    # Profit Tracking
    def save_profit_tracking(self, max_profit, min_profit, profit_history, equity_history,
                             max_profit_at=None, min_profit_at=None, force_flush: bool = False):
        """Save profit tracking with Throttled Write (Async flush pattern)"""
        # Lazy init cache
        if not hasattr(self, '_profit_flush_last_time'):
            self._profit_flush_last_time = 0.0
            self._profit_cache = {}
            
        # Update cache
        current_data = {
            'max_profit': max_profit,
            'min_profit': min_profit,
            'max_profit_at': max_profit_at,
            'min_profit_at': min_profit_at,
            'profit_history': profit_history[-1000:],
            'equity_history': equity_history[-1000:],
            'last_updated': datetime.now().isoformat(),
        }
        self._profit_cache = current_data
        
        # Throttle writes to every 5.0 seconds to reduce I/O lock contention unless forced
        FLUSH_INTERVAL = 5.0
        now = time.time()
        
        if force_flush or (now - self._profit_flush_last_time > FLUSH_INTERVAL):
            try:
                self._save_json(PROFIT_TRACKING_FILE, current_data)
                self._profit_flush_last_time = now
            except Exception as e:
                logger.error(f"Error flushing profit tracking: {e}")
    
    def flush_all(self):
        """Force flush all cached data to disk (call on shutdown)"""
        if hasattr(self, '_profit_cache') and self._profit_cache:
            try:
                self._save_json(PROFIT_TRACKING_FILE, self._profit_cache)
                logger.info("Flushed profit tracking cache to disk")
            except Exception as e:
                logger.error(f"Error flushing profit cache: {e}")
    
    def load_profit_tracking(self) -> Dict:
        default = {'max_profit': None, 'min_profit': None, 'max_profit_at': None, 'min_profit_at': None,
                   'profit_history': [], 'equity_history': []}
        return self._load_json(PROFIT_TRACKING_FILE, default)

    # Account Records (balance/equity extremes with timestamps)
    def save_account_records(self, data: Dict) -> None:
        """Persist balance/equity extremes and the account history ring."""
        self._save_json(ACCOUNT_RECORDS_FILE, data)

    def load_account_records(self) -> Dict:
        default = {
            'max_balance': None,
            'max_balance_at': None,
            'min_balance': None,
            'min_balance_at': None,
            'max_equity': None,
            'max_equity_at': None,
            'min_equity': None,
            'min_equity_at': None,
            'time_stats': {
                'profit_seconds': 0.0,
                'loss_seconds': 0.0,
                'flat_seconds': 0.0,
                'observed_seconds': 0.0,
                'profit_percentage': 0.0,
                'loss_percentage': 0.0,
                'flat_percentage': 0.0,
                'last_profit_at': None,
                'last_loss_at': None,
            },
            'records': [],
        }
        return self._load_json(ACCOUNT_RECORDS_FILE, default)
    
    # Alert History
    def save_alert_history(self, alert_history: List[Dict], max_items: int = 200):
        """Persist the complete recent alert history, not only ten entries."""
        normalized = [item for item in alert_history if isinstance(item, dict)]
        normalized.sort(key=lambda item: str(item.get('timestamp') or item.get('created_at') or ''))
        self._save_json(ALERT_HISTORY_FILE, normalized[-max_items:])
    
    def load_alert_history(self) -> List[Dict]:
        history = self._load_json(ALERT_HISTORY_FILE, [])
        if not isinstance(history, list):
            return []
        return sorted(
            [item for item in history if isinstance(item, dict)],
            key=lambda item: str(item.get('timestamp') or item.get('created_at') or '')
        )
    
    def clear_alert_history(self):
        self._save_json(ALERT_HISTORY_FILE, [])
    
    # Watchlist Management
    def save_watchlist(self, watchlist: List[str]):
        unique = sorted(list(set(watchlist)))
        self._save_json(WATCHLIST_FILE, unique)
    
    def load_watchlist(self) -> List[str]:
        return self._load_json(WATCHLIST_FILE, [])
    
    def add_to_watchlist(self, symbol: str):
        def update(watchlist):
            if symbol.upper() not in [s.upper() for s in watchlist]:
                watchlist.append(symbol.upper())
            return sorted(watchlist)
        self._update_json_transaction(WATCHLIST_FILE, update, default=[])
    
    def remove_from_watchlist(self, symbol: str):
        self._atomic_list_remove(WATCHLIST_FILE, lambda s: s.upper() == symbol.upper(), default=[])
    
    # Price Alerts
    def save_price_alerts(self, alerts: List[Dict]):
        self._save_json(PRICE_ALERTS_FILE, alerts)
    
    def load_price_alerts(self) -> List[Dict]:
        return self._load_json(PRICE_ALERTS_FILE, [])
    
    def add_price_alert(self, alert: Dict) -> str:
        if 'id' not in alert: alert['id'] = f"price_{datetime.now().timestamp()}"
        self._atomic_list_append(PRICE_ALERTS_FILE, alert, default=[])
        return alert['id']
    
    def remove_price_alert(self, alert_id: str):
        self._atomic_list_remove(PRICE_ALERTS_FILE, lambda a: a.get('id') == alert_id, default=[])
    
    def update_price_alert(self, alert_id: str, updates: Dict):
        self._atomic_list_update_item(PRICE_ALERTS_FILE, 'id', alert_id, updates, default=[])
    
    # Smart Money Config
    def save_smart_money_config(self, config: Dict):
        self._save_json(SMART_MONEY_CONFIG_FILE, config)
    
    def load_smart_money_config(self) -> Dict:
        default = {
            # Candle count must satisfy warmup requirements:
            # - IVR: 500 bars
            # - SMC Liquidity: 1700 bars
            # - BTC Liquidation: 10000 bars (requires manual override)
            'style': 'colored', 'default_timeframe': 'H1', 'default_candles_count': 2000,
            'show_structure': True, 'show_order_blocks': True, 'show_fair_value_gaps': True, 'show_premium_discount': True,
            'auto_execution_enabled': False, 'min_confluence_score': 60, 'default_volume': 0.01,
            'signal_alerts_enabled': True, 'day_trading_enabled': False, 'atr_period': 14,
            'sl_atr_multiplier': 1.5, 'tp_atr_multiplier': 3.0,
            # Multi-strategy signal generation: list of active strategy class names
            'active_strategies_for_signals': ['IVRStrategy'],  # Default to IVR only
        }
        return self._load_json(SMART_MONEY_CONFIG_FILE, default)
    
    # Smart Money Signals
    def save_smart_money_signal(self, signal: Dict):
        self._atomic_list_append(SMART_MONEY_SIGNALS_FILE, signal, limit=500, default=[])
    
    def update_smart_money_signal(self, signal_id: str, updates: Dict):
        """Update a specific Smart Money signal"""
        self._atomic_list_update_item(SMART_MONEY_SIGNALS_FILE, 'id', signal_id, updates, default=[])

    def get_smart_money_signals(self, limit: int = 50, symbol: Optional[str] = None, action: Optional[str] = None) -> List[Dict]:
        signals = self._load_json(SMART_MONEY_SIGNALS_FILE, [])
        filtered = signals
        if symbol: filtered = [s for s in filtered if s.get('symbol') == symbol]
        if action: filtered = [s for s in filtered if s.get('action') == action]
        filtered.sort(key=lambda x: x.get('timestamp', ''), reverse=True)
        return filtered[:limit]
    
    def clear_smart_money_signals(self):
        self._save_json(SMART_MONEY_SIGNALS_FILE, [])
    
    # Archived Signals. Resolve from the current storage directory rather than
    # freezing the module-level DATA_DIR at import time.
    @property
    def archived_signals_file(self) -> Path:
        return DATA_DIR / "archived_smart_money_signals.json"
    
    def archive_smart_money_signal(self, signal: Dict):
        # Transaction 1: Add to archive
        signal['archived_at'] = datetime.now().isoformat()
        self._atomic_list_append(self.archived_signals_file, signal, limit=500, default=[])
        
        # Transaction 2: Remove from active
        signal_id = signal.get('id')
        if signal_id:
            self._atomic_list_remove(SMART_MONEY_SIGNALS_FILE, lambda s: s.get('id') == signal_id, default=[])
            
    def get_archived_smart_money_signals(self, limit: int = 200, symbol: Optional[str] = None) -> List[Dict]:
        archived = self._load_json(self.archived_signals_file, [])
        if symbol: archived = [s for s in archived if s.get('symbol') == symbol]
        archived.sort(key=lambda x: x.get('archived_at', x.get('timestamp', '')), reverse=True)
        return archived[:limit]
        
    def clear_archived_signals(self):
        self._save_json(self.archived_signals_file, [])
        
    # Optimization Results
    def save_optimization_results(self, results: dict):
        results['saved_at'] = datetime.now().isoformat()
        optimization_file = DATA_DIR / "optimization_results.json"
        
        self._atomic_list_append(optimization_file, results, limit=50, default=[])
        
    def load_optimization_results(self) -> list:
        optimization_file = DATA_DIR / "optimization_results.json"
        results = self._load_json(optimization_file, [])
        if isinstance(results, list):
            results.sort(key=lambda x: x.get('saved_at', ''), reverse=True)
            return results
        return []

    # Consolidated historical trade store ---------------------------------
    def save_historical_trades(self, trades: List[Dict[str, Any]], max_items: int = 50000) -> None:
        """Merge historical trades idempotently by trade_id (UPSERT)."""
        self.sql.upsert_trades([item for item in trades if isinstance(item, dict)])

    def load_historical_trades(self, limit: int = 50000) -> List[Dict[str, Any]]:
        return self.sql.list_trades(limit=max(1, min(int(limit), 50000)))

    def export_trade_history_contract(self, path: Optional[Path] = None) -> Path:
        from config import SHARED_CONTRACTS_DIR
        return self.sql.export_trades_contract(Path(path) if path else Path(SHARED_CONTRACTS_DIR) / "trade_history.v1.json")

    def storage_health(self) -> Dict[str, Any]:
        return self.sql.health()

    def save_history_sync_metadata(self, metadata: Dict[str, Any]) -> None:
        # Keep the latest status per account while retaining the legacy
        # top-level shape for the most recently synchronized account.
        previous = self.load_history_sync_metadata()
        by_account = dict(previous.get("accounts") or {})
        account_key = str((metadata.get("account") or {}).get("account_key") or "")
        if account_key:
            by_account[account_key] = {**metadata, "schema_version": 1}
        self._save_json(TRADE_HISTORY_SYNC_FILE, {"schema_version": 1, **metadata, "accounts": by_account})

    def load_history_sync_metadata(self) -> Dict[str, Any]:
        return self._load_json(TRADE_HISTORY_SYNC_FILE, {"schema_version": 1, "status": "never_synced"})

    # ------------------------------------------------------- operation cycle
    # Written only by services.operation_cycle.OperationCycleTracker in the
    # operational worker: cycle membership (position tickets), status and the
    # session extremes. The operational chart is scoped to its started_at.
    def save_operation_cycle_state(self, state: Dict[str, Any]) -> None:
        """Persist the tracker state atomically; raises so the tracker retries."""
        self._save_json(OPERATION_CYCLE_FILE, state)

    def load_operation_cycle_state(self, attempts: int = 3) -> Optional[Dict[str, Any]]:
        """Read the tracker state for the worker.

        Returns None when nothing was saved yet or the file is corrupt. A lock
        or I/O failure is retried and then raised instead of returning a
        default: the tracker must never take "could not read" for "no
        operation", or it would forget which positions belong to the running
        operation.
        """
        last_error: Optional[BaseException] = None
        for attempt in range(max(1, attempts)):
            try:
                with FileLock(OPERATION_CYCLE_FILE, timeout=2.0):
                    if not OPERATION_CYCLE_FILE.exists() or OPERATION_CYCLE_FILE.stat().st_size == 0:
                        return None
                    with open(OPERATION_CYCLE_FILE, 'r', encoding='utf-8') as handle:
                        data = json.load(handle)
                return data if isinstance(data, dict) else None
            except ValueError:
                logger.error("Corrupted %s; the operation cycle restarts from the next reading",
                             OPERATION_CYCLE_FILE, exc_info=True)
                return None
            except (TimeoutError, OSError) as exc:
                last_error = exc
                time.sleep(0.2 * (attempt + 1))
        raise last_error if last_error else RuntimeError("operation cycle state unreadable")

    def load_operation_cycle(self) -> Dict[str, Any]:
        """Best-effort read for API consumers (chart scoping)."""
        return self._load_json(OPERATION_CYCLE_FILE, {"schema_version": 2, "status": "none", "started_at": None, "reason": "none"})

