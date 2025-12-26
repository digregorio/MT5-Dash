import json
import os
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
ALERT_HISTORY_FILE = DATA_DIR / "alert_history.json"
WATCHLIST_FILE = DATA_DIR / "watchlist.json"
PRICE_ALERTS_FILE = DATA_DIR / "price_alerts.json"
SMART_MONEY_CONFIG_FILE = DATA_DIR / "smart_money_config.json"
SMART_MONEY_SIGNALS_FILE = DATA_DIR / "smart_money_signals.json"

class FileLock:
    """Cross-platform File Locking using atomic file creation
    
    Features stale lock detection - if a lock file is older than STALE_THRESHOLD
    seconds, it's assumed to be from a crashed process and is removed.
    """
    STALE_THRESHOLD = 30.0  # Seconds before a lock is considered stale
    
    def __init__(self, lock_file: Path, timeout: float = 5.0, check_interval: float = 0.1):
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
        except Exception:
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
        start_time = time.time()
        while True:
            try:
                # Atomic creation of lock file (fails if exists)
                fd = os.open(self.lock_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.close(fd)
                self._is_locked = True
                return True
            except FileExistsError:
                # Lock exists - check if it's stale
                if self._is_lock_stale():
                    self._force_remove_stale_lock()
                    continue  # Try again
                
                # Lock is fresh, wait
                if time.time() - start_time > self.timeout:
                    logger.warning(f"Timeout acquiring lock for {self.lock_file}")
                    raise TimeoutError(f"Could not acquire lock for {self.lock_file}")
                
                time.sleep(self.check_interval)
            except Exception as e:
                logger.error(f"Error acquiring lock: {e}")
                raise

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
    
    # --- Internal Raw IO (No Locking) ---
    def _read_json_raw(self, filepath: Path, default: Any = None) -> Any:
        try:
            if filepath.exists():
                if filepath.stat().st_size == 0:
                    return default
                with open(filepath, 'r', encoding='utf-8') as f:
                    return json.load(f)
            return default
        except Exception as e:
            logger.error(f"Error reading raw {filepath}: {e}")
            return default
            
    def _write_json_raw(self, filepath: Path, data: Any):
        # Atomic Write Pattern (Write -> Sync -> Rename)
        try:
            tmp_path = f"{filepath}.{uuid.uuid4()}.tmp"
            with open(tmp_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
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
        except Exception as e:
            logger.error(f"Error writing raw {filepath}: {e}")
            if 'tmp_path' in locals() and os.path.exists(tmp_path):
                try: os.remove(tmp_path)
                except: pass

    # --- Public Locking Methods ---
    def _load_json(self, filepath: Path, default: Any = None) -> Any:
        """Load JSON file with locking"""
        if default is None: default = []
        try:
            with FileLock(filepath, timeout=5.0):
                return self._read_json_raw(filepath, default)
        except Exception as e:
            logger.error(f"Error loading {filepath}: {e}")
            return default
    
    def _save_json(self, filepath: Path, data: Any):
        """Save JSON file with locking"""
        try:
            with FileLock(filepath, timeout=5.0):
                self._write_json_raw(filepath, data)
        except Exception as e:
            logger.error(f"Error saving {filepath}: {e}")

    def _update_json_transaction(self, filepath: Path, update_func, default: Any = None):
        """Atomic Read-Modify-Write Transaction"""
        if default is None: default = []
        try:
            with FileLock(filepath, timeout=5.0):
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

    # Trading History Management
    def save_trade_snapshot(self, account_info: Dict, positions: List[Dict], profit: float):
        """Save a snapshot of current trading state"""
        snapshot = {
            'timestamp': datetime.now().isoformat(),
            'account': account_info,
            'positions': positions,
            'profit': profit,
            'equity': account_info.get('equity', 0),
        }
        
        def update(history):
            history.append(snapshot)
            if len(history) > 10000:
                return history[-10000:]
            return history
            
        self._update_json_transaction(HISTORY_FILE, update, default=[])
        return snapshot
    
    def get_trade_history(self, 
                         start_date: Optional[str] = None,
                         end_date: Optional[str] = None,
                         symbol: Optional[str] = None,
                         limit: int = 1000) -> List[Dict]:
        """Get trading history with filters"""
        history = self._load_json(HISTORY_FILE, [])
        filtered = history
        if start_date:
            filtered = [h for h in filtered if h.get('timestamp', '') >= start_date]
        if end_date:
            filtered = [h for h in filtered if h.get('timestamp', '') <= end_date]
        if symbol:
            filtered = [h for h in filtered if any(pos.get('symbol') == symbol for pos in h.get('positions', []))]
        filtered.sort(key=lambda x: x.get('timestamp', ''), reverse=True)
        return filtered[:limit]
    
    def get_daily_summary(self, date: Optional[str] = None) -> Dict:
        if not date: date = datetime.now().strftime("%Y-%m-%d")
        history = self._load_json(HISTORY_FILE, [])
        day_history = [h for h in history if h.get('timestamp', '').startswith(date)]
        if not day_history: return {}
        profits = [h.get('profit', 0) for h in day_history]
        equities = [h.get('equity', 0) for h in day_history]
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
            'sound_settings': {
                'profit_threshold': {'enabled': True, 'frequency': 1000, 'duration': 500},
                'loss_threshold': {'enabled': True, 'frequency': 500, 'duration': 1000},
                'margin_warning': {'enabled': True, 'frequency': 2000, 'duration': 1000},
                'new_position': {'enabled': True, 'frequency': 800, 'duration': 300},
            },
            'automation': {
                'stop_loss_enabled': False, 'stop_loss_value': 0.0, 'stop_loss_percentage': None,
                'take_profit_enabled': False, 'take_profit_value': 0.0, 'take_profit_percentage': None,
            }
        }
        return self._load_json(ALERTS_FILE, default)
    
    def save_alerts_config(self, config: Dict):
        self._save_json(ALERTS_FILE, config)
    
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
        
        def update(config):
            if 'financial_alerts' not in config: config['financial_alerts'] = []
            config['financial_alerts'].append(alert)
            return config
            
        self._update_json_transaction(ALERTS_FILE, update, default={})
        return alert_id
    
    def remove_financial_alert(self, alert_id: str):
        def update(config):
            if 'financial_alerts' in config:
                config['financial_alerts'] = [a for a in config['financial_alerts'] if a.get('id') != alert_id]
            return config
        self._update_json_transaction(ALERTS_FILE, update, default={})
    
    def update_financial_alert(self, alert_id: str, updates: Dict):
        def update(config):
            if 'financial_alerts' in config:
                for alert in config['financial_alerts']:
                    if alert.get('id') == alert_id:
                        alert.update(updates)
                        break
            return config
        self._update_json_transaction(ALERTS_FILE, update, default={})
    
    def disable_all_financial_alerts(self):
        def update(config):
            for alert in config.get('financial_alerts', []):
                alert['enabled'] = False
            return config
        self._update_json_transaction(ALERTS_FILE, update, default={})
    
    def clear_all_financial_alerts(self):
        def update(config):
            config['financial_alerts'] = []
            return config
        self._update_json_transaction(ALERTS_FILE, update, default={})
    
    # Profit Tracking
    def save_profit_tracking(self, max_profit, min_profit, profit_history, equity_history):
        # This one is a full overwrite usually, but let's use transaction just in case
        data = {
            'max_profit': max_profit,
            'min_profit': min_profit,
            'profit_history': profit_history[-1000:],
            'equity_history': equity_history[-1000:],
            'last_updated': datetime.now().isoformat(),
        }
        # Since we are replacing the whole state passed in, we can use save_json
        # But wait, profit_history passed in might differ from disk if background service updated it?
        # Ideally we should merging? For now, we assume the caller has authoritative state.
        self._save_json(PROFIT_TRACKING_FILE, data)
    
    def load_profit_tracking(self) -> Dict:
        default = {'max_profit': None, 'min_profit': None, 'profit_history': [], 'equity_history': []}
        return self._load_json(PROFIT_TRACKING_FILE, default)
    
    # Alert History
    def save_alert_history(self, alert_history: List[Dict], max_items: int = 10):
        # Usually we want to APPEND alerts, not overwrite history passed from memory
        # But existing API takes the whole list.
        # We'll assume overwrite is intended for now, but safer to use transaction if we only wanted to add.
        # Given usage in AlertService, it appends to local list then saves.
        # To be safe against race conditions (two alerts firing at once), we should use transaction logic here too.
        # The argument `alert_history` passed in serves as the "new state".
        # If we trust the caller's state is mostly fresh...
        # BUT concurrent alerts will have different local states.
        # It's better to implement `add_alert` method instead of `save_history`.
        # However, to preserve API compatibility:
        self._save_json(ALERT_HISTORY_FILE, alert_history[-max_items:])
    
    def load_alert_history(self) -> List[Dict]:
        return self._load_json(ALERT_HISTORY_FILE, [])
    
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
        def update(watchlist):
            return [s for s in watchlist if s.upper() != symbol.upper()]
        self._update_json_transaction(WATCHLIST_FILE, update, default=[])
    
    # Price Alerts
    def save_price_alerts(self, alerts: List[Dict]):
        self._save_json(PRICE_ALERTS_FILE, alerts)
    
    def load_price_alerts(self) -> List[Dict]:
        return self._load_json(PRICE_ALERTS_FILE, [])
    
    def add_price_alert(self, alert: Dict) -> str:
        if 'id' not in alert: alert['id'] = f"price_{datetime.now().timestamp()}"
        def update(alerts):
            alerts.append(alert)
            return alerts
        self._update_json_transaction(PRICE_ALERTS_FILE, update, default=[])
        return alert['id']
    
    def remove_price_alert(self, alert_id: str):
        def update(alerts):
            return [a for a in alerts if a.get('id') != alert_id]
        self._update_json_transaction(PRICE_ALERTS_FILE, update, default=[])
    
    def update_price_alert(self, alert_id: str, updates: Dict):
        def update(alerts):
            for alert in alerts:
                if alert.get('id') == alert_id:
                    alert.update(updates)
                    break
            return alerts
        self._update_json_transaction(PRICE_ALERTS_FILE, update, default=[])
    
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
        def update(signals):
            signals.append(signal)
            if len(signals) > 500: signals = signals[-500:]
            return signals
        self._update_json_transaction(SMART_MONEY_SIGNALS_FILE, update, default=[])
    
    def update_smart_money_signal(self, signal_id: str, updates: Dict):
        """Update a specific Smart Money signal"""
        def update(signals):
            for signal in signals:
                if signal.get('id') == signal_id:
                    signal.update(updates)
                    break
            return signals
        self._update_json_transaction(SMART_MONEY_SIGNALS_FILE, update, default=[])

    def get_smart_money_signals(self, limit: int = 50, symbol: Optional[str] = None, action: Optional[str] = None) -> List[Dict]:
        signals = self._load_json(SMART_MONEY_SIGNALS_FILE, [])
        filtered = signals
        if symbol: filtered = [s for s in filtered if s.get('symbol') == symbol]
        if action: filtered = [s for s in filtered if s.get('action') == action]
        filtered.sort(key=lambda x: x.get('timestamp', ''), reverse=True)
        return filtered[:limit]
    
    def clear_smart_money_signals(self):
        self._save_json(SMART_MONEY_SIGNALS_FILE, [])
    
    # Archived Signals
    ARCHIVED_SIGNALS_FILE = DATA_DIR / "archived_smart_money_signals.json"
    
    def archive_smart_money_signal(self, signal: Dict):
        # Transaction 1: Add to archive
        signal['archived_at'] = datetime.now().isoformat()
        def update_archive(archived):
            archived.append(signal)
            if len(archived) > 500: archived = archived[-500:]
            return archived
        self._update_json_transaction(self.ARCHIVED_SIGNALS_FILE, update_archive, default=[])
        
        # Transaction 2: Remove from active
        # This is not fully atomic across files but good enough
        signal_id = signal.get('id')
        if signal_id:
            def update_active(active):
                return [s for s in active if s.get('id') != signal_id]
            self._update_json_transaction(SMART_MONEY_SIGNALS_FILE, update_active, default=[])
            
    def get_archived_smart_money_signals(self, limit: int = 200, symbol: Optional[str] = None) -> List[Dict]:
        archived = self._load_json(self.ARCHIVED_SIGNALS_FILE, [])
        if symbol: archived = [s for s in archived if s.get('symbol') == symbol]
        archived.sort(key=lambda x: x.get('archived_at', x.get('timestamp', '')), reverse=True)
        return archived[:limit]
        
    def clear_archived_signals(self):
        self._save_json(self.ARCHIVED_SIGNALS_FILE, [])
        
    # Optimization Results
    def save_optimization_results(self, results: dict):
        results['saved_at'] = datetime.now().isoformat()
        optimization_file = DATA_DIR / "optimization_results.json"
        
        def update(existing):
            if not isinstance(existing, list): existing = []
            existing.append(results)
            if len(existing) > 50: existing = existing[-50:]
            return existing
            
        self._update_json_transaction(optimization_file, update, default=[])
        
    def load_optimization_results(self) -> list:
        optimization_file = DATA_DIR / "optimization_results.json"
        results = self._load_json(optimization_file, [])
        if isinstance(results, list):
            results.sort(key=lambda x: x.get('saved_at', ''), reverse=True)
            return results
        return []

