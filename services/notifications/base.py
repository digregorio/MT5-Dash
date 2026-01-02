"""Base Notification Provider

Abstract base class defining the interface for all notification providers.
"""

from abc import ABC, abstractmethod
from typing import Any, Dict, Optional
import logging

logger = logging.getLogger(__name__)


class NotificationProvider(ABC):
    """Abstract base class for notification providers.
    
    All notification channels (Desktop, Sound, Email, Ntfy) must implement
    this interface to ensure consistent behavior across the system.
    """
    
    def __init__(self, enabled: bool = True):
        """Initialize the provider.
        
        Args:
            enabled: Whether this provider is enabled by default.
        """
        self._enabled = enabled
    
    @property
    def enabled(self) -> bool:
        """Check if this provider is currently enabled."""
        return self._enabled
    
    @enabled.setter
    def enabled(self, value: bool):
        """Enable or disable this provider."""
        self._enabled = value
    
    @property
    @abstractmethod
    def name(self) -> str:
        """Return the provider name for logging and identification."""
        pass
    
    @abstractmethod
    def send(self, title: str, message: str, **kwargs) -> bool:
        """Send a notification.
        
        Args:
            title: Notification title/subject.
            message: Notification body/content.
            **kwargs: Provider-specific options (priority, tags, sound type, etc.)
        
        Returns:
            True if notification was sent successfully, False otherwise.
        """
        pass
    
    def is_available(self) -> bool:
        """Check if this provider is available on the current system.
        
        Override in subclasses to check for platform-specific dependencies.
        
        Returns:
            True if provider can be used, False otherwise.
        """
        return True
    
    def _log_send(self, title: str, success: bool, error: Optional[str] = None):
        """Log notification send attempt."""
        if success:
            logger.info(f"[{self.name}] Notification sent: {title}")
        else:
            logger.warning(f"[{self.name}] Notification failed: {title}. Error: {error}")
