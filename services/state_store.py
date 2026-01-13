"""State Store - Thread-safe centralized state management.

Provides a single source of truth for profit-related state that can be
safely accessed from both the background thread and UI thread.

This replaces direct st.session_state access for profit data, ensuring
thread safety and enabling the UI to read data updated by the background service.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

import pandas as pd

logger = logging.getLogger(__name__)


@dataclass
class ProfitData:
    """Immutable snapshot of profit data."""
    current_profit: float = 0.0
    max_profit: Optional[float] = None
    min_profit: Optional[float] = None
    profit_history: List[float] = field(default_factory=list)
    equity_history: List[float] = field(default_factory=list)
    last_update_time: float = 0.0
    new_max: bool = False
    new_min: bool = False


@dataclass
class AccountData:
    """Immutable snapshot of account data."""
    balance: float = 0.0
    equity: float = 0.0
    margin: float = 0.0
    free_margin: float = 0.0
    margin_level: float = 0.0
    credit: float = 0.0
    total_swap: float = 0.0
    currency: str = "USD"
    leverage: int = 1
    server: str = ""
    last_update_time: float = 0.0


@dataclass
class AutomationState:
    """State of SL/TP automation."""
    stop_loss_enabled: bool = False
    stop_loss_value: float = 0.0
    stop_loss_triggered: bool = False
    take_profit_enabled: bool = False
    take_profit_value: float = 0.0
    take_profit_triggered: bool = False


@dataclass
class PositionsData:
    """Cached positions data for non-blocking UI access."""
    positions_df: pd.DataFrame = field(default_factory=pd.DataFrame)
    available_symbols: List[str] = field(default_factory=list)
    last_update_time: float = 0.0


@dataclass
class PricesData:
    """Cached prices for non-blocking UI access."""
    prices_map: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    last_update_time: float = 0.0


# Type for state change observers
StateObserver = Callable[[str, Any, Any], None]


class StateStore:
    """Thread-safe centralized state store.
    
    Provides:
    - Atomic state updates
    - Observable pattern for change notifications
    - Separation of business state from UI state
    - Safe access from multiple threads
    
    Example:
        store = StateStore()
        
        # Update from background thread
        store.update_profit_data(ProfitData(current_profit=100.0))
        
        # Read from UI thread
        profit = store.get_profit_data()
        
        # Observe changes
        def on_change(key, old, new):
            print(f"{key} changed from {old} to {new}")
        store.add_observer(on_change)
    """
    
    _instance: Optional['StateStore'] = None
    _instance_lock = threading.Lock()
    
    def __new__(cls) -> 'StateStore':
        """Singleton pattern for global state access."""
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance._initialized = False
            return cls._instance
    
    def __init__(self):
        if self._initialized:
            return
        
        self._lock = threading.RLock()
        self._profit_data = ProfitData()
        self._account_data = AccountData()
        self._automation_state = AutomationState()
        self._positions_data = PositionsData()
        self._prices_data = PricesData()
        self._observers: List[StateObserver] = []
        self._update_counts: Dict[str, int] = {}
        self._initialized = True
    
    # -------------------------------------------------------------------------
    # Profit Data
    # -------------------------------------------------------------------------
    
    def get_profit_data(self) -> ProfitData:
        """Get current profit data snapshot.
        
        Returns an immutable copy safe for use in UI.
        Note: profit_history and equity_history are returned as TUPLES (immutable)
        to avoid copying 300+ elements on every read.
        """
        with self._lock:
            # Return tuples for history - immutable and no copy needed
            return ProfitData(
                current_profit=self._profit_data.current_profit,
                max_profit=self._profit_data.max_profit,
                min_profit=self._profit_data.min_profit,
                profit_history=tuple(self._profit_data.profit_history),  # Immutable tuple
                equity_history=tuple(self._profit_data.equity_history),  # Immutable tuple
                last_update_time=self._profit_data.last_update_time,
                new_max=self._profit_data.new_max,
                new_min=self._profit_data.new_min
            )
    
    def update_profit_data(
        self,
        current_profit: Optional[float] = None,
        max_profit: Optional[float] = None,
        min_profit: Optional[float] = None,
        profit_history: Optional[List[float]] = None,
        equity_history: Optional[List[float]] = None,
        new_max: bool = False,
        new_min: bool = False
    ) -> None:
        """Update profit data atomically.
        
        Only provided values are updated; None values are ignored.
        """
        with self._lock:
            old_data = self.get_profit_data()
            
            if current_profit is not None:
                self._profit_data.current_profit = current_profit
            if max_profit is not None:
                self._profit_data.max_profit = max_profit
            if min_profit is not None:
                self._profit_data.min_profit = min_profit
            if profit_history is not None:
                self._profit_data.profit_history = list(profit_history)
            if equity_history is not None:
                self._profit_data.equity_history = list(equity_history)
            
            self._profit_data.new_max = new_max
            self._profit_data.new_min = new_min
            self._profit_data.last_update_time = time.time()
            
            self._increment_update_count('profit_data')
            self._notify_observers('profit_data', old_data, self.get_profit_data())
    
    def get_profit_data_age(self) -> float:
        """Get seconds since last profit data update."""
        with self._lock:
            if self._profit_data.last_update_time == 0:
                return float('inf')
            return time.time() - self._profit_data.last_update_time
    
    # -------------------------------------------------------------------------
    # Account Data
    # -------------------------------------------------------------------------
    
    def get_account_data(self) -> AccountData:
        """Get current account data snapshot."""
        with self._lock:
            return AccountData(
                balance=self._account_data.balance,
                equity=self._account_data.equity,
                margin=self._account_data.margin,
                free_margin=self._account_data.free_margin,
                margin_level=self._account_data.margin_level,
                credit=self._account_data.credit,
                total_swap=self._account_data.total_swap,
                currency=self._account_data.currency,
                leverage=self._account_data.leverage,
                server=self._account_data.server,
                last_update_time=self._account_data.last_update_time
            )
    
    def update_account_data(
        self,
        balance: Optional[float] = None,
        equity: Optional[float] = None,
        margin: Optional[float] = None,
        free_margin: Optional[float] = None,
        margin_level: Optional[float] = None,
        credit: Optional[float] = None,
        total_swap: Optional[float] = None,
        currency: Optional[str] = None,
        leverage: Optional[int] = None,
        server: Optional[str] = None
    ) -> None:
        """Update account data atomically."""
        with self._lock:
            old_data = self.get_account_data()
            
            if balance is not None:
                self._account_data.balance = balance
            if equity is not None:
                self._account_data.equity = equity
            if margin is not None:
                self._account_data.margin = margin
            if free_margin is not None:
                self._account_data.free_margin = free_margin
            if margin_level is not None:
                self._account_data.margin_level = margin_level
            if credit is not None:
                self._account_data.credit = credit
            if total_swap is not None:
                self._account_data.total_swap = total_swap
            if currency is not None:
                self._account_data.currency = currency
            if leverage is not None:
                self._account_data.leverage = leverage
            if server is not None:
                self._account_data.server = server
            
            self._account_data.last_update_time = time.time()
            
            self._increment_update_count('account_data')
            self._notify_observers('account_data', old_data, self.get_account_data())
    
    # -------------------------------------------------------------------------
    # Automation State
    # -------------------------------------------------------------------------
    
    def get_automation_state(self) -> AutomationState:
        """Get current automation state."""
        with self._lock:
            return AutomationState(
                stop_loss_enabled=self._automation_state.stop_loss_enabled,
                stop_loss_value=self._automation_state.stop_loss_value,
                stop_loss_triggered=self._automation_state.stop_loss_triggered,
                take_profit_enabled=self._automation_state.take_profit_enabled,
                take_profit_value=self._automation_state.take_profit_value,
                take_profit_triggered=self._automation_state.take_profit_triggered
            )
    
    def update_automation_state(
        self,
        stop_loss_enabled: Optional[bool] = None,
        stop_loss_value: Optional[float] = None,
        stop_loss_triggered: Optional[bool] = None,
        take_profit_enabled: Optional[bool] = None,
        take_profit_value: Optional[float] = None,
        take_profit_triggered: Optional[bool] = None
    ) -> None:
        """Update automation state atomically."""
        with self._lock:
            old_state = self.get_automation_state()
            
            if stop_loss_enabled is not None:
                self._automation_state.stop_loss_enabled = stop_loss_enabled
            if stop_loss_value is not None:
                self._automation_state.stop_loss_value = stop_loss_value
            if stop_loss_triggered is not None:
                self._automation_state.stop_loss_triggered = stop_loss_triggered
            if take_profit_enabled is not None:
                self._automation_state.take_profit_enabled = take_profit_enabled
            if take_profit_value is not None:
                self._automation_state.take_profit_value = take_profit_value
            if take_profit_triggered is not None:
                self._automation_state.take_profit_triggered = take_profit_triggered
            
            self._increment_update_count('automation_state')
            self._notify_observers('automation_state', old_state, self.get_automation_state())
    
    # -------------------------------------------------------------------------
    # Observers
    # -------------------------------------------------------------------------
    
    def add_observer(self, observer: StateObserver) -> None:
        """Add an observer for state changes.
        
        Observer will be called with (key, old_value, new_value).
        """
        with self._lock:
            if observer not in self._observers:
                self._observers.append(observer)
    
    def remove_observer(self, observer: StateObserver) -> None:
        """Remove a state observer."""
        with self._lock:
            try:
                self._observers.remove(observer)
            except ValueError:
                pass
    
    def _notify_observers(self, key: str, old_value: Any, new_value: Any) -> None:
        """Notify all observers of a state change."""
        observers = list(self._observers)
        
        for observer in observers:
            try:
                observer(key, old_value, new_value)
            except Exception as e:
                logger.error(f"Error in state observer: {e}", exc_info=True)
    
    # -------------------------------------------------------------------------
    # Statistics
    # -------------------------------------------------------------------------
    
    def _increment_update_count(self, key: str) -> None:
        """Increment update counter for a key."""
        self._update_counts[key] = self._update_counts.get(key, 0) + 1
    
    def get_update_count(self, key: str) -> int:
        """Get the number of times a key has been updated."""
        with self._lock:
            return self._update_counts.get(key, 0)
    
    def get_all_update_counts(self) -> Dict[str, int]:
        """Get all update counts."""
        with self._lock:
            return dict(self._update_counts)
    
    # -------------------------------------------------------------------------
    # Utility
    # -------------------------------------------------------------------------
    
    # -------------------------------------------------------------------------
    # Positions Data (for non-blocking UI access)
    # -------------------------------------------------------------------------
    
    def get_positions_data(self) -> PositionsData:
        """Get cached positions data snapshot.
        
        Returns cached positions data for non-blocking UI access.
        The data is updated by the background NotificationService.
        """
        with self._lock:
            return PositionsData(
                positions_df=self._positions_data.positions_df.copy() if not self._positions_data.positions_df.empty else pd.DataFrame(),
                available_symbols=list(self._positions_data.available_symbols),
                last_update_time=self._positions_data.last_update_time
            )
    
    def update_positions_data(
        self,
        positions_df: Optional[pd.DataFrame] = None,
        available_symbols: Optional[List[str]] = None
    ) -> None:
        """Update cached positions data atomically.
        
        Called by NotificationService to cache positions for UI access.
        """
        with self._lock:
            if positions_df is not None:
                self._positions_data.positions_df = positions_df.copy() if not positions_df.empty else pd.DataFrame()
                # Extract available symbols from positions
                if not positions_df.empty and 'symbol' in positions_df.columns:
                    self._positions_data.available_symbols = sorted(positions_df['symbol'].unique().tolist())
                else:
                    self._positions_data.available_symbols = []
            
            if available_symbols is not None:
                self._positions_data.available_symbols = list(available_symbols)
            
            self._positions_data.last_update_time = time.time()
            self._increment_update_count('positions_data')
    
    def get_positions_data_age(self) -> float:
        """Get seconds since last positions data update."""
        with self._lock:
            if self._positions_data.last_update_time == 0:
                return float('inf')
            return time.time() - self._positions_data.last_update_time
    
    # -------------------------------------------------------------------------
    # Prices Data (for non-blocking UI access in SignalsService)
    # -------------------------------------------------------------------------
    
    def get_prices_data(self) -> PricesData:
        """Get cached prices data snapshot.
        
        Returns cached prices for non-blocking UI access.
        The data is updated by the background NotificationService.
        """
        with self._lock:
            return PricesData(
                prices_map=dict(self._prices_data.prices_map),  # Shallow copy
                last_update_time=self._prices_data.last_update_time
            )
    
    def update_prices_data(
        self,
        prices_map: Optional[Dict[str, Dict[str, Any]]] = None
    ) -> None:
        """Update cached prices data atomically.
        
        Called by NotificationService to cache prices for UI access.
        """
        with self._lock:
            if prices_map is not None:
                self._prices_data.prices_map = dict(prices_map)
            
            self._prices_data.last_update_time = time.time()
            self._increment_update_count('prices_data')
    
    def get_prices_data_age(self) -> float:
        """Get seconds since last prices data update."""
        with self._lock:
            if self._prices_data.last_update_time == 0:
                return float('inf')
            return time.time() - self._prices_data.last_update_time
    
    # -------------------------------------------------------------------------
    # Utility
    # -------------------------------------------------------------------------
    
    def reset(self) -> None:
        """Reset all state to defaults. Use with caution."""
        with self._lock:
            self._profit_data = ProfitData()
            self._account_data = AccountData()
            self._automation_state = AutomationState()
            self._positions_data = PositionsData()
            self._prices_data = PricesData()
            self._update_counts.clear()
            logger.info("StateStore reset to defaults")



def get_state_store() -> StateStore:
    """Get the singleton StateStore instance."""
    return StateStore()






