"""Circuit Breaker Pattern - Prevents cascading failures from MT5.

Implements the circuit breaker pattern with three states:
- CLOSED: Normal operation, requests pass through
- OPEN: Circuit is tripped, requests fail fast
- HALF_OPEN: Testing if service has recovered

This prevents the system from repeatedly trying failed operations
and allows graceful degradation.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Optional, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar('T')


class CircuitState(Enum):
    """Circuit breaker states."""
    CLOSED = "closed"      # Normal operation
    OPEN = "open"          # Failing fast
    HALF_OPEN = "half_open"  # Testing recovery


@dataclass
class CircuitBreakerStats:
    """Statistics about circuit breaker operation."""
    state: CircuitState
    failure_count: int
    success_count: int
    last_failure_time: Optional[float]
    last_success_time: Optional[float]
    total_failures: int
    total_successes: int
    time_in_current_state: float


class CircuitBreaker:
    """Thread-safe circuit breaker for protecting external service calls.
    
    Usage:
        cb = CircuitBreaker(failure_threshold=3, recovery_timeout=30.0)
        
        # Wrap calls to external service
        result = cb.call(lambda: mt5_service.get_global_profit())
        
        # Or check state before calling
        if cb.is_available():
            result = mt5_service.get_global_profit()
            cb.record_success()
        else:
            # Use cached value or skip
            pass
    
    Args:
        failure_threshold: Number of consecutive failures before opening circuit
        recovery_timeout: Seconds to wait before testing recovery
        success_threshold: Successes needed in half-open to close circuit
        name: Name for logging purposes
    """
    
    def __init__(
        self,
        failure_threshold: int = 3,
        recovery_timeout: float = 30.0,
        success_threshold: int = 1,
        name: str = "default"
    ):
        self._failure_threshold = failure_threshold
        self._recovery_timeout = recovery_timeout
        self._success_threshold = success_threshold
        self._name = name
        
        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._success_count = 0
        self._last_failure_time: Optional[float] = None
        self._last_success_time: Optional[float] = None
        self._state_changed_at = time.time()
        
        # Statistics
        self._total_failures = 0
        self._total_successes = 0
        
        self._lock = threading.RLock()
        
        # Callbacks for state changes
        self._on_state_change: Optional[Callable[[CircuitState, CircuitState], None]] = None
    
    @property
    def state(self) -> CircuitState:
        """Current circuit state."""
        with self._lock:
            self._check_state_transition()
            return self._state
    
    @property
    def is_closed(self) -> bool:
        """True if circuit is closed (normal operation)."""
        return self.state == CircuitState.CLOSED
    
    @property
    def is_open(self) -> bool:
        """True if circuit is open (failing fast)."""
        return self.state == CircuitState.OPEN
    
    def is_available(self) -> bool:
        """Check if the circuit allows requests.
        
        Returns True if CLOSED or HALF_OPEN.
        """
        state = self.state
        return state in (CircuitState.CLOSED, CircuitState.HALF_OPEN)
    
    def call(self, func: Callable[[], T], fallback: Optional[T] = None) -> Optional[T]:
        """Execute a function with circuit breaker protection.
        
        Args:
            func: Function to execute
            fallback: Value to return if circuit is open
            
        Returns:
            Result of func, or fallback if circuit is open
            
        Raises:
            Exception from func if it fails and circuit is closed
        """
        if not self.is_available():
            logger.debug(f"Circuit {self._name} is OPEN, returning fallback")
            return fallback
        
        try:
            result = func()
            self.record_success()
            return result
        except Exception as e:
            self.record_failure()
            if self.state == CircuitState.OPEN:
                logger.warning(f"Circuit {self._name} opened after failure: {e}")
                return fallback
            raise
    
    def record_success(self) -> None:
        """Record a successful operation."""
        with self._lock:
            self._last_success_time = time.time()
            self._total_successes += 1
            
            if self._state == CircuitState.HALF_OPEN:
                self._success_count += 1
                if self._success_count >= self._success_threshold:
                    self._transition_to(CircuitState.CLOSED)
            elif self._state == CircuitState.CLOSED:
                # Reset failure count on success
                self._failure_count = 0
    
    def record_failure(self) -> None:
        """Record a failed operation."""
        with self._lock:
            self._last_failure_time = time.time()
            self._total_failures += 1
            self._failure_count += 1
            
            if self._state == CircuitState.HALF_OPEN:
                # Any failure in half-open goes back to open
                self._transition_to(CircuitState.OPEN)
            elif self._state == CircuitState.CLOSED:
                if self._failure_count >= self._failure_threshold:
                    self._transition_to(CircuitState.OPEN)
    
    def reset(self) -> None:
        """Manually reset the circuit to closed state."""
        with self._lock:
            self._transition_to(CircuitState.CLOSED)
            self._failure_count = 0
            self._success_count = 0
    
    def force_open(self) -> None:
        """Manually open the circuit."""
        with self._lock:
            self._transition_to(CircuitState.OPEN)
    
    def get_stats(self) -> CircuitBreakerStats:
        """Get current circuit breaker statistics."""
        with self._lock:
            return CircuitBreakerStats(
                state=self._state,
                failure_count=self._failure_count,
                success_count=self._success_count,
                last_failure_time=self._last_failure_time,
                last_success_time=self._last_success_time,
                total_failures=self._total_failures,
                total_successes=self._total_successes,
                time_in_current_state=time.time() - self._state_changed_at
            )
    
    def set_state_change_callback(
        self, 
        callback: Callable[[CircuitState, CircuitState], None]
    ) -> None:
        """Set callback for state changes.
        
        Args:
            callback: Function called with (old_state, new_state)
        """
        self._on_state_change = callback
    
    def _check_state_transition(self) -> None:
        """Check if state should transition based on timeout."""
        if self._state == CircuitState.OPEN:
            if self._last_failure_time is not None:
                elapsed = time.time() - self._last_failure_time
                if elapsed >= self._recovery_timeout:
                    self._transition_to(CircuitState.HALF_OPEN)
    
    def _transition_to(self, new_state: CircuitState) -> None:
        """Transition to a new state."""
        if self._state == new_state:
            return
        
        old_state = self._state
        self._state = new_state
        self._state_changed_at = time.time()
        
        if new_state == CircuitState.CLOSED:
            self._failure_count = 0
            self._success_count = 0
        elif new_state == CircuitState.HALF_OPEN:
            self._success_count = 0
        
        logger.info(f"Circuit {self._name}: {old_state.value} -> {new_state.value}")
        
        if self._on_state_change:
            try:
                self._on_state_change(old_state, new_state)
            except Exception as e:
                logger.error(f"Error in circuit state change callback: {e}")


class CircuitBreakerRegistry:
    """Registry for managing multiple circuit breakers.
    
    Provides a centralized way to access circuit breakers by name.
    """
    
    _instance: Optional['CircuitBreakerRegistry'] = None
    _lock = threading.Lock()
    
    def __new__(cls) -> 'CircuitBreakerRegistry':
        with cls._lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance._breakers: Dict[str, CircuitBreaker] = {}
                cls._instance._breaker_lock = threading.RLock()
            return cls._instance
    
    def get_or_create(
        self,
        name: str,
        failure_threshold: int = 3,
        recovery_timeout: float = 30.0
    ) -> CircuitBreaker:
        """Get an existing circuit breaker or create a new one.
        
        Args:
            name: Unique name for the circuit breaker
            failure_threshold: Failures before opening (used only on creation)
            recovery_timeout: Recovery timeout in seconds (used only on creation)
            
        Returns:
            The circuit breaker instance
        """
        with self._breaker_lock:
            if name not in self._breakers:
                self._breakers[name] = CircuitBreaker(
                    failure_threshold=failure_threshold,
                    recovery_timeout=recovery_timeout,
                    name=name
                )
            return self._breakers[name]
    
    def get(self, name: str) -> Optional[CircuitBreaker]:
        """Get a circuit breaker by name."""
        with self._breaker_lock:
            return self._breakers.get(name)
    
    def get_all_stats(self) -> Dict[str, CircuitBreakerStats]:
        """Get statistics for all circuit breakers."""
        with self._breaker_lock:
            return {
                name: breaker.get_stats()
                for name, breaker in self._breakers.items()
            }


# Convenience function for getting the default MT5 circuit breaker
def get_mt5_circuit_breaker() -> CircuitBreaker:
    """Get the circuit breaker for MT5 operations."""
    return CircuitBreakerRegistry().get_or_create(
        name="mt5",
        failure_threshold=3,
        recovery_timeout=10.0
    )






