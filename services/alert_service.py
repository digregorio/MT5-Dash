"""Alert Service - Multi-channel notification system (Refactored)

This service orchestrates alert delivery across multiple notification channels
and manages account monitoring logic.
"""
import logging
import time
from typing import Optional, Dict, Any, List

from config import (
    ENABLE_DESKTOP_NOTIFICATIONS,
    ENABLE_SOUND_ALERTS,
    NTFY_ENABLED,
    NTFY_SERVER,
    NTFY_TOPIC,
    NTFY_PRIORITY,
)
from services.data_storage import DataStorage
from services.notifications import (
    DesktopNotificationProvider,
    SoundNotificationProvider,
    NtfyNotificationProvider,
)
from services.notifications.sound import (
    PATTERN_SOUND_TYPES,
    SOUND_ALL_POSITIONS_CLOSED_LOSS,
    SOUND_ALL_POSITIONS_CLOSED_PROFIT,
    SOUND_CROSS_ZERO_DOWN,
    SOUND_CROSS_ZERO_UP,
    SOUND_DEFAULT,
    SOUND_MAX_PROFIT,
    SOUND_MIN_PROFIT,
    SOUND_SL_HIT,
    SOUND_TP_HIT,
)
from utils.formatters import format_currency

# Re-export sound constants for backward compatibility
__all__ = [
    'AlertService',
    'SOUND_DEFAULT',
    'SOUND_TP_HIT',
    'SOUND_SL_HIT',
    'SOUND_MAX_PROFIT',
    'SOUND_MIN_PROFIT',
    'SOUND_CROSS_ZERO_UP',
    'SOUND_CROSS_ZERO_DOWN',
    'SOUND_ALL_POSITIONS_CLOSED_PROFIT',
    'SOUND_ALL_POSITIONS_CLOSED_LOSS',
]

logger = logging.getLogger(__name__)


