"""Profit Manager - Global profit tracking and automation

Legacy (Streamlit) only. The operational console no longer uses this class:
its session metrics ("Métricas e extremos da sessão") are owned by
services.operation_cycle.OperationCycleTracker. Do not wire it back into
OperationalRuntime or NotificationService.

Thread-safe implementation for concurrent access from background service and UI.
"""
import threading
import time
from datetime import datetime
from typing import Dict, Any, Optional, Callable, List
from services.mt5_service import MT5Service
from services.position_manager import PositionManager
from services.data_storage import DataStorage
from services.config_manager import ConfigManager
import logging

logger = logging.getLogger(__name__)


class ProfitManager:
    """Manages profit tracking and take profit automation"""
    
    def __init__(self, mt5_service: MT5Service, position_manager: PositionManager, 
                 data_storage: Optional[DataStorage] = None):
        """Initialize ProfitManager
        
        Args:
            mt5_service: MT5Service instance
            position_manager: PositionManager instance
            data_storage: DataStorage instance (creates new one if not provided for backward compatibility)
        """
        self.mt5_service = mt5_service
        self.position_manager = position_manager
        self.data_storage = data_storage if data_storage is not None else DataStorage()
        self.config_manager = ConfigManager(self.data_storage, 'alerts')
        
        self.take_profit_target: Optional[float] = None
        self.auto_close_enabled: bool = False
        
        # Thread safety lock for concurrent access from background service
        self._lock = threading.RLock()
        
        # Load saved tracking data
        saved_data = self.data_storage.load_profit_tracking()
        self.max_profit = saved_data.get('max_profit')
        self.min_profit = saved_data.get('min_profit')
        self.max_profit_at = saved_data.get('max_profit_at')
        self.min_profit_at = saved_data.get('min_profit_at')
        # Migration: files written before timestamps existed have extremes but
        # no "when". Approximate with the file's last write moment (the extreme
        # was in effect at that save) so the UI never shows an empty "when".
        fallback_at = saved_data.get('last_updated') or datetime.now().isoformat(timespec='seconds')
        if self.max_profit is not None and self.max_profit_at is None:
            self.max_profit_at = fallback_at
        if self.min_profit is not None and self.min_profit_at is None:
            self.min_profit_at = fallback_at
        self.profit_history: list = saved_data.get('profit_history', [])
        self.equity_history: list = saved_data.get('equity_history', [])
        
        # Account extremes (balance/equity) with the moment they occurred.
        # Persisted separately so the worker survives restarts and the UI can
        # always show the highest/lowest balance and equity with timestamps.
        account_data = self.data_storage.load_account_records()
        self.max_balance = account_data.get('max_balance')
        self.max_balance_at = account_data.get('max_balance_at')
        self.min_balance = account_data.get('min_balance')
        self.min_balance_at = account_data.get('min_balance_at')
        self.max_equity = account_data.get('max_equity')
        self.max_equity_at = account_data.get('max_equity_at')
        self.min_equity = account_data.get('min_equity')
        self.min_equity_at = account_data.get('min_equity_at')
        self.account_records: list = account_data.get('records', [])

        # Persistent time-in-state metrics for the current operation cycle.
        # Durations are accumulated between observations, so a stable profit
        # value is still measured even when the account-record ring is
        # deduplicated. Older files are reconstructed from their records.
        persisted_time_stats = account_data.get('time_stats')
        if isinstance(persisted_time_stats, dict) and any(
            key in persisted_time_stats for key in ('profit_seconds', 'loss_seconds', 'flat_seconds')
        ):
            time_stats = persisted_time_stats
        else:
            time_stats = self._infer_time_stats(self.account_records)
        self._profit_seconds = self._non_negative_float(time_stats.get('profit_seconds'))
        self._loss_seconds = self._non_negative_float(time_stats.get('loss_seconds'))
        self._flat_seconds = self._non_negative_float(time_stats.get('flat_seconds'))
        self._last_profit_at = time_stats.get('last_profit_at')
        self._last_loss_at = time_stats.get('last_loss_at')
        # These are intentionally not persisted: a worker restart starts a new
        # measurement baseline and never counts downtime as trading time.
        self._duration_state = None
        self._duration_last_at = None

        self._last_account_record_at = 0.0
        self._account_records_save_at = 0.0

        # ProfitManager owns only profit tracking (max/min/history).
    
    @staticmethod
    def _non_negative_float(value: Any) -> float:
        """Convert persisted duration values safely, failing closed to zero."""
        try:
            number = float(value or 0.0)
            return number if number >= 0 else 0.0
        except (TypeError, ValueError):
            return 0.0

    @staticmethod
    def _profit_state(profit: Any) -> Optional[str]:
        """Classify aggregate operation P/L without treating zero as profit."""
        try:
            value = float(profit)
        except (TypeError, ValueError):
            return None
        if value > 0:
            return 'profit'
        if value < 0:
            return 'loss'
        return 'flat'

    @staticmethod
    def _parse_record_datetime(value: Any) -> Optional[datetime]:
        if not value:
            return None
        if isinstance(value, datetime):
            return value.replace(tzinfo=None)
        try:
            parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
            return parsed.replace(tzinfo=None)
        except (TypeError, ValueError):
            return None

    @classmethod
    def _infer_time_stats(cls, records: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Migrate pre-metrics account records into duration statistics."""
        totals = {'profit': 0.0, 'loss': 0.0, 'flat': 0.0}
        last_moments = {'profit': None, 'loss': None}
        ordered = sorted(
            (record for record in records if isinstance(record, dict)),
            key=lambda record: cls._parse_record_datetime(record.get('at')) or datetime.min,
        )
        for index, record in enumerate(ordered):
            state = cls._profit_state(record.get('profit'))
            moment = cls._parse_record_datetime(record.get('at'))
            if state in last_moments and moment is not None:
                last_moments[state] = moment.isoformat(timespec='seconds')
            if state is None or moment is None or index + 1 >= len(ordered):
                continue
            next_moment = cls._parse_record_datetime(ordered[index + 1].get('at'))
            if next_moment is None:
                continue
            elapsed = max(0.0, (next_moment - moment).total_seconds())
            totals[state] += elapsed
        observed = sum(totals.values())
        return {
            'profit_seconds': totals['profit'],
            'loss_seconds': totals['loss'],
            'flat_seconds': totals['flat'],
            'observed_seconds': observed,
            'profit_percentage': totals['profit'] / observed * 100 if observed else 0.0,
            'loss_percentage': totals['loss'] / observed * 100 if observed else 0.0,
            'flat_percentage': totals['flat'] / observed * 100 if observed else 0.0,
            'last_profit_at': last_moments['profit'],
            'last_loss_at': last_moments['loss'],
        }

    def _time_stats_payload_locked(self, now: Optional[datetime] = None) -> Dict[str, Any]:
        """Return persisted metrics plus the current in-memory interval."""
        profit_seconds = self._profit_seconds
        loss_seconds = self._loss_seconds
        flat_seconds = self._flat_seconds
        if now is not None and self._duration_last_at is not None and self._duration_state in {'profit', 'loss', 'flat'}:
            elapsed = max(0.0, (now - self._duration_last_at).total_seconds())
            if self._duration_state == 'profit':
                profit_seconds += elapsed
            elif self._duration_state == 'loss':
                loss_seconds += elapsed
            else:
                flat_seconds += elapsed
        observed = profit_seconds + loss_seconds + flat_seconds
        return {
            'profit_seconds': profit_seconds,
            'loss_seconds': loss_seconds,
            'flat_seconds': flat_seconds,
            'observed_seconds': observed,
            'profit_percentage': profit_seconds / observed * 100 if observed else 0.0,
            'loss_percentage': loss_seconds / observed * 100 if observed else 0.0,
            'flat_percentage': flat_seconds / observed * 100 if observed else 0.0,
            'last_profit_at': self._last_profit_at,
            'last_loss_at': self._last_loss_at,
        }

    def _accumulate_time_locked(self, profit: Any, now: datetime) -> None:
        """Close the previous interval and start one at the current P/L state."""
        state = self._profit_state(profit)
        if self._duration_last_at is not None and self._duration_state in {'profit', 'loss', 'flat'}:
            elapsed = max(0.0, (now - self._duration_last_at).total_seconds())
            if self._duration_state == 'profit':
                self._profit_seconds += elapsed
            elif self._duration_state == 'loss':
                self._loss_seconds += elapsed
            else:
                self._flat_seconds += elapsed
        self._duration_last_at = now
        self._duration_state = state
        if state == 'profit':
            self._last_profit_at = now.isoformat(timespec='seconds')
        elif state == 'loss':
            self._last_loss_at = now.isoformat(timespec='seconds')

    def get_global_profit(self, account_info: Optional[Dict[str, Any]] = None) -> float:
        """Get current global profit, optionally from an existing account snapshot."""
        if account_info is not None:
            return float(account_info.get('profit', 0.0) or 0.0)
        return self.mt5_service.get_global_profit()
    
    def update_profit_tracking(
        self,
        on_new_max: Optional[Callable] = None,
        on_new_min: Optional[Callable] = None,
        current_profit: Optional[float] = None,
    ) -> Dict[str, bool]:
        """Update max/min profit tracking
        
        Thread-safe: Uses lock for concurrent access from background service and UI.
        
        Args:
            on_new_max: Callback when new maximum profit is reached (current_profit, old_max)
            on_new_min: Callback when new minimum profit is reached (current_profit, old_min)
        
        Returns:
            Dict with 'new_max' and 'new_min' boolean flags
        """
        if current_profit is None:
            current_profit = self.get_global_profit()
        
        # Track max/min - initialize both with first value if either is None
        new_max = False
        new_min = False
        old_max = None
        old_min = None
        now = datetime.now().isoformat(timespec='seconds')
        
        with self._lock:
            previous_profit = self.profit_history[-1] if self.profit_history else None
            profit_changed = previous_profit != current_profit
            # If both are None, initialize both with current value (first value)
            if self.max_profit is None and self.min_profit is None:
                self.max_profit = current_profit
                self.min_profit = current_profit
                self.max_profit_at = now
                self.min_profit_at = now
            else:
                # Check for new maximum (current > max)
                if current_profit > self.max_profit:
                    new_max = True
                    old_max = self.max_profit
                    self.max_profit = current_profit
                    self.max_profit_at = now
                
                # Check for new minimum (current < min)
                if current_profit < self.min_profit:
                    new_min = True
                    old_min = self.min_profit
                    self.min_profit = current_profit
                    self.min_profit_at = now
            
            # Add to history (keep last 1000 records)
            self.profit_history.append(current_profit)
            if len(self.profit_history) > 1000:
                self.profit_history.pop(0)
            
            # Save to persistent storage periodically
            should_save = len(self.profit_history) % 10 == 0
        
        # Callbacks and save outside the lock to prevent deadlocks
        if new_max and on_new_max:
            try:
                on_new_max(current_profit, old_max)
            except Exception as e:
                logger.error(f"Error in new max callback: {e}")
        
        if new_min and on_new_min:
            try:
                on_new_min(current_profit, old_min)
            except Exception as e:
                logger.error(f"Error in new min callback: {e}")
        
        if should_save:
            self._save_tracking()
        
        return {
            'new_max': new_max,
            'new_min': new_min,
            'profit_changed': profit_changed,
        }
    
    def update_equity_tracking(self, equity: float):
        """Update equity history (thread-safe)"""
        with self._lock:
            self.equity_history.append(equity)
            if len(self.equity_history) > 1000:
                self.equity_history.pop(0)
        # Save to persistent storage (outside lock)
        self._save_tracking()

    def update_account_tracking(
        self,
        balance: float,
        equity: float,
        profit: Optional[float] = None,
        observed_at: Optional[datetime] = None,
    ):
        """Track highest/lowest balance and equity with timestamps (thread-safe).

        Also appends to a bounded in-memory history ring so the UI can show when
        each extreme occurred even after worker restarts (persisted via
        :meth:`_save_account_records`). Records are deduplicated: a new point is
        only appended when the values change meaningfully or ~30s have passed,
        keeping the ring significant without a write per poll cycle.
        """
        observed_at = observed_at or datetime.now()
        now = observed_at.isoformat(timespec='seconds')
        with self._lock:
            self._accumulate_time_locked(profit, observed_at)
            if self.max_balance is None or balance > self.max_balance:
                self.max_balance = balance
                self.max_balance_at = now
            if self.min_balance is None or balance < self.min_balance:
                self.min_balance = balance
                self.min_balance_at = now
            if self.max_equity is None or equity > self.max_equity:
                self.max_equity = equity
                self.max_equity_at = now
            if self.min_equity is None or equity < self.min_equity:
                self.min_equity = equity
                self.min_equity_at = now

            # Deduplicate: append only on meaningful change or every 30s.
            last = self.account_records[-1] if self.account_records else None
            changed = (
                last is None
                or abs(float(last.get('balance', 0.0)) - balance) >= 0.01
                or abs(float(last.get('equity', 0.0)) - equity) >= 0.01
            )
            if changed or time.time() - self._last_account_record_at >= 30.0:
                self.account_records.append({
                    'at': now,
                    'balance': balance,
                    'equity': equity,
                    'profit': profit,
                })
                self._last_account_record_at = time.time()
                # Larger ring = longer accumulated period visible on charts.
                if len(self.account_records) > 5000:
                    self.account_records = self.account_records[-5000:]
        # Persist throttled to avoid hammering the disk every poll cycle
        if time.time() - self._account_records_save_at >= 5.0:
            self._account_records_save_at = time.time()
            self._save_account_records()

    def get_account_statistics(self, observed_at: Optional[datetime] = None) -> Dict[str, Any]:
        """Return extremes plus persistent time-in-state metrics.

        ``observed_at`` is optional and exists for deterministic consumers and
        tests; live callers use the current time to include the open interval.
        """
        with self._lock:
            return {
                'max_balance': self.max_balance,
                'max_balance_at': self.max_balance_at,
                'min_balance': self.min_balance,
                'min_balance_at': self.min_balance_at,
                'max_equity': self.max_equity,
                'max_equity_at': self.max_equity_at,
                'min_equity': self.min_equity,
                'min_equity_at': self.min_equity_at,
                'time_stats': self._time_stats_payload_locked(now=observed_at or datetime.now()),
                'records_count': len(self.account_records),
            }

    def get_account_history(self, limit: int = 500) -> list:
        """Return chart points covering the full retained period.

        When more points exist than ``limit``, evenly spaced samples are taken
        (always including the most recent point) so the curve shows a longer
        accumulated period without inflating the API payload.
        """
        with self._lock:
            records = list(self.account_records)
        if len(records) <= limit:
            return records
        step = len(records) / limit
        sampled = [records[int(i * step)] for i in range(limit - 1)]
        sampled.append(records[-1])
        return sampled

    def _save_account_records(self):
        """Persist account extremes and the history ring."""
        try:
            self.data_storage.save_account_records({
                'max_balance': self.max_balance,
                'max_balance_at': self.max_balance_at,
                'min_balance': self.min_balance,
                'min_balance_at': self.min_balance_at,
                'max_equity': self.max_equity,
                'max_equity_at': self.max_equity_at,
                'min_equity': self.min_equity,
                'min_equity_at': self.min_equity_at,
                'time_stats': self._time_stats_payload_locked(),
                'records': self.account_records[-2000:],
            })
        except Exception as e:
            logger.error(f"Error saving account records: {e}")
    
    def _save_tracking(self, force_flush: bool = True):
        """Save profit tracking to persistent storage"""
        try:
            # Save None values as None (not 0.0) to preserve initialization state
            self.data_storage.save_profit_tracking(
                self.max_profit,
                self.min_profit,
                self.profit_history,
                self.equity_history,
                self.max_profit_at,
                self.min_profit_at,
                force_flush=force_flush,
            )
        except Exception as e:
            logger.error(f"Error saving profit tracking: {e}")
    
    def get_profit_statistics(self, current_profit: Optional[float] = None) -> Dict[str, Any]:
        """Get profit statistics (thread-safe), reusing a supplied snapshot when available."""
        if current_profit is None:
            current_profit = self.get_global_profit()
        
        with self._lock:
            # Ensure max/min are initialized with current value if both are None
            # This handles the case where get_profit_statistics is called before update_profit_tracking
            if self.max_profit is None and self.min_profit is None:
                self.max_profit = current_profit
                self.min_profit = current_profit
                now = datetime.now().isoformat(timespec='seconds')
                self.max_profit_at = now
                self.min_profit_at = now
            
            max_profit = self.max_profit if self.max_profit is not None else current_profit
            min_profit = self.min_profit if self.min_profit is not None else current_profit
        
        return {
            'current_profit': current_profit,
            'max_profit': max_profit,
            'max_profit_at': self.max_profit_at,
            'min_profit': min_profit,
            'min_profit_at': self.min_profit_at,
        }
    
    def get_profit_by_asset(self) -> Dict[str, float]:
        """Get profit breakdown by asset"""
        return self.position_manager.get_profit_by_symbol()
    
    def reset_tracking(self, account_info: Optional[Dict[str, Any]] = None, force_flush: bool = True):
        """Reset the active-operation baseline while retaining external history."""
        account = account_info or self.mt5_service.get_account_info() or {}
        current_profit = float(account.get('profit', 0.0) or 0.0)
        balance = float(account.get('balance', 0.0) or 0.0)
        equity = float(account.get('equity', 0.0) or 0.0)
        from datetime import datetime
        now = datetime.now().isoformat(timespec='seconds')
        with self._lock:
            self.max_profit = current_profit
            self.min_profit = current_profit
            self.max_profit_at = now
            self.min_profit_at = now
            # The active-operation chart starts at the new baseline. Older
            # snapshots remain available through the trade journal/history.
            self.profit_history = [current_profit]
            self.equity_history = [equity]
            self.max_balance = balance
            self.max_balance_at = now
            self.min_balance = balance
            self.min_balance_at = now
            self.max_equity = equity
            self.max_equity_at = now
            self.min_equity = equity
            self.min_equity_at = now
            self.account_records = [{
                'at': now,
                'balance': balance,
                'equity': equity,
                'profit': current_profit,
            }]
            self._profit_seconds = 0.0
            self._loss_seconds = 0.0
            self._flat_seconds = 0.0
            self._duration_state = self._profit_state(current_profit)
            self._duration_last_at = datetime.now()
            self._last_profit_at = now if self._duration_state == 'profit' else None
            self._last_loss_at = now if self._duration_state == 'loss' else None
        self._save_tracking(force_flush=force_flush)
        self._save_account_records()
        logger.info("Profit tracking and account records reset")


