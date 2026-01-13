"""Metrics Service - Observability and diagnostics.

Provides internal metrics for debugging performance issues
and understanding system health at a glance.
"""

from __future__ import annotations

import logging
import statistics
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Dict, List, Optional

from services.circuit_breaker import CircuitBreakerRegistry, CircuitState

logger = logging.getLogger(__name__)


@dataclass
class LatencyMetric:
    """Single latency measurement."""
    operation: str
    duration_ms: float
    timestamp: float
    success: bool


@dataclass
class Diagnostics:
    """Complete diagnostic snapshot."""
    # Connection status
    mt5_connected: bool
    
    # Polling metrics
    poll_count: int
    last_poll_timestamp: float
    data_age_seconds: float
    polls_per_minute: float
    
    # Latency metrics
    mt5_latency_avg_ms: float
    mt5_latency_p95_ms: float
    mt5_latency_max_ms: float
    
    # Error metrics
    mt5_error_count: int
    consecutive_errors: int
    last_error: Optional[str]
    last_error_time: Optional[float]
    
    # Circuit breaker
    circuit_state: str
    circuit_failure_count: int
    
    # Background service
    background_service_running: bool
    background_check_interval: float
    
    # Memory (update counts)
    profit_updates: int
    account_updates: int


class MetricsService:
    """Centralized metrics collection and diagnostics.
    
    Thread-safe service for collecting, aggregating, and reporting
    system metrics for observability.
    
    Example:
        metrics = MetricsService()
        
        # Record operations
        with metrics.measure_latency("get_profit"):
            result = mt5_service.get_global_profit()
        
        # Or manually
        start = time.time()
        result = mt5_service.get_account_info()
        metrics.record_latency("get_account", time.time() - start, success=True)
        
        # Get diagnostics
        diag = metrics.get_diagnostics()
        print(f"MT5 latency: {diag.mt5_latency_avg_ms:.2f}ms")
    """
    
    _instance: Optional['MetricsService'] = None
    _instance_lock = threading.Lock()
    
    def __new__(cls) -> 'MetricsService':
        """Singleton pattern."""
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance._initialized = False
            return cls._instance
    
    def __init__(self):
        if self._initialized:
            return
        
        self._lock = threading.RLock()
        
        # Polling metrics
        self._poll_count = 0
        self._poll_timestamps: Deque[float] = deque(maxlen=60)  # Last 60 polls
        self._last_poll_time = 0.0
        self._last_successful_poll_time = 0.0
        
        # Latency tracking (keep last 100 measurements per operation)
        self._latencies: Dict[str, Deque[LatencyMetric]] = {}
        self._max_latency_samples = 100
        
        # Error tracking
        self._error_count = 0
        self._consecutive_errors = 0
        self._last_error: Optional[str] = None
        self._last_error_time: Optional[float] = None
        
        # Connection status
        self._mt5_connected = False
        
        # Background service status
        self._background_service_running = False
        self._background_check_interval = 0.5
        
        # Update counts (from StateStore integration)
        self._profit_updates = 0
        self._account_updates = 0
        
        self._initialized = True
    
    # -------------------------------------------------------------------------
    # Polling Metrics
    # -------------------------------------------------------------------------
    
    def record_poll(self, success: bool = True) -> None:
        """Record a poll cycle."""
        with self._lock:
            now = time.time()
            self._poll_count += 1
            self._last_poll_time = now
            self._poll_timestamps.append(now)
            
            if success:
                self._last_successful_poll_time = now
                self._consecutive_errors = 0
            else:
                self._consecutive_errors += 1
    
    def get_poll_count(self) -> int:
        """Get total poll count."""
        with self._lock:
            return self._poll_count
    
    def get_polls_per_minute(self) -> float:
        """Calculate polls per minute based on recent activity."""
        with self._lock:
            if len(self._poll_timestamps) < 2:
                return 0.0
            
            oldest = self._poll_timestamps[0]
            newest = self._poll_timestamps[-1]
            duration = newest - oldest
            
            if duration <= 0:
                return 0.0
            
            return (len(self._poll_timestamps) - 1) / duration * 60
    
    def get_data_age(self) -> float:
        """Get seconds since last successful data update."""
        with self._lock:
            if self._last_successful_poll_time == 0:
                return float('inf')
            return time.time() - self._last_successful_poll_time
    
    # -------------------------------------------------------------------------
    # Latency Metrics
    # -------------------------------------------------------------------------
    
    def record_latency(
        self, 
        operation: str, 
        duration_seconds: float, 
        success: bool = True
    ) -> None:
        """Record a latency measurement.
        
        Args:
            operation: Name of the operation (e.g., "get_profit", "get_positions")
            duration_seconds: Duration in seconds
            success: Whether the operation succeeded
        """
        with self._lock:
            if operation not in self._latencies:
                self._latencies[operation] = deque(maxlen=self._max_latency_samples)
            
            metric = LatencyMetric(
                operation=operation,
                duration_ms=duration_seconds * 1000,
                timestamp=time.time(),
                success=success
            )
            self._latencies[operation].append(metric)
    
    def measure_latency(self, operation: str):
        """Context manager for measuring operation latency.
        
        Example:
            with metrics.measure_latency("get_profit"):
                result = mt5.get_global_profit()
        """
        return _LatencyContext(self, operation)
    
    def get_latency_stats(self, operation: str) -> Dict[str, float]:
        """Get latency statistics for an operation.
        
        Returns dict with avg, p50, p95, p99, max in milliseconds.
        """
        with self._lock:
            metrics = self._latencies.get(operation, deque())
            if not metrics:
                return {"avg": 0, "p50": 0, "p95": 0, "p99": 0, "max": 0}
            
            durations = [m.duration_ms for m in metrics]
            sorted_durations = sorted(durations)
            n = len(sorted_durations)
            
            return {
                "avg": statistics.mean(durations),
                "p50": sorted_durations[n // 2],
                "p95": sorted_durations[int(n * 0.95)] if n >= 20 else sorted_durations[-1],
                "p99": sorted_durations[int(n * 0.99)] if n >= 100 else sorted_durations[-1],
                "max": max(durations)
            }
    
    def get_mt5_latency_stats(self) -> Dict[str, float]:
        """Get aggregated latency stats for all MT5 operations."""
        with self._lock:
            all_durations = []
            for op, metrics in self._latencies.items():
                if op.startswith("mt5_") or op in ("get_profit", "get_account", "get_positions"):
                    all_durations.extend(m.duration_ms for m in metrics)
            
            if not all_durations:
                return {"avg": 0, "p95": 0, "max": 0}
            
            sorted_d = sorted(all_durations)
            n = len(sorted_d)
            
            return {
                "avg": statistics.mean(all_durations),
                "p95": sorted_d[int(n * 0.95)] if n >= 20 else sorted_d[-1],
                "max": max(all_durations)
            }
    
    # -------------------------------------------------------------------------
    # Error Tracking
    # -------------------------------------------------------------------------
    
    def record_error(self, error_message: str) -> None:
        """Record an error occurrence."""
        with self._lock:
            self._error_count += 1
            self._consecutive_errors += 1
            self._last_error = error_message
            self._last_error_time = time.time()
    
    def clear_errors(self) -> None:
        """Clear consecutive error count (on success)."""
        with self._lock:
            self._consecutive_errors = 0
    
    # -------------------------------------------------------------------------
    # Status Updates
    # -------------------------------------------------------------------------
    
    def set_mt5_connected(self, connected: bool) -> None:
        """Update MT5 connection status."""
        with self._lock:
            self._mt5_connected = connected
    
    def set_background_service_status(
        self, 
        running: bool, 
        check_interval: float = 0.5
    ) -> None:
        """Update background service status."""
        with self._lock:
            self._background_service_running = running
            self._background_check_interval = check_interval
    
    def increment_profit_updates(self) -> None:
        """Increment profit update counter."""
        with self._lock:
            self._profit_updates += 1
    
    def increment_account_updates(self) -> None:
        """Increment account update counter."""
        with self._lock:
            self._account_updates += 1
    
    # -------------------------------------------------------------------------
    # Diagnostics
    # -------------------------------------------------------------------------
    
    def get_diagnostics(self) -> Diagnostics:
        """Get complete diagnostic snapshot.
        
        This is the main method for UI display and debugging.
        """
        with self._lock:
            mt5_stats = self.get_mt5_latency_stats()
            
            # Get circuit breaker state
            try:
                cb_registry = CircuitBreakerRegistry()
                mt5_cb = cb_registry.get("mt5")
                if mt5_cb:
                    cb_stats = mt5_cb.get_stats()
                    circuit_state = cb_stats.state.value
                    circuit_failures = cb_stats.failure_count
                else:
                    circuit_state = "unknown"
                    circuit_failures = 0
            except Exception:
                circuit_state = "unknown"
                circuit_failures = 0
            
            return Diagnostics(
                mt5_connected=self._mt5_connected,
                poll_count=self._poll_count,
                last_poll_timestamp=self._last_poll_time,
                data_age_seconds=self.get_data_age(),
                polls_per_minute=self.get_polls_per_minute(),
                mt5_latency_avg_ms=mt5_stats["avg"],
                mt5_latency_p95_ms=mt5_stats["p95"],
                mt5_latency_max_ms=mt5_stats["max"],
                mt5_error_count=self._error_count,
                consecutive_errors=self._consecutive_errors,
                last_error=self._last_error,
                last_error_time=self._last_error_time,
                circuit_state=circuit_state,
                circuit_failure_count=circuit_failures,
                background_service_running=self._background_service_running,
                background_check_interval=self._background_check_interval,
                profit_updates=self._profit_updates,
                account_updates=self._account_updates
            )
    
    def get_diagnostics_dict(self) -> Dict:
        """Get diagnostics as a dictionary for JSON display."""
        diag = self.get_diagnostics()
        return {
            "MT5": "connected" if diag.mt5_connected else "disconnected",
            "Data poll": f"{diag.poll_count} runs",
            "Age": f"{diag.data_age_seconds:.1f}s",
            "Polls/min": f"{diag.polls_per_minute:.1f}",
            "Latency (avg)": f"{diag.mt5_latency_avg_ms:.3f}ms",
            "Latency (p95)": f"{diag.mt5_latency_p95_ms:.3f}ms",
            "Errors": diag.mt5_error_count,
            "Consecutive errors": diag.consecutive_errors,
            "Circuit": diag.circuit_state,
            "Background service": "running" if diag.background_service_running else "stopped",
            "Check interval": f"{diag.background_check_interval}s"
        }
    
    def reset(self) -> None:
        """Reset all metrics. Use with caution."""
        with self._lock:
            self._poll_count = 0
            self._poll_timestamps.clear()
            self._last_poll_time = 0.0
            self._last_successful_poll_time = 0.0
            self._latencies.clear()
            self._error_count = 0
            self._consecutive_errors = 0
            self._last_error = None
            self._last_error_time = None
            self._profit_updates = 0
            self._account_updates = 0
            logger.info("MetricsService reset")


class _LatencyContext:
    """Context manager for measuring latency."""
    
    def __init__(self, metrics: MetricsService, operation: str):
        self._metrics = metrics
        self._operation = operation
        self._start_time = 0.0
        self._success = True
    
    def __enter__(self):
        self._start_time = time.time()
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        duration = time.time() - self._start_time
        success = exc_type is None
        self._metrics.record_latency(self._operation, duration, success)
        return False  # Don't suppress exceptions


def get_metrics_service() -> MetricsService:
    """Get the singleton MetricsService instance."""
    return MetricsService()