class AlertService:
    """Manages alerts and notifications across multiple channels.
    
    This class orchestrates alert delivery using pluggable notification providers
    and handles account monitoring logic (margin, profit thresholds, positions).
    """
    
    def __init__(self, data_storage: Optional[DataStorage] = None):
        """Initialize AlertService with notification providers.
        
        Args:
            data_storage: DataStorage instance (creates new one if not provided).
        """
        self.data_storage = data_storage if data_storage is not None else DataStorage()
        
        # Load configuration
        config = self.data_storage.load_alerts_config()
        alert_settings = config.get('alert_settings', {})
        
        # Initialize notification providers
        self._desktop = DesktopNotificationProvider(
            enabled=alert_settings.get('desktop_enabled', ENABLE_DESKTOP_NOTIFICATIONS)
        )
        self._sound = SoundNotificationProvider(
            enabled=alert_settings.get('sound_enabled', ENABLE_SOUND_ALERTS)
        )
        self._ntfy = NtfyNotificationProvider(
            enabled=alert_settings.get('ntfy_enabled', NTFY_ENABLED),
            server=NTFY_SERVER,
            topic=NTFY_TOPIC,
            default_priority=NTFY_PRIORITY
        )
        
        # Alert history
        self.alert_history: list = self.data_storage.load_alert_history()
        self._history_lock = __import__('threading').RLock()
        
        # Account monitoring state. None means "not seeded yet": the first
        # valid snapshot must not replay every pre-existing position as new.
        self.last_position_count: Optional[int] = None
        self.triggered_financial_alerts = set()
        self.last_all_positions_closed_alert = None
        self.margin_warning_threshold = alert_settings.get('margin_threshold', 200.0)
        
        # Negative margin state tracking
        self.is_margin_negative = False
        self.last_negative_margin_alert = 0.0
        
        # Throttling state
        self._last_max_profit_alert_time: float = 0.0
        self._last_min_profit_alert_time: float = 0.0
        self._last_ntfy_max_profit_time: float = 0.0
        self._last_ntfy_min_profit_time: float = 0.0
        self._last_ntfy_max_profit_value: float = 0.0
        self._last_ntfy_min_profit_value: float = 0.0
        self._ntfy_profit_cooldown: float = 60.0
        self._ntfy_profit_min_change: float = 5.0
    
    # =========================================================================
    # Provider Access Properties (for backward compatibility)
    # =========================================================================
    
    @property
    def enable_desktop(self) -> bool:
        return self._desktop.enabled
    
    @enable_desktop.setter
    def enable_desktop(self, value: bool):
        self._desktop.enabled = value
    
    @property
    def enable_sound(self) -> bool:
        return self._sound.enabled
    
    @enable_sound.setter
    def enable_sound(self, value: bool):
        self._sound.enabled = value
    
    @property
    def enable_ntfy(self) -> bool:
        return self._ntfy.enabled
    
    @enable_ntfy.setter
    def enable_ntfy(self, value: bool):
        self._ntfy.enabled = value
    
    # =========================================================================
    # Notification Delivery Methods (Delegating to Providers)
    # =========================================================================
    
    def send_desktop_notification(self, title: str, message: str) -> bool:
        """Send desktop notification."""
        return self._desktop.send(title, message)
    
    def send_sound_alert(self, frequency: int = 1000, duration: int = 500,
                         alert_type: str = "default") -> bool:
        """Play one event sound with per-type configuration.

        Melodic pattern types have fixed note sequences; their frequency and
        duration fields are intentionally ignored. Simple beeps use the
        persisted values when present.
        """
        if not alert_type or alert_type == SOUND_DEFAULT:
            logger.warning("Ignored untyped/default sound request")
            return False

        # Load custom sound settings
        config = self.data_storage.load_alerts_config()
        sound_settings = config.get('sound_settings', {})

        if alert_type in sound_settings:
            sound_config = sound_settings[alert_type]
            if not sound_config.get('enabled', True):
                # Log the suppression too: the user must be able to answer
                # "why didn't I hear anything?" from the sound log alone.
                from services.notifications import sound_log
                sound_log.log_sound(alert_type, source="dashboard", outcome="disabled",
                                    detail="desligado nas configurações de som")
                logger.debug(f"Sound alert disabled for type: {alert_type}")
                return False
            if alert_type not in PATTERN_SOUND_TYPES:
                frequency = sound_config.get('frequency', frequency)
                duration = sound_config.get('duration', duration)
            elif 'frequency' in sound_config or 'duration' in sound_config:
                logger.debug(
                    "Ignoring frequency/duration for melodic pattern: %s",
                    alert_type,
                )

        return self._sound.send("", "", alert_type=alert_type, frequency=frequency, duration=duration)
    
    def send_ntfy_notification(self, title: str, message: str,
                               priority: str = None, tags: list = None) -> bool:
        """Send push notification via ntfy.sh."""
        return self._ntfy.send(title, message, priority=priority, tags=tags or [])
    
    # =========================================================================
    # Alert Orchestration Methods
    # =========================================================================
    
    def alert_profit_threshold(self, current_profit: float, threshold: float, threshold_type: str = "reached"):
        """Alert when profit threshold is reached."""
        title = "Profit Threshold Alert"
        message = f"Global profit {threshold_type} threshold: {current_profit} (Target: {threshold})"
        
        self.send_desktop_notification(title, message)
        self.send_sound_alert(1000, 500, alert_type='profit_threshold')
        self.send_ntfy_notification(
            "💰 Profit Target!",
            f"🎯 Lucro atingiu {current_profit:.2f} USD (Meta: {threshold:.2f} USD)",
            priority="high",
            tags=["moneybag", "chart_with_upwards_trend"]
        )
        
        self._add_to_history({
            'type': 'profit_threshold',
            'title': title,
            'message': message,
            'timestamp': self._get_timestamp(),
        })
    
    def alert_position_closed(self, ticket: int, symbol: str, profit: float):
        """Alert when position is closed."""
        title = "Position Closed"
        message = f"Position {ticket} ({symbol}) closed. Profit: {profit}"
        self.send_desktop_notification(title, message)
    
    def alert_all_positions_closed(self, total_closed: int, total_profit: float):
        """Alert when the operation is flat, with distinct win/loss sounds."""
        current_time = time.time()
        
        if (self.last_all_positions_closed_alert is not None and
            current_time - self.last_all_positions_closed_alert < 5.0):
            logger.debug("Skipping all_positions_closed alert - already sent recently")
            return

        is_profit = total_profit >= 0
        outcome = "profit" if is_profit else "loss"
        if is_profit:
            title = "🎉 All Positions Closed — Profit"
            sound_type = SOUND_ALL_POSITIONS_CLOSED_PROFIT
            ntfy_title = "🎉 Posicoes Fechadas — Lucro"
            ntfy_tags = ["tada", "moneybag", "chart_with_upwards_trend"]
        else:
            title = "📉 All Positions Closed — Loss"
            sound_type = SOUND_ALL_POSITIONS_CLOSED_LOSS
            ntfy_title = "📉 Posicoes Fechadas — Perda"
            ntfy_tags = ["warning", "chart_with_downwards_trend"]

        message = f"Closed {total_closed} position(s). Total profit: {total_profit:.2f}"

        self.send_desktop_notification(title, message)
        self.send_sound_alert(alert_type=sound_type)
        self.send_ntfy_notification(
            ntfy_title,
            f"{'✅' if is_profit else '💸'} {total_closed} posicao(oes) fechada(s)\n"
            f"💵 Resultado total: {total_profit:.2f} USD",
            priority="high",
            tags=ntfy_tags,
        )

        self._add_to_history({
            'type': 'all_positions_closed',
            'outcome': outcome,
            'total_closed': total_closed,
            'profit': total_profit,
            'title': title,
            'message': message,
            'timestamp': self._get_timestamp(),
        })
        logger.info(
            "All positions closed: %s position(s), P/L %.2f (%s)",
            total_closed,
            total_profit,
            outcome,
        )
        
        self.last_all_positions_closed_alert = current_time
    
    def alert_margin_warning(self, margin_level: float):
        """Alert when margin level is low."""
        title = "Margin Warning"
        message = f"Low margin level: {margin_level:.2f}%"
        
        self.send_desktop_notification(title, message)
        self.send_sound_alert(2000, 1000, alert_type='margin_warning')
        self.send_ntfy_notification(
            "⚠️ Margem Baixa!",
            f"🚨 ATENCAO!\n📉 Margem em {margin_level:.2f}%",
            priority="urgent",
            tags=["warning", "rotating_light"]
        )
        
        self._add_to_history({
            'type': 'margin_warning',
            'title': title,
            'message': message,
            'timestamp': self._get_timestamp(),
        })
    
    def alert_negative_margin(self, free_margin: float):
        """Alert when Free Margin is negative (CRITICAL)."""
        title = "🚨 CRITICAL: NEGATIVE MARGIN"
        message = f"Free Margin is NEGATIVE: {format_currency(free_margin)}! Stop Out risk imminent."
        
        self.send_desktop_notification(title, message)
        self.send_sound_alert(3000, 1000, alert_type='negative_margin')
        self.send_ntfy_notification(
            "🚨 MARGIN CALL WARNING",
            f"📉 MARGEM NEGATIVA!\n💣 Free Margin: {format_currency(free_margin)}",
            priority="urgent",
            tags=["skull", "warning"]
        )
        
        self._add_to_history({
            'type': 'negative_margin',
            'title': title,
            'message': message,
            'timestamp': self._get_timestamp(),
        })
        self.last_negative_margin_alert = time.time()
    
    def check_negative_margin(self, free_margin: float | None) -> bool:
        """Check if free margin is negative with transition alerts.

        Alerts on state transitions:
        - When margin transitions from positive to negative (critical alert)
        - When margin transitions from negative to positive (recovery alert)

        A 60-second cooldown between any alert prevents spam when price oscillates near zero.
        Verification is real-time (every call), but alerts are throttled.

        None (unknown reading) is ignored WITHOUT touching the latched state:
        treating missing data as 0.0 fired phantom recovered/negative beeps.
        """
        if free_margin is None:
            return False
        is_negative = free_margin < 0
        current_time = time.time()
        cooldown_seconds = 60.0
        
        time_since_last_alert = current_time - self.last_negative_margin_alert
        cooldown_elapsed = time_since_last_alert >= cooldown_seconds
        
        # Detect state transition
        state_changed = is_negative != self.is_margin_negative
        
        if state_changed and cooldown_elapsed:
            # Update state
            self.is_margin_negative = is_negative
            self.last_negative_margin_alert = current_time
            
            if is_negative:
                # Transition: Positive -> Negative (critical alert)
                self.alert_negative_margin(free_margin)
            else:
                # Transition: Negative -> Positive (recovery alert)
                self._alert_margin_recovered(free_margin)
            
            return True
        
        return False
    
    def _alert_margin_recovered(self, free_margin: float):
        """Alert when Free Margin recovers to positive."""
        title = "✅ MARGIN RECOVERED"
        message = f"Free Margin is positive again: {format_currency(free_margin)}"
        
        self.send_desktop_notification(title, message)
        self.send_sound_alert(1200, 500, alert_type='margin_recovered')
        self.send_ntfy_notification(
            "✅ MARGIN OK",
            f"📈 Margem recuperada!\n💵 Free Margin: {format_currency(free_margin)}",
            priority="high",
            tags=["white_check_mark", "chart_with_upwards_trend"]
        )
        
        self._add_to_history({
            'type': 'margin_recovered',
            'title': title,
            'message': message,
            'timestamp': self._get_timestamp(),
        })
        logger.info(f"Margin recovered to positive: {free_margin}")
    
    def alert_new_position(self, ticket: int, symbol: str, position_type: str, volume: float):
        """Alert when a new position is opened."""
        title = "New Position Opened"
        message = f"Position {ticket}: {position_type} {volume} {symbol}"
        
        self.send_desktop_notification(title, message)
        self.send_sound_alert(800, 300, alert_type='new_position')
        
        self._add_to_history({
            'type': 'new_position',
            'title': title,
            'message': message,
            'timestamp': self._get_timestamp(),
        })
    
    def alert_new_max_profit(self, current_profit: float, previous_max: float):
        """Alert when new maximum profit is reached."""
        if time.time() - self._last_max_profit_alert_time < 5.0:
            return
        self._last_max_profit_alert_time = time.time()
        
        title = "🎉 New Maximum Profit!"
        message = f"New record! Profit: {current_profit:.2f} (Previous max: {previous_max:.2f})"
        
        self.send_desktop_notification(title, message)
        self.send_sound_alert(alert_type=SOUND_MAX_PROFIT)
        
        # Throttled ntfy
        now = time.time()
        profit_change = abs(current_profit - self._last_ntfy_max_profit_value)
        time_passed = now - self._last_ntfy_max_profit_time
        
        if time_passed >= self._ntfy_profit_cooldown or profit_change >= self._ntfy_profit_min_change:
            self.send_ntfy_notification(
                "🎉 Max Profit!",
                f"🏆 Novo recorde!\n💵 Lucro: {current_profit:.2f} USD\n📈 Anterior: {previous_max:.2f} USD",
                priority="default",
                tags=["trophy", "chart_with_upwards_trend"]
            )
            self._last_ntfy_max_profit_time = now
            self._last_ntfy_max_profit_value = current_profit
        
        self._add_to_history({
            'type': 'new_max_profit',
            'title': title,
            'message': message,
            'timestamp': self._get_timestamp(),
        })
    
    def alert_new_min_profit(self, current_profit: float, previous_min: float):
        """Alert when new minimum profit (maximum loss) is reached."""
        if time.time() - self._last_min_profit_alert_time < 5.0:
            return
        self._last_min_profit_alert_time = time.time()
        
        title = "⚠️ New Minimum Profit (Max Loss)"
        message = f"New record loss! Profit: {current_profit:.2f} (Previous min: {previous_min:.2f})"
        
        self.send_desktop_notification(title, message)
        self.send_sound_alert(alert_type=SOUND_MIN_PROFIT)
        
        # Throttled ntfy
        now = time.time()
        profit_change = abs(current_profit - self._last_ntfy_min_profit_value)
        time_passed = now - self._last_ntfy_min_profit_time
        
        if time_passed >= self._ntfy_profit_cooldown or profit_change >= self._ntfy_profit_min_change:
            self.send_ntfy_notification(
                "⚠️ Min Profit!",
                f"📉 Novo minimo!\n💸 Lucro: {current_profit:.2f} USD\n⬇️ Anterior: {previous_min:.2f} USD",
                priority="high",
                tags=["chart_with_downwards_trend", "warning"]
            )
            self._last_ntfy_min_profit_time = now
            self._last_ntfy_min_profit_value = current_profit
        
        self._add_to_history({
            'type': 'new_min_profit',
            'title': title,
            'message': message,
            'timestamp': self._get_timestamp(),
        })
    
    def alert_profit_cross_zero(self, current_profit: float, direction: str = "up") -> None:
        """Alert when profit crosses from negative to positive or vice versa."""
        if direction == "up":
            title = "🚀 Profit Turned Green!"
            message = f"Global profit crossed 0.00! Current: {format_currency(current_profit)}"
            alert_sound = SOUND_CROSS_ZERO_UP
            alert_type = 'profit_cross_zero_up'
            ntfy_title = "🚀 Lucro Positivo!"
            ntfy_msg = f"🟢 Profit voltou ao verde!\n💵 Atual: {current_profit:.2f} USD"
            ntfy_priority = "high"
            ntfy_tags = ["rocket", "green_circle"]
        else:
            title = "⚠️ Profit Turned Red!"
            message = f"Global profit dropped below zero! Current: {format_currency(current_profit)}"
            alert_sound = SOUND_CROSS_ZERO_DOWN
            alert_type = 'profit_cross_zero_down'
            ntfy_title = "📉 Lucro Negativo"
            ntfy_msg = f"🔴 Profit caiu abaixo de zero\n💸 Atual: {current_profit:.2f} USD"
            ntfy_priority = "default"
            ntfy_tags = ["warning", "red_circle"]
        
        self.send_desktop_notification(title, message)
        self.send_sound_alert(alert_type=alert_sound)
        self.send_ntfy_notification(ntfy_title, ntfy_msg, priority=ntfy_priority, tags=ntfy_tags)
        
        self._add_to_history({
            'type': alert_type,
            'title': title,
            'message': message,
            'profit': current_profit,
            'timestamp': self._get_timestamp(),
        })
    
    def alert_tp_hit(self, ticket: int, symbol: str, profit: float):
        """Alert when a Take Profit is hit."""
        title = "🎯 Take Profit Hit!"
        message = f"Trade {ticket} ({symbol}) closed with profit: {profit:.2f}"

        self.send_desktop_notification(title, message)
        self.send_sound_alert(alert_type=SOUND_TP_HIT)
        self.send_ntfy_notification(
            "🎉 TP Hit!",
            f"🎯 Take Profit executado!\n📈 {symbol}\n💵 Lucro: ${profit:.2f}",
            priority="high",
            tags=["dart", "moneybag"]
        )

        self._add_to_history({
            'type': 'tp_hit',
            'title': title,
            'message': message,
            'profit': profit,
            'symbol': symbol,
            'timestamp': self._get_timestamp(),
        })

    def alert_sl_hit(self, ticket: int, symbol: str, profit: float):
        """Alert when a Stop Loss is hit (any close at a loss: SL, stop-out, automation)."""
        title = "🛑 Stop Loss Hit!"
        message = f"Trade {ticket} ({symbol}) closed with loss: {profit:.2f}"

        self.send_desktop_notification(title, message)
        self.send_sound_alert(alert_type=SOUND_SL_HIT)
        self.send_ntfy_notification(
            "🛑 SL Hit!",
            f"🛑 Stop Loss executado!\n📉 {symbol}\n💸 Resultado: ${profit:.2f}",
            priority="high",
            tags=["octagonal_sign", "chart_with_downwards_trend"]
        )

        self._add_to_history({
            'type': 'sl_hit',
            'title': title,
            'message': message,
            'profit': profit,
            'symbol': symbol,
            'timestamp': self._get_timestamp(),
        })
    
    def alert_economic_event(self, event_title: str, message: str, is_urgent: bool = False):
        """Alert for high-impact economic events."""
        title = "🚨 URGENT: High Impact Event" if is_urgent else "📅 Economic Calendar Alert"
        
        if is_urgent:
            priority = "urgent"
            tags = ["rotating_light", "chart_with_downwards_trend"]
        else:
            priority = "high"
            tags = ["calendar", "chart_with_upwards_trend"]
        
        self.send_desktop_notification(title, message)
        self.send_ntfy_notification(title, message, priority=priority, tags=tags)
        
        self._add_to_history({
            'type': 'economic_event',
            'title': title,
            'message': message,
            'timestamp': self._get_timestamp(),
        })
    
    # =========================================================================
    # Account Monitoring Methods
    # =========================================================================
    
    # Hysteresis band: enter the warning zone below the threshold, leave it
    # only clearly above. Without this, margin hovering at the line re-entered
    # every poll and beeped with no new information.
    _MARGIN_WARNING_EXIT_OFFSET = 10.0

    def check_margin_warning(self, margin_level: float | None, *, positions_open: bool = True) -> bool:
        """Alert only when margin enters the warning zone, not on every poll.

        - None (unknown reading) is ignored without touching the latch.
        - margin_level <= 0 with open positions is a transient bad read: ignored.
        - margin_level <= 0 flat is "no risk": clears the latch, no alert.
        - Hysteresis: re-alert only after the level recovers above
          threshold + offset and dips back under.
        """
        if margin_level is None:
            return False
        if margin_level <= 0:
            if not positions_open:
                self._margin_warning_active = False
            return False
        warning = margin_level < self.margin_warning_threshold
        if warning and not getattr(self, '_margin_warning_active', False):
            self._margin_warning_active = True
            self.alert_margin_warning(margin_level)
            return True
        if not warning and margin_level > self.margin_warning_threshold + self._MARGIN_WARNING_EXIT_OFFSET:
            self._margin_warning_active = False
        return False
    
    def check_new_positions(
        self,
        current_position_count: int,
        positions_df,
        *,
        closed_profit: Optional[float] = None,
        closed_count: Optional[int] = None,
    ):
        """Detect new positions and the transition from open to flat.

        The first valid snapshot only seeds the counter, so pre-existing
        positions are never replayed as new after a worker restart. When the
        account goes flat, the caller can provide the realized P/L of the
        closed batch so the all-positions-closed alert can choose win/loss.
        """
        previous_count = self.last_position_count
        if previous_count is None:
            self.last_position_count = current_position_count
            return

        if previous_count > 0 and current_position_count == 0:
            total_closed = int(closed_count) if closed_count else previous_count
            self.alert_all_positions_closed(
                total_closed,
                float(closed_profit or 0.0),
            )
        elif current_position_count > previous_count:
            new_count = current_position_count - previous_count
            if new_count > 0 and positions_df is not None and not positions_df.empty:
                for _, row in positions_df.tail(new_count).iterrows():
                    self.alert_new_position(
                        int(row['ticket']),
                        row['symbol'],
                        row['type'],
                        row['volume']
                    )
        self.last_position_count = current_position_count
    
    def check_financial_alerts(self, current_profit: float, account_equity: float):
        """Check if current profit triggers any financial alerts."""
        config = self.data_storage.load_alerts_config()
        financial_alerts = config.get('financial_alerts', [])
        
        for alert in financial_alerts:
            if not alert.get('enabled', True):
                continue
            
            alert_id = alert.get('id')
            alert_type = alert.get('type')
            threshold_value = alert.get('value', 0)
            
            triggered = False
            
            if alert_type == 'profit_pct':
                threshold = account_equity * (threshold_value / 100)
                triggered = current_profit >= threshold
            elif alert_type == 'loss_pct':
                threshold = account_equity * (threshold_value / 100)
                triggered = current_profit <= -abs(threshold)
            elif alert_type == 'profit':
                threshold = abs(threshold_value)
                triggered = current_profit >= threshold
            elif alert_type == 'loss':
                if threshold_value < 0:
                    threshold = threshold_value
                else:
                    threshold = -abs(threshold_value)
                triggered = current_profit <= threshold
            
            if triggered and alert_id not in self.triggered_financial_alerts:
                self.triggered_financial_alerts.add(alert_id)
                self._trigger_financial_alert(alert, current_profit, account_equity)
            elif not triggered and alert_id in self.triggered_financial_alerts:
                self.triggered_financial_alerts.discard(alert_id)
    
    def _trigger_financial_alert(self, alert: Dict, current_profit: float, account_equity: float):
        """Trigger a financial alert."""
        alert_type = alert.get('type')
        threshold_value = alert.get('value', 0)
        sound_config = alert.get('sound', {})
        
        if alert_type == 'profit':
            title = "💰 Profit Target Reached"
            message = f"Profit reached {current_profit:.2f} (Target: {abs(threshold_value):.2f})"
            sound_type = 'profit_threshold'
        elif alert_type == 'loss':
            display_threshold = threshold_value if threshold_value < 0 else -abs(threshold_value)
            title = "📉 Loss Threshold Reached"
            message = f"Loss reached {current_profit:.2f} (Threshold: {display_threshold:.2f})"
            sound_type = 'loss_threshold'
        elif alert_type == 'profit_pct':
            threshold_amount = account_equity * (threshold_value / 100)
            title = "💰 Profit Target (% Account) Reached"
            message = f"Profit reached {current_profit:.2f} ({threshold_value:.1f}% of account = {threshold_amount:.2f})"
            sound_type = 'profit_threshold'
        elif alert_type == 'loss_pct':
            threshold_amount = account_equity * (threshold_value / 100)
            title = "📉 Loss Threshold (% Account) Reached"
            message = f"Loss reached {current_profit:.2f} ({threshold_value:.1f}% of account = {threshold_amount:.2f})"
            sound_type = 'loss_threshold'
        else:
            title = "Alert"
            message = f"Alert triggered: {current_profit:.2f}"
            sound_type = 'profit_threshold'
        
        self.send_desktop_notification(title, message)
        
        if sound_config.get('frequency') and sound_config.get('duration'):
            self.send_sound_alert(
                frequency=sound_config.get('frequency', 1000),
                duration=sound_config.get('duration', 500),
                alert_type=sound_type
            )
        else:
            self.send_sound_alert(alert_type=sound_type)
        
        self._add_to_history({
            'type': 'financial_alert',
            'alert_type': alert_type,
            'title': title,
            'message': message,
            'timestamp': self._get_timestamp(),
        })
    
    # =========================================================================
    # Alert Management Methods
    # =========================================================================
    
    def add_alert(self, alert_type: str, message: str, data: Optional[Dict] = None):
        """Add a generic alert to history."""
        alert = {
            'type': alert_type,
            'title': alert_type.replace('_', ' ').title(),
            'message': message,
            'timestamp': self._get_timestamp(),
        }
        if data:
            alert.update(data)
        self._add_to_history(alert)
    
    def get_alert_history(self, limit: int = 200) -> list:
        """Get the newest persisted alert events in chronological order."""
        # Reload on every API read so alerts created by worker threads or a
        # previous runtime instance are visible immediately after persistence.
        persisted = self.data_storage.load_alert_history()
        with self._history_lock:
            # The persisted file is authoritative, including an intentionally
            # empty file after the operator clears the history.
            self.alert_history = persisted
            return list(self.alert_history[-max(1, min(int(limit), 1000)):])
    
    def clear_alert_history(self):
        """Clear alert history."""
        self.alert_history = []
        self.data_storage.clear_alert_history()
        logger.info("Alert history cleared")
    
    def disable_all_financial_alerts(self):
        """Disable all financial alerts."""
        self.data_storage.disable_all_financial_alerts()
        self.triggered_financial_alerts.clear()
        logger.info("All financial alerts disabled")
    
    def clear_all_financial_alerts(self):
        """Remove all financial alerts."""
        self.data_storage.clear_all_financial_alerts()
        self.triggered_financial_alerts.clear()
        logger.info("All financial alerts cleared")
    
    def get_financial_alerts(self) -> List[Dict]:
        """Get all configured financial alerts."""
        config = self.data_storage.load_alerts_config()
        return config.get('financial_alerts', [])
    
    def add_financial_alert(self, alert_type: str, value: float, sound_config: Dict) -> str:
        """Add a new financial alert."""
        return self.data_storage.add_financial_alert(alert_type, value, sound_config)
    
    def remove_financial_alert(self, alert_id: str):
        """Remove a financial alert."""
        self.data_storage.remove_financial_alert(alert_id)
        self.triggered_financial_alerts.discard(alert_id)
    
    def update_financial_alert(self, alert_id: str, updates: Dict):
        """Update a financial alert."""
        self.data_storage.update_financial_alert(alert_id, updates)
    
    # =========================================================================
    # Settings Management
    # =========================================================================
    
    def set_margin_warning_threshold(self, threshold: float):
        """Set margin warning threshold."""
        self.margin_warning_threshold = threshold
    
    def load_config(self):
        """Load alerts configuration from storage."""
        config = self.data_storage.load_alerts_config()
        # Configuration is accessed via data_storage when needed
    
    def update_sound_settings(self, alert_type: str, sound_config: Dict):
        """Update sound settings for a specific alert type."""
        config = self.data_storage.load_alerts_config()
        if 'sound_settings' not in config:
            config['sound_settings'] = {}
        if alert_type not in config['sound_settings']:
            config['sound_settings'][alert_type] = {}
        config['sound_settings'][alert_type].update(sound_config)
        self.data_storage.save_alerts_config(config)
    
    def get_sound_settings(self) -> Dict:
        """Get all sound settings."""
        config = self.data_storage.load_alerts_config()
        return config.get('sound_settings', {})
    
    def check_notification_status(self) -> Dict[str, Any]:
        """Check the status of notification providers."""
        return {
            'enabled': self.enable_desktop,
            'plyer_available': self._desktop.is_available(),
            'powershell_available': self._desktop.is_available(),
            'platform': self._desktop._system,
            'primary_method': "PowerShell (Windows native toast)" if self._desktop._system == "Windows" else "plyer",
            'recommendations': []
        }
    
    # =========================================================================
    # Private Helper Methods
    # =========================================================================
    
    def _add_to_history(self, alert: Dict):
        """Add an event, persist it atomically, and retain recent history."""
        with self._history_lock:
            self.alert_history.append(alert)
            self.alert_history = self.alert_history[-200:]
            self.data_storage.save_alert_history(self.alert_history, max_items=200)
    
    def _get_timestamp(self) -> str:
        """Get current timestamp as string (NY time)."""
        from core.time_service import TimeService
        return TimeService.get_ny_time_from_mt5().strftime("%Y-%m-%d %H:%M:%S")
