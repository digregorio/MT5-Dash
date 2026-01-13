"""Event System - Lightweight pub/sub for decoupling components.

This module provides typed events and an EventManager for loose coupling
between the background profit service and UI/alert consumers.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Dict, List, Literal, Optional

logger = logging.getLogger(__name__)


class EventType(Enum):
    """Enumeration of all event types in the system."""
    PROFIT_UPDATED = "profit_updated"
    SLTP_TRIGGERED = "sltp_triggered"
    CIRCUIT_STATE_CHANGED = "circuit_state_changed"
    MT5_ERROR = "mt5_error"
    MT5_RECONNECTED = "mt5_reconnected"


@dataclass(frozen=True)
class ProfitUpdatedEvent:
    """Event fired when profit data is updated."""
    current_profit: float
    max_profit: Optional[float]
    min_profit: Optional[float]
    timestamp: float
    new_max: bool = False
    new_min: bool = False
    profit_history: List[float] = field(default_factory=list)
    
    @property
    def event_type(self) -> EventType:
        return EventType.PROFIT_UPDATED


@dataclass(frozen=True)
class SLTPTriggeredEvent:
    """Event fired when Stop Loss or Take Profit is triggered."""
    trigger_type: Literal['stop_loss', 'take_profit']
    current_profit: float
    threshold: float
    result: Dict[str, Any]
    timestamp: float
    
    @property
    def event_type(self) -> EventType:
        return EventType.SLTP_TRIGGERED


@dataclass(frozen=True)
class CircuitStateChangedEvent:
    """Event fired when circuit breaker state changes."""
    old_state: str
    new_state: str
    failure_count: int
    timestamp: float
    
    @property
    def event_type(self) -> EventType:
        return EventType.CIRCUIT_STATE_CHANGED


@dataclass(frozen=True)
class MT5ErrorEvent:
    """Event fired when MT5 operation fails."""
    operation: str
    error_message: str
    timestamp: float
    
    @property
    def event_type(self) -> EventType:
        return EventType.MT5_ERROR


@dataclass(frozen=True)
class MT5ReconnectedEvent:
    """Event fired when MT5 connection is restored."""
    timestamp: float
    
    @property
    def event_type(self) -> EventType:
        return EventType.MT5_RECONNECTED


# Type alias for event handlers
EventHandler = Callable[[Any], None]


class EventManager:
    """Thread-safe pub/sub event manager.
    
    Allows components to subscribe to events and publish events
    without direct coupling between publishers and subscribers.
    
    Example:
        event_manager = EventManager()
        
        # Subscribe to profit updates
        def on_profit_update(event: ProfitUpdatedEvent):
            print(f"Profit: {event.current_profit}")
        
        event_manager.subscribe(EventType.PROFIT_UPDATED, on_profit_update)
        
        # Publish event
        event_manager.publish(ProfitUpdatedEvent(
            current_profit=100.0,
            max_profit=150.0,
            min_profit=-50.0,
            timestamp=time.time()
        ))
    """
    
    def __init__(self):
        self._subscribers: Dict[EventType, List[EventHandler]] = {}
        self._lock = threading.RLock()
        self._event_history: List[Any] = []
        self._max_history = 100
    
    def subscribe(self, event_type: EventType, handler: EventHandler) -> None:
        """Subscribe a handler to an event type.
        
        Args:
            event_type: The type of event to subscribe to
            handler: Callable that will be invoked when event is published
        """
        with self._lock:
            if event_type not in self._subscribers:
                self._subscribers[event_type] = []
            if handler not in self._subscribers[event_type]:
                self._subscribers[event_type].append(handler)
                logger.debug(f"Handler subscribed to {event_type.value}")
    
    def unsubscribe(self, event_type: EventType, handler: EventHandler) -> None:
        """Unsubscribe a handler from an event type.
        
        Args:
            event_type: The type of event to unsubscribe from
            handler: The handler to remove
        """
        with self._lock:
            if event_type in self._subscribers:
                try:
                    self._subscribers[event_type].remove(handler)
                    logger.debug(f"Handler unsubscribed from {event_type.value}")
                except ValueError:
                    pass  # Handler wasn't subscribed
    
    def publish(self, event: Any) -> None:
        """Publish an event to all subscribers.
        
        Args:
            event: The event object to publish (must have event_type property)
        """
        event_type = getattr(event, 'event_type', None)
        if event_type is None:
            logger.warning(f"Event {type(event).__name__} has no event_type property")
            return
        
        with self._lock:
            # Store in history
            self._event_history.append(event)
            if len(self._event_history) > self._max_history:
                self._event_history.pop(0)
            
            handlers = self._subscribers.get(event_type, []).copy()
        
        # Call handlers outside the lock to prevent deadlocks
        for handler in handlers:
            try:
                handler(event)
            except Exception as e:
                logger.error(f"Error in event handler for {event_type.value}: {e}", exc_info=True)
    
    def get_last_event(self, event_type: EventType) -> Optional[Any]:
        """Get the most recent event of a specific type.
        
        Args:
            event_type: The type of event to retrieve
            
        Returns:
            The most recent event of that type, or None if none exist
        """
        with self._lock:
            for event in reversed(self._event_history):
                if getattr(event, 'event_type', None) == event_type:
                    return event
        return None
    
    def get_subscriber_count(self, event_type: EventType) -> int:
        """Get the number of subscribers for an event type."""
        with self._lock:
            return len(self._subscribers.get(event_type, []))
    
    def clear_history(self) -> None:
        """Clear the event history."""
        with self._lock:
            self._event_history.clear()






