"""Sound Notification Provider

Handles audio alerts with configurable patterns and throttling.
"""

import logging
import time

from services.notifications.base import NotificationProvider
from services.notifications import sound_log

logger = logging.getLogger(__name__)


# Sound pattern constants. These names are also the persisted sound_settings
# keys, so changing one requires a migration in data_storage/alerts_config.
SOUND_DEFAULT = "default"
SOUND_TP_HIT = "tp_hit"
SOUND_SL_HIT = "sl_hit"
SOUND_MAX_PROFIT = "new_max_profit"
SOUND_MIN_PROFIT = "new_min_profit"
SOUND_CROSS_ZERO_UP = "profit_cross_zero_up"
SOUND_CROSS_ZERO_DOWN = "profit_cross_zero_down"
SOUND_ALL_POSITIONS_CLOSED_PROFIT = "all_positions_closed_profit"
SOUND_ALL_POSITIONS_CLOSED_LOSS = "all_positions_closed_loss"
SOUND_WITHDRAWAL_REMINDER = "withdrawal_reminder"

# These sounds are complete melodic sequences: frequency/duration settings do
# not apply to them. Keeping the set in one place prevents the API/UI from
# pretending that those fields can customize a sequence.
PATTERN_SOUND_TYPES = frozenset({
    SOUND_TP_HIT,
    SOUND_SL_HIT,
    SOUND_MAX_PROFIT,
    SOUND_MIN_PROFIT,
    SOUND_CROSS_ZERO_UP,
    SOUND_CROSS_ZERO_DOWN,
    SOUND_ALL_POSITIONS_CLOSED_PROFIT,
    SOUND_ALL_POSITIONS_CLOSED_LOSS,
    SOUND_WITHDRAWAL_REMINDER,
})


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
                - frequency: Custom frequency in Hz (37-32767); ignored by
                  melodic pattern types.
                - duration: Custom duration in ms (50-5000); ignored by
                  melodic pattern types.
        
        Returns:
            True if sound was played successfully.
        """
        if not self.enabled:
            sound_log.log_sound("default", source="dashboard", outcome="disabled",
                                detail="sound alerts disabled; request suppressed")
            return False
        if not kwargs.get('alert_type'):
            logger.warning("Blocked sound request without an event type")
            return False
        
        # Throttle check
        current_time = time.time()
        time_since_last = current_time - self._last_sound_time
        if time_since_last < self._throttle_seconds:
            sound_log.log_sound(
                kwargs.get('alert_type', SOUND_DEFAULT),
                source="dashboard",
                outcome="throttled",
                detail=f"{time_since_last:.2f}s since last (min: {self._throttle_seconds}s)",
                throttle=self._throttle_seconds - time_since_last,
            )
            return False
        
        # Update last sound time before playing. Patterns are synchronous, so
        # this also prevents overlapping sounds from concurrent alert paths.
        self._last_sound_time = current_time
        
        alert_type = kwargs.get('alert_type', SOUND_DEFAULT)
        frequency = kwargs.get('frequency', 1000)
        duration = kwargs.get('duration', 500)
        detail = f"freq={frequency}Hz dur={duration}ms" if alert_type == SOUND_DEFAULT else ""

        played = self._play_sound(alert_type, frequency, duration)
        sound_log.log_sound(alert_type, source="dashboard",
                            outcome="played" if played else "failed", detail=detail)
        return played
    
    def _play_sound(self, alert_type: str, frequency: int, duration: int) -> bool:
        """Play a fixed melodic pattern or a configurable single beep."""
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
                
            elif alert_type == SOUND_TP_HIT:
                # Cash register "ka-ching": two metallic dings + final coin ring.
                # (2093=C7, 2637=E7, 3136=G7) — high, short, unmistakably "money".
                winsound.Beep(2093, 70)   # ding 1
                time.sleep(0.03)
                winsound.Beep(2637, 70)   # ding 2
                time.sleep(0.04)
                winsound.Beep(3136, 320)  # coin ring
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

            elif alert_type == SOUND_ALL_POSITIONS_CLOSED_PROFIT:
                # Victory fanfare: rising major arpeggio with a final flourish.
                winsound.Beep(523, 110)   # C5
                winsound.Beep(659, 110)   # E5
                winsound.Beep(784, 110)   # G5
                winsound.Beep(1046, 180)  # C6
                time.sleep(0.05)
                winsound.Beep(1318, 120)  # E6
                winsound.Beep(1568, 320)  # G6
                return True

            elif alert_type == SOUND_ALL_POSITIONS_CLOSED_LOSS:
                # Sad descending cadence, audibly different from SL/min loss.
                winsound.Beep(392, 200)   # G4
                winsound.Beep(330, 200)   # E4
                winsound.Beep(262, 260)   # C4
                time.sleep(0.06)
                winsound.Beep(196, 500)   # G3
                return True

            elif alert_type == SOUND_WITHDRAWAL_REMINDER:
                # Cash register, twice, then a long high ring: "money is still
                # here — go withdraw it". Deliberately distinct from the TP
                # ka-ching (single, higher) so the two are never confused.
                winsound.Beep(1568, 90)   # G6
                time.sleep(0.04)
                winsound.Beep(2093, 90)   # C7
                time.sleep(0.18)
                winsound.Beep(1568, 90)   # G6
                time.sleep(0.04)
                winsound.Beep(2093, 90)   # C7
                time.sleep(0.05)
                winsound.Beep(2637, 450)  # E7 — long ring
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
