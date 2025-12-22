"""Data Storage Service - Persistent data management"""
import json
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
import logging

from utils.file_lock import get_lock

logger = logging.getLogger(__name__)

DATA_DIR = Path("data")
HISTORY_FILE = DATA_DIR / "trading_history.json"
ALERTS_FILE = DATA_DIR / "alerts_config.json"
PROFIT_TRACKING_FILE = DATA_DIR / "profit_tracking.json"
ALERT_HISTORY_FILE = DATA_DIR / "alert_history.json"
WATCHLIST_FILE = DATA_DIR / "watchlist.json"
PRICE_ALERTS_FILE = DATA_DIR / "price_alerts.json"
SMART_MONEY_CONFIG_FILE = DATA_DIR / "smart_money_config.json"
SMART_MONEY_SIGNALS_FILE = DATA_DIR / "smart_money_signals.json"
ARCHIVED_SMART_MONEY_SIGNALS_FILE = DATA_DIR / "archived_smart_money_signals.json"


class DataStorage:
    """Manages persistent data storage.

    Persistence is JSON-file based under `data/`.

    Improvements:
    - In-process per-file locks to prevent overlapping read/write corruption.
    - Small TTL read cache to reduce disk IO during real-time refresh.
    - Atomic writes via temp file + replace.
    """

    def __init__(self):
        # Ensure data directory exists
        DATA_DIR.mkdir(exist_ok=True)

        # Read cache: filepath -> {data, ts}
        self._cache: dict[Path, dict[str, Any]] = {}
        self._cache_ttl_s = 1.0  # short TTL; tuned for real-time refresh

    
    def _load_json(self, filepath: Path, default: Any = None) -> Any:
        """Load a JSON file with a short TTL cache."""
        if default is None:
            default = []

        # cache check
        cached = self._cache.get(filepath)
        now = time.time()
        if cached and (now - float(cached.get('ts', 0.0)) < self._cache_ttl_s):
            return cached.get('data', default)

        lock = get_lock(filepath)
        with lock:
            try:
                if filepath.exists():
                    with open(filepath, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                else:
                    data = default

                self._cache[filepath] = {'data': data, 'ts': now}
                return data
            except Exception as e:
                logger.error(f"Error loading {filepath}: {e}")
                return default
    
    def clear_cache(self) -> None:
        """Clear in-memory read cache."""
        self._cache.clear()

    def _save_json(self, filepath: Path, data: Any):
        """Save JSON file atomically (temp file + replace) and invalidate cache."""
        lock = get_lock(filepath)
        with lock:
            try:
                tmp_path = filepath.with_suffix(filepath.suffix + ".tmp")
                with open(tmp_path, 'w', encoding='utf-8') as f:
                    json.dump(data, f, indent=2, ensure_ascii=False)

                os.replace(tmp_path, filepath)

                # Invalidate cache immediately
                self._cache.pop(filepath, None)
            except Exception as e:
                logger.error(f"Error saving {filepath}: {e}")
                # Best-effort cleanup
                try:
                    tmp_path = filepath.with_suffix(filepath.suffix + ".tmp")
                    if tmp_path.exists():
                        tmp_path.unlink()
                except Exception:
                    pass
    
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
        
        history = self._load_json(HISTORY_FILE, [])
        history.append(snapshot)
        
        # Keep only last 10000 entries
        if len(history) > 10000:
            history = history[-10000:]
        
        self._save_json(HISTORY_FILE, history)
        return snapshot
    
    def get_trade_history(self, 
                         start_date: Optional[str] = None,
                         end_date: Optional[str] = None,
                         symbol: Optional[str] = None,
                         limit: int = 1000) -> List[Dict]:
        """Get trading history with filters"""
        history = self._load_json(HISTORY_FILE, [])
        
        filtered = history
        
        # Filter by date
        if start_date:
            filtered = [h for h in filtered if h.get('timestamp', '') >= start_date]
        if end_date:
            filtered = [h for h in filtered if h.get('timestamp', '') <= end_date]
        
        # Filter by symbol
        if symbol:
            filtered = [
                h for h in filtered 
                if any(pos.get('symbol') == symbol for pos in h.get('positions', []))
            ]
        
        # Sort by timestamp (newest first) and limit
        filtered.sort(key=lambda x: x.get('timestamp', ''), reverse=True)
        return filtered[:limit]
    
    def get_daily_summary(self, date: Optional[str] = None) -> Dict:
        """Get daily summary for a specific date"""
        if not date:
            date = datetime.now().strftime("%Y-%m-%d")
        
        history = self._load_json(HISTORY_FILE, [])
        day_history = [
            h for h in history 
            if h.get('timestamp', '').startswith(date)
        ]
        
        if not day_history:
            return {}
        
        # Calculate summary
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
        """Load alerts configuration"""
        default = {
            'financial_alerts': [],
            'alert_settings': {
                'margin_threshold': 200.0,
            },
            'sound_settings': {
                'profit_threshold': {'enabled': True, 'frequency': 1000, 'duration': 500},
                'loss_threshold': {'enabled': True, 'frequency': 500, 'duration': 1000},
                'margin_warning': {'enabled': True, 'frequency': 2000, 'duration': 1000},
                'new_position': {'enabled': True, 'frequency': 800, 'duration': 300},
            },
            'automation': {
                'stop_loss_enabled': False,
                'stop_loss_value': 0.0,
                'stop_loss_percentage': None,
                'take_profit_enabled': False,
                'take_profit_value': 0.0,
                'take_profit_percentage': None,
            }
        }
        return self._load_json(ALERTS_FILE, default)
    
    def save_alerts_config(self, config: Dict):
        """Save alerts configuration"""
        self._save_json(ALERTS_FILE, config)
    
    def add_financial_alert(self, alert_type: str, value: float, sound_config: Dict):
        """Add a financial alert (profit, loss, profit_pct, or loss_pct threshold)"""
        config = self.load_alerts_config()
        alert = {
            'id': f"{alert_type}_{datetime.now().timestamp()}",
            'type': alert_type,  # 'profit', 'loss', 'profit_pct', 'loss_pct'
            'value': value,
            'sound': sound_config,
            'enabled': True,
            'created_at': datetime.now().isoformat(),
        }
        config['financial_alerts'].append(alert)
        self.save_alerts_config(config)
        return alert['id']
    
    def remove_financial_alert(self, alert_id: str):
        """Remove a financial alert"""
        config = self.load_alerts_config()
        config['financial_alerts'] = [
            a for a in config['financial_alerts'] 
            if a.get('id') != alert_id
        ]
        self.save_alerts_config(config)
    
    def update_financial_alert(self, alert_id: str, updates: Dict):
        """Update a financial alert"""
        config = self.load_alerts_config()
        for alert in config['financial_alerts']:
            if alert.get('id') == alert_id:
                alert.update(updates)
                break
        self.save_alerts_config(config)
    
    def disable_all_financial_alerts(self):
        """Disable all financial alerts"""
        config = self.load_alerts_config()
        for alert in config.get('financial_alerts', []):
            alert['enabled'] = False
        self.save_alerts_config(config)
    
    def clear_all_financial_alerts(self):
        """Remove all financial alerts"""
        config = self.load_alerts_config()
        config['financial_alerts'] = []
        self.save_alerts_config(config)
    
    # Profit Tracking Persistence
    def save_profit_tracking(self, max_profit: Optional[float], min_profit: Optional[float], profit_history: List[float], 
                            equity_history: List[float]):
        """Save profit tracking data"""
        data = {
            'max_profit': max_profit,
            'min_profit': min_profit,
            'profit_history': profit_history[-1000:],  # Keep last 1000
            'equity_history': equity_history[-1000:],  # Keep last 1000
            'last_updated': datetime.now().isoformat(),
        }
        self._save_json(PROFIT_TRACKING_FILE, data)
    
    def load_profit_tracking(self) -> Dict:
        """Load profit tracking data"""
        default = {
            'max_profit': None,
            'min_profit': None,
            'profit_history': [],
            'equity_history': [],
        }
        return self._load_json(PROFIT_TRACKING_FILE, default)
    
    # Alert History Persistence
    def save_alert_history(self, alert_history: List[Dict], max_items: int = 10):
        """Save alert history (keeps only last N items)"""
        # Keep only last max_items
        history = alert_history[-max_items:] if len(alert_history) > max_items else alert_history
        self._save_json(ALERT_HISTORY_FILE, history)
    
    def load_alert_history(self) -> List[Dict]:
        """Load alert history"""
        return self._load_json(ALERT_HISTORY_FILE, [])
    
    def clear_alert_history(self):
        """Clear alert history"""
        self._save_json(ALERT_HISTORY_FILE, [])
    
    # Watchlist Management
    def save_watchlist(self, watchlist: List[str]):
        """Save watchlist (list of symbols to monitor)"""
        # Remove duplicates and sort
        unique_watchlist = sorted(list(set(watchlist)))
        self._save_json(WATCHLIST_FILE, unique_watchlist)
    
    def load_watchlist(self) -> List[str]:
        """Load watchlist"""
        return self._load_json(WATCHLIST_FILE, [])
    
    def add_to_watchlist(self, symbol: str):
        """Add symbol to watchlist"""
        watchlist = self.load_watchlist()
        if symbol.upper() not in [s.upper() for s in watchlist]:
            watchlist.append(symbol.upper())
            self.save_watchlist(watchlist)
    
    def remove_from_watchlist(self, symbol: str):
        """Remove symbol from watchlist"""
        watchlist = self.load_watchlist()
        watchlist = [s for s in watchlist if s.upper() != symbol.upper()]
        self.save_watchlist(watchlist)
    
    # Price Alerts Management
    def save_price_alerts(self, alerts: List[Dict]):
        """Save price alerts configuration"""
        self._save_json(PRICE_ALERTS_FILE, alerts)
    
    def load_price_alerts(self) -> List[Dict]:
        """Load price alerts configuration"""
        return self._load_json(PRICE_ALERTS_FILE, [])
    
    def add_price_alert(self, alert: Dict) -> str:
        """Add a price alert"""
        alerts = self.load_price_alerts()
        # Generate ID if not present
        if 'id' not in alert:
            alert['id'] = f"price_{datetime.now().timestamp()}"
        alerts.append(alert)
        self.save_price_alerts(alerts)
        return alert['id']
    
    def remove_price_alert(self, alert_id: str):
        """Remove a price alert"""
        alerts = self.load_price_alerts()
        alerts = [a for a in alerts if a.get('id') != alert_id]
        self.save_price_alerts(alerts)
    
    def update_price_alert(self, alert_id: str, updates: Dict):
        """Update a price alert"""
        alerts = self.load_price_alerts()
        for alert in alerts:
            if alert.get('id') == alert_id:
                alert.update(updates)
                break
        self.save_price_alerts(alerts)
    
    # Smart Money Configuration Management
    def save_smart_money_config(self, config: Dict):
        """Save Smart Money configuration
        
        Args:
            config: Configuration dict with settings
        """
        self._save_json(SMART_MONEY_CONFIG_FILE, config)
    
    def load_smart_money_config(self) -> Dict:
        """Load Smart Money configuration
        
        Returns:
            Dict with configuration or default config
        """
        default_config = {
            'style': 'colored',
            'default_timeframe': 'H1',
            'default_candles_count': 1000,
            'show_structure': True,
            'show_order_blocks': True,
            'show_fair_value_gaps': True,
            'show_premium_discount': True,
            'auto_execution_enabled': False,
            'min_confluence_score': 60,
            'default_volume': 0.01,
            'signal_alerts_enabled': True,
            'day_trading_enabled': False,
            'atr_period': 14,
            'sl_atr_multiplier': 1.5,
            'tp_atr_multiplier': 3.0
        }
        return self._load_json(SMART_MONEY_CONFIG_FILE, default_config)
    
    # Smart Money Signals Management
    def save_smart_money_signal(self, signal: Dict):
        """Save a Smart Money trading signal.

        Ensures each signal has a stable `id` so it can be archived.
        """
        # Ensure stable id
        if 'id' not in signal or not signal.get('id'):
            ts = signal.get('timestamp', '')
            symbol = signal.get('symbol', '')
            action = signal.get('action', '')
            entry = signal.get('entry_price', '')
            signal['id'] = f"{symbol}_{action}_{entry}_{ts}"

        signals = self._load_json(SMART_MONEY_SIGNALS_FILE, [])
        signals.append(signal)
        
        # Keep only last 500 signals
        if len(signals) > 500:
            signals = signals[-500:]
        
        self._save_json(SMART_MONEY_SIGNALS_FILE, signals)
    
    def get_smart_money_signals(self, limit: int = 50, 
                                symbol: Optional[str] = None,
                                action: Optional[str] = None) -> List[Dict]:
        """Get Smart Money signals
        
        Args:
            limit: Maximum number of signals to return
            symbol: Filter by symbol (optional)
            action: Filter by action BUY/SELL (optional)
            
        Returns:
            List of signal dicts
        """
        signals = self._load_json(SMART_MONEY_SIGNALS_FILE, [])
        
        # Filter
        filtered = signals
        if symbol:
            filtered = [s for s in filtered if s.get('symbol') == symbol]
        if action:
            filtered = [s for s in filtered if s.get('action') == action]
        
        # Sort by timestamp (newest first) and limit
        filtered.sort(key=lambda x: x.get('timestamp', ''), reverse=True)
        return filtered[:limit]
    
    def clear_smart_money_signals(self):
        """Clear all Smart Money signals"""
        self._save_json(SMART_MONEY_SIGNALS_FILE, [])

    # Archived Smart Money Signals
    def get_archived_smart_money_signals(self, limit: int = 200) -> List[Dict]:
        archived = self._load_json(ARCHIVED_SMART_MONEY_SIGNALS_FILE, [])
        if not isinstance(archived, list):
            archived = []
        archived.sort(key=lambda x: x.get('archived_at', ''), reverse=True)
        return archived[:limit]

    def archive_smart_money_signal(self, signal: Dict) -> None:
        archived = self._load_json(ARCHIVED_SMART_MONEY_SIGNALS_FILE, [])
        if not isinstance(archived, list):
            archived = []

        to_store = dict(signal)
        to_store['archived_at'] = datetime.now().isoformat()

        # avoid duplicates by id
        sid = to_store.get('id')
        if sid and any(a.get('id') == sid for a in archived):
            return

        archived.append(to_store)
        if len(archived) > 2000:
            archived = archived[-2000:]
        self._save_json(ARCHIVED_SMART_MONEY_SIGNALS_FILE, archived)

        # Also remove from main signals list to keep active/completed views clean
        if sid:
            signals = self._load_json(SMART_MONEY_SIGNALS_FILE, [])
            if isinstance(signals, list):
                signals = [s for s in signals if s.get('id') != sid]
                self._save_json(SMART_MONEY_SIGNALS_FILE, signals)

    
    # Optimization Results Management
    OPTIMIZATION_RESULTS_FILE = DATA_DIR / "optimization_results.json"
    
    def save_optimization_results(self, results: dict):
        """Save optimization results to file
        
        Args:
            results: Dict with optimization results including symbol, timeframe, results list, etc.
        """
        try:
            optimization_file = DATA_DIR / "optimization_results.json"
            # Load existing results
            existing = self._load_json(optimization_file, [])
            if not isinstance(existing, list):
                existing = []
            
            # Add timestamp
            results['saved_at'] = datetime.now().isoformat()
            
            # Append new results (keep last 50)
            existing.append(results)
            if len(existing) > 50:
                existing = existing[-50:]
            
            # Save
            self._save_json(optimization_file, existing)
            
            logger.info(f"Saved optimization results for {results.get('symbol', 'unknown')}")
        except Exception as e:
            logger.error(f"Error saving optimization results: {e}")
    
    def load_optimization_results(self) -> list:
        """Load saved optimization results
        
        Returns:
            List of optimization result dicts, most recent first
        """
        try:
            optimization_file = DATA_DIR / "optimization_results.json"
            results = self._load_json(optimization_file, [])
            if isinstance(results, list):
                # Sort by saved_at (most recent first)
                results.sort(key=lambda x: x.get('saved_at', ''), reverse=True)
                return results
            return []
        except Exception as e:
            logger.error(f"Error loading optimization results: {e}")
            return []

