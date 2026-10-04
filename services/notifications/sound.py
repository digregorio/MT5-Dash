"""Sound Notification Provider

Handles audio alerts with configurable patterns and throttling.
"""

import logging
import time
from typing import Optional

from services.notifications.base import NotificationProvider

logger = logging.getLogger(__name__)


# Sound pattern constants
SOUND_DEFAULT = "default"
SOUND_PROFIT_CROSS_0 = "profit_cross_0"
SOUND_TP_HIT = "tp_hit"
SOUND_SL_HIT = "sl_hit"
SOUND_MAX_PROFIT = "max_profit"
SOUND_MIN_PROFIT = "min_profit"
SOUND_CROSS_ZERO_UP = "zero_cross_up"
SOUND_CROSS_ZERO_DOWN = "zero_cross_down"


class SoundNotificationProvider(NotificationProvider):
    """Sound notification provider using Windows winsound.
    
    Includes global throttling to prevent rapid consecutive sounds.
    """
    
    # Throttle settings
    THROTTLE_SECONDS = 1.0  # Minimum time between consecutive sounds
    
    def __init__(self, enabled: bool = True, throttle_seconds: float = 1.0):
        """Initialize sound notification provider.
        
        Args:
            enabled: Whether sound alerts are enabled.
            throttle_seconds: Minimum time between sounds.
        """
        super().__init__(enabled)
        self._throttle_seconds = throttle_seconds
        self._last_sound_time: float = 0.0
    
    @property
    def name(self) -> str:
        return "Sound"
    
    def send(self, title: str, message: str, **kwargs) -> bool:
        """Play a sound alert.
        
        Args:
            title: Not used for sound (for interface compatibility).
            message: Not used for sound (for interface compatibility).
            **kwargs:
                - alert_type: Sound pattern type (see SOUND_* constants).
                - frequency: Custom frequency in Hz (37-32767).
                - duration: Custom duration in ms (50-5000).
        
        Returns:
            True if sound was played successfully.
        """
        if not self.enabled:
            logger.debug("Sound alerts are disabled")
            return False
        if not kwargs.get('alert_type'):
            logger.warning("Blocked sound request without an event type")
            return False
        
        # Throttle check
        current_time = time.time()
        time_since_last = current_time - self._last_sound_time
        if time_since_last < self._throttle_seconds:
            logger.debug(f"Sound throttled: {time_since_last:.2f}s since last (min: {self._throttle_seconds}s)")
            return False
        
        # Update last sound time before playing. Patterns are synchronous, so
        # this also prevents overlapping sounds from concurrent alert paths.
        self._last_sound_time = current_time
        
        alert_type = kwargs.get('alert_type', SOUND_DEFAULT)
        frequency = kwargs.get('frequency', 1000)
        duration = kwargs.get('duration', 500)
        
        return self._play_sound(alert_type, frequency, duration)
    
    def _play_sound(self, alert_type: str, frequency: int, duration: int) -> bool:
        """Play the sound based on type or custom frequency/duration."""
        try:
            import winsound
            
            # Pattern-based sounds
            if alert_type == SOUND_CROSS_ZERO_UP:
                # Fanfare / Success (Ascending major arpeggio)
                winsound.Beep(523, 100)  # C5
                winsound.Beep(659, 100)  # E5
                winsound.Beep(784, 100)  # G5
                winsound.Beep(1046, 300)  # C6
                return True
                
            elif alert_type == SOUND_CROSS_ZERO_DOWN:
                # Warning / Failure (Descending diminished)
                winsound.Beep(1046, 100)  # C6
                winsound.Beep(740, 100)   # F#5
                winsound.Beep(622, 100)   # D#5
                winsound.Beep(523, 300)   # C5
                return True
                
            elif alert_type == SOUND_PROFIT_CROSS_0:
                # Legacy ascending tone
                winsound.Beep(600, 150)
                time.sleep(0.05)
                winsound.Beep(1000, 300)
                return True
                
            elif alert_type == SOUND_TP_HIT:
                # Cash register / double beep
                winsound.Beep(1500, 100)
                time.sleep(0.05)
                winsound.Beep(2000, 300)
                return True

            elif alert_type == SOUND_SL_HIT:
                # Stop hit / descending double beep (mirrors TP, downward)
                winsound.Beep(900, 150)
                time.sleep(0.05)
                winsound.Beep(500, 300)
                return True

            elif alert_type == SOUND_MAX_PROFIT:
                # Celebratory ascending triad
                winsound.Beep(523, 100)  # C5
                winsound.Beep(659, 100)  # E5
                winsound.Beep(784, 300)  # G5
                return True
                
            elif alert_type == SOUND_MIN_PROFIT:
                # Warning descending tones
                winsound.Beep(400, 300)
                winsound.Beep(300, 300)
                winsound.Beep(200, 500)
                return True
            
            # Standard single beep with custom/default parameters
            frequency = max(37, min(32767, int(frequency)))
            duration = max(50, min(5000, int(duration)))
            
            logger.debug(f"Playing sound: type={alert_type}, freq={frequency}Hz, dur={duration}ms")
            winsound.Beep(frequency, duration)
            return True
            
        except ImportError:
            logger.error("winsound module not available (not on Windows)")
            return False
        except Exception as e:
            logger.error(f"Error playing sound alert: {e}")
            return False
    
    def is_available(self) -> bool:
        """Check if sound is available (Windows only)."""
        try:
            import winsound
            return True
        except ImportError:
            return False
