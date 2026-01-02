"""Alert Service - Multi-channel notification system"""
import logging
import time
from typing import Optional, Dict, Any, List
from config import (
    ENABLE_DESKTOP_NOTIFICATIONS,
    ENABLE_SOUND_ALERTS,
    EMAIL_ENABLED,
    EMAIL_SMTP_SERVER,
    EMAIL_SMTP_PORT,
    EMAIL_USERNAME,
    EMAIL_PASSWORD,
    EMAIL_TO,
    NTFY_ENABLED,
    NTFY_SERVER,
    NTFY_TOPIC,
    NTFY_PRIORITY,
)
from services.data_storage import DataStorage
from utils.formatters import format_currency

# Sound Constants
SOUND_DEFAULT = "default"
SOUND_PROFIT_CROSS_0 = "profit_cross_0" # Ascending tone
SOUND_TP_HIT = "tp_hit"                 # Cash register / double beep
SOUND_MAX_PROFIT = "max_profit"         # High ascending triad
SOUND_MIN_PROFIT = "min_profit"         # Low descending tones
SOUND_CROSS_ZERO_UP = "zero_cross_up"   # Fanfare / Success sound
SOUND_CROSS_ZERO_DOWN = "zero_cross_down" # Warning / Failure sound


logger = logging.getLogger(__name__)


class AlertService:
    """Manages alerts and notifications across multiple channels"""
    
    # Global sound throttle settings
    SOUND_THROTTLE_SECONDS = 1.0  # Minimum time between consecutive sounds
    
    def __init__(self, data_storage: Optional[DataStorage] = None):
        """Initialize AlertService
        
        Args:
            data_storage: DataStorage instance (creates new one if not provided for backward compatibility)
        """
        self.data_storage = data_storage if data_storage is not None else DataStorage()
        # Load alert history from persistent storage (last 10)
        self.alert_history: list = self.data_storage.load_alert_history()
        self.enable_desktop = ENABLE_DESKTOP_NOTIFICATIONS
        self.enable_sound = ENABLE_SOUND_ALERTS
        self.enable_email = EMAIL_ENABLED
        self.enable_ntfy = NTFY_ENABLED
        self.last_position_count = 0
        self.triggered_financial_alerts = set()  # Track which alerts have been triggered
        self.last_all_positions_closed_alert = None  # Track last time all positions were closed alert
        
        # Sound throttle state - prevents rapid consecutive sound alerts
        self._last_sound_time: float = 0.0
        
        # Max/Min Profit Alert Throttling (5s cooldown)
        self._last_max_profit_alert_time: float = 0.0
        self._last_min_profit_alert_time: float = 0.0
        
        # ntfy throttle for max/min profit alerts (avoid spam)
        self._last_ntfy_max_profit_time: float = 0.0
        self._last_ntfy_min_profit_time: float = 0.0
        self._last_ntfy_max_profit_value: float = 0.0
        self._last_ntfy_min_profit_value: float = 0.0
        self._ntfy_profit_cooldown: float = 60.0  # 1 minute between ntfy alerts
        self._ntfy_profit_min_change: float = 5.0  # Min $5 change to trigger ntfy
        
        # Load alerts configuration and settings from persistent storage
        self.load_config()
        config = self.data_storage.load_alerts_config()
        # Load margin threshold from config if available
        alert_settings = config.get('alert_settings', {})
        self.margin_warning_threshold = alert_settings.get('margin_threshold', 200.0)
        # Load desktop enabled state from config if available
        if 'desktop_enabled' in alert_settings:
            self.enable_desktop = alert_settings.get('desktop_enabled', ENABLE_DESKTOP_NOTIFICATIONS)
        # Load sound enabled state from config if available
        if 'sound_enabled' in alert_settings:
            self.enable_sound = alert_settings.get('sound_enabled', ENABLE_SOUND_ALERTS)
        # Load ntfy enabled state from config if available
        if 'ntfy_enabled' in alert_settings:
            self.enable_ntfy = alert_settings.get('ntfy_enabled', NTFY_ENABLED)
    
    def send_desktop_notification(self, title: str, message: str) -> bool:
        """Send desktop notification (Windows toast notifications above clock)"""
        if not self.enable_desktop:
            logger.debug("Desktop notifications are disabled")
            return False
        
        import platform
        system = platform.system()
        
        # On Windows, use PowerShell for native toast notifications
        if system == "Windows":
            return self._send_windows_notification_powershell(title, message)
        
        # On other platforms, use plyer
        return self._send_notification_plyer(title, message)

    def _send_windows_notification_powershell(self, title: str, message: str) -> bool:
        """Send Windows toast notification using PowerShell (more robust than win10toast)"""
        try:
            import subprocess
            
            # PowerShell script to create a toast notification
            # We use a simple script that constructs the XML payload
            ps_script = f"""
            $ErrorActionPreference = 'Stop'
            $notificationTitle = '{title.replace("'", "''")}'
            $notificationText = '{message.replace("'", "''")}'
            
            [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
            $template = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
            
            $textNodes = $template.GetElementsByTagName("text")
            $textNodes.Item(0).AppendChild($template.CreateTextNode($notificationTitle)) > $null
            $textNodes.Item(1).AppendChild($template.CreateTextNode($notificationText)) > $null
            
            $toast = [Windows.UI.Notifications.ToastNotification]::new($template)
            $notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("MetaTrader Dash")
            $notifier.Show($toast)
            """
            
            # Execute PowerShell command
            subprocess.run(["powershell", "-Command", ps_script], check=True, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            
            logger.info(f"Windows toast notification sent (PowerShell): {title} - {message}")
            return True
            
        except subprocess.CalledProcessError as e:
            logger.error(f"PowerShell notification failed: {e.stderr.decode('utf-8', errors='ignore')}")
            # Fallback to plyer
            return self._send_notification_plyer(title, message)
        except Exception as e:
            logger.error(f"Error sending Windows notification via PowerShell: {e}")
            # Fallback to plyer
            return self._send_notification_plyer(title, message)
    
    def _send_notification_plyer(self, title: str, message: str) -> bool:
        """Fallback method using plyer for cross-platform notifications"""
        try:
            from plyer import notification
            notification.notify(
                title=title,
                message=message,
                timeout=10,
                app_name="MT5 Dashboard",
                app_icon=None
            )
            logger.info(f"Desktop notification sent via plyer: {title} - {message}")
            return True
        except ImportError as e:
            logger.error(f"plyer library not installed. Install with: pip install plyer. Error: {e}")
            return False
        except Exception as e:
            logger.error(f"Error sending desktop notification via plyer: {e}", exc_info=True)
            return False
    
    def send_sound_alert(self, frequency: int = 1000, duration: int = 500, 
                        alert_type: str = "default") -> bool:
        """Send sound alert with configurable frequency and duration.
        
        Includes global throttling to prevent rapid consecutive sounds which
        can cause system slowdown. Sounds are limited to one per SOUND_THROTTLE_SECONDS.
        """
        if not self.enable_sound:
            logger.debug("Sound alerts are disabled")
            return False
        
        # Global sound throttle - prevent rapid consecutive sounds
        current_time = time.time()
        time_since_last = current_time - self._last_sound_time
        if time_since_last < self.SOUND_THROTTLE_SECONDS:
            logger.debug(f"Sound throttled: {time_since_last:.2f}s since last sound (min: {self.SOUND_THROTTLE_SECONDS}s)")
            return False
        
        # Get sound settings from config if available
        config = self.data_storage.load_alerts_config()
        sound_settings = config.get('sound_settings', {})
        
        # Check if this alert type has custom settings
        if alert_type in sound_settings:
            sound_config = sound_settings[alert_type]
            # Check if sound is enabled for this alert type
            if not sound_config.get('enabled', True):
                logger.debug(f"Sound alert disabled for type: {alert_type}")
                return False
            # Use custom frequency and duration if provided
            frequency = sound_config.get('frequency', frequency)
            duration = sound_config.get('duration', duration)
        
        # Update last sound time BEFORE playing to prevent race conditions
        self._last_sound_time = current_time
        
        try:
            import winsound
            
            # Specialized sound patterns
            if alert_type == SOUND_CROSS_ZERO_UP:
                # Fanfare / Success sound (Ascending major arpeggio)
                winsound.Beep(523, 100) # C5
                winsound.Beep(659, 100) # E5
                winsound.Beep(784, 100) # G5
                winsound.Beep(1046, 300) # C6
                return True
                
            elif alert_type == SOUND_CROSS_ZERO_DOWN:
                 # Warning / Failure sound (Descending diminished arpeggio)
                winsound.Beep(1046, 100) # C6
                winsound.Beep(740, 100) # F#5
                winsound.Beep(622, 100) # D#5
                winsound.Beep(523, 300) # C5
                return True
                
            elif alert_type == SOUND_PROFIT_CROSS_0:
                # Legacy simple ascending tone (kept for backward compatibility)
                winsound.Beep(600, 150)
                time.sleep(0.05)
                winsound.Beep(1000, 300)
                return True
                
            elif alert_type == SOUND_TP_HIT:
                # Cash register / High pitch double beep for TP
                winsound.Beep(1500, 100)
                time.sleep(0.05)
                winsound.Beep(2000, 300)
                return True
                
            elif alert_type == SOUND_MAX_PROFIT:
                # Celebratory ascending triad (C5-E5-G5)
                winsound.Beep(523, 100) # C5
                winsound.Beep(659, 100) # E5
                winsound.Beep(784, 300) # G5
                return True
                
            elif alert_type == SOUND_MIN_PROFIT:
                # Warning descending tones (low pitch)
                winsound.Beep(400, 300)
                winsound.Beep(300, 300)
                winsound.Beep(200, 500)
                return True
            
            # Standard single beep
            # Ensure frequency is within valid range (37-32767 Hz for Windows)
            frequency = max(37, min(32767, int(frequency)))
            # Ensure duration is reasonable (max 5 seconds)
            duration = max(50, min(5000, int(duration)))
            
            logger.info(f"Playing sound alert: type={alert_type}, frequency={frequency}Hz, duration={duration}ms")
            winsound.Beep(int(frequency), int(duration))
            return True
        except ImportError:
            logger.error("winsound module not available (not on Windows)")
            return False
        except Exception as e:
            logger.error(f"Error sending sound alert: {e}")
            return False
    
    def send_email_alert(self, subject: str, body: str) -> bool:
        """Send email alert"""
        if not self.enable_email:
            return False
        
        try:
            import smtplib
            from email.mime.text import MIMEText
            from email.mime.multipart import MIMEMultipart
            
            msg = MIMEMultipart()
            msg['From'] = EMAIL_USERNAME
            msg['To'] = EMAIL_TO
            msg['Subject'] = subject
            
            msg.attach(MIMEText(body, 'plain'))
            
            server = smtplib.SMTP(EMAIL_SMTP_SERVER, EMAIL_SMTP_PORT)
            server.starttls()
            server.login(EMAIL_USERNAME, EMAIL_PASSWORD)
            server.send_message(msg)
            server.quit()
            
            logger.info(f"Email alert sent: {subject}")
            return True
        except Exception as e:
            logger.error(f"Error sending email alert: {e}")
            return False
    
    def send_ntfy_notification(self, title: str, message: str, 
                                priority: str = None, tags: list = None) -> bool:
        """Send push notification via ntfy.sh for mobile alerts.
        
        Runs in a background thread to avoid blocking.
        
        Args:
            title: Notification title
            message: Notification body
            priority: Override priority (min, low, default, high, urgent)
            tags: List of emoji tags (e.g., ['money_with_wings', 'chart'])
        
        Returns:
            True if notification was queued successfully
        """
        if not self.enable_ntfy:
            logger.debug("ntfy.sh notifications are disabled")
            return False
        
        if not NTFY_TOPIC:
            logger.warning("ntfy.sh topic not configured (NTFY_TOPIC)")
            return False
        
        # Run in background thread to avoid blocking
        import threading
        
        def _send_notification():
            try:
                import subprocess
                
                # Use PowerShell Invoke-RestMethod with proper headers for ntfy.sh
                url = f"{NTFY_SERVER}/{NTFY_TOPIC}"
                
                # Escape special characters for PowerShell
                # Replace single quotes and backticks for safe embedding
                safe_title = title.replace("'", "''").replace("`", "``")
                safe_message = message.replace("'", "''").replace("`", "``").replace('"', '`"')
                
                # Build headers dictionary for ntfy.sh
                # ntfy uses HTTP headers for title, priority, and tags
                headers_parts = []
                headers_parts.append(f"'Title' = '{safe_title}'")
                
                # Add priority if specified
                use_priority = priority if priority else NTFY_PRIORITY
                if use_priority:
                    headers_parts.append(f"'Priority' = '{use_priority}'")
                
                # Add tags if specified (emoji shortcodes)
                if tags and len(tags) > 0:
                    tags_str = ",".join(tags)
                    headers_parts.append(f"'Tags' = '{tags_str}'")
                
                headers_dict = "@{" + "; ".join(headers_parts) + "}"
                
                # Build PowerShell command with proper UTF-8 encoding
                # Use -Body with byte array to preserve emoji characters
                ps_cmd = f'''
$OutputEncoding = [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$headers = {headers_dict}
$body = [System.Text.Encoding]::UTF8.GetBytes("{safe_message}")
Invoke-RestMethod -Uri "{url}" -Method Post -Body $body -Headers $headers -ContentType "text/plain; charset=utf-8"
'''
                
                result = subprocess.run(
                    ["powershell", "-Command", ps_cmd],
                    capture_output=True,
                    timeout=15,
                    creationflags=subprocess.CREATE_NO_WINDOW
                )
                
                # Decode stdout/stderr manually with UTF-8 to avoid Windows cp1252 encoding issues
                stdout = result.stdout.decode('utf-8', errors='ignore') if result.stdout else ''
                stderr = result.stderr.decode('utf-8', errors='ignore') if result.stderr else ''
                
                if result.returncode == 0:
                    logger.info(f"ntfy.sh notification sent: {title}")
                else:
                    logger.error(f"ntfy.sh PowerShell error: {stderr}")
                    
            except Exception as e:
                logger.error(f"Error sending ntfy.sh notification: {e}")
        
        thread = threading.Thread(target=_send_notification, daemon=True)
        thread.start()
        logger.info(f"ntfy.sh notification queued: {title}")
        return True
    def alert_profit_threshold(self, current_profit: float, threshold: float, threshold_type: str = "reached"):
        """Alert when profit threshold is reached"""
        title = "Profit Threshold Alert"
        message = f"Global profit {threshold_type} threshold: {current_profit} (Target: {threshold})"
        
        self.send_desktop_notification(title, message)
        self.send_sound_alert(1000, 500)
        self.send_email_alert(title, message)
        self.send_ntfy_notification("💰 Profit Target!", f"🎯 Lucro atingiu {current_profit:.2f} USD (Meta: {threshold:.2f} USD)", priority="high", tags=["moneybag", "chart_with_upwards_trend"])
        
        self._add_to_history({
            'type': 'profit_threshold',
            'title': title,
            'message': message,
            'timestamp': self._get_timestamp(),
        })
    
    def alert_position_closed(self, ticket: int, symbol: str, profit: float):
        """Alert when position is closed"""
        title = "Position Closed"
        message = f"Position {ticket} ({symbol}) closed. Profit: {profit}"
        
        self.send_desktop_notification(title, message)
    
    def alert_all_positions_closed(self, total_closed: int, total_profit: float):
        """Alert when all positions are closed - prevents duplicate alerts"""
        # Check if we've already sent this alert recently (within last 5 seconds)
        current_time = time.time()
        
        if (self.last_all_positions_closed_alert is not None and 
            current_time - self.last_all_positions_closed_alert < 5.0):
            # Already sent alert recently, skip to prevent loop
            logger.debug("Skipping all_positions_closed alert - already sent recently")
            return
        
        title = "All Positions Closed"
        message = f"Closed {total_closed} position(s). Total profit: {total_profit:.2f}"
        
        self.send_desktop_notification(title, message)
        self.send_sound_alert(1500, 1000, alert_type='all_positions_closed')
        self.send_email_alert(title, message)
        ntfy_msg = f"✅ {total_closed} posicao(oes) fechada(s)\n💵 Lucro total: {total_profit:.2f} USD"
        self.send_ntfy_notification("📊 Posicoes Fechadas", ntfy_msg, priority="high", tags=["white_check_mark", "money_with_wings"])
        
        self._add_to_history({
            'type': 'all_positions_closed',
            'title': title,
            'message': message,
            'timestamp': self._get_timestamp(),
        })
        
        # Record when this alert was sent
        self.last_all_positions_closed_alert = current_time
    
    def alert_margin_warning(self, margin_level: float):
        """Alert when margin level is low"""
        title = "Margin Warning"
        message = f"Low margin level: {margin_level:.2f}%"
        
        self.send_desktop_notification(title, message)
        self.send_sound_alert(2000, 1000, alert_type='margin_warning')
        self.send_email_alert(title, message)
        ntfy_msg = f"🚨 ATENCAO!\n📉 Margem em {margin_level:.2f}%"
        self.send_ntfy_notification("⚠️ Margem Baixa!", ntfy_msg, priority="urgent", tags=["warning", "rotating_light"])
        
        self._add_to_history({
            'type': 'margin_warning',
            'title': title,
            'message': message,
            'timestamp': self._get_timestamp(),
        })

    def alert_negative_margin(self, free_margin: float):
        """Alert when Free Margin is negative (CRITICAL)"""
        # Logic moved to check_negative_margin to handle state transitions and cooldowns
        
        title = "🚨 CRITICAL: NEGATIVE MARGIN"
        message = f"Free Margin is NEGATIVE: {format_currency(free_margin)}! Stop Out risk imminent."
        
        self.send_desktop_notification(title, message)
        self.send_sound_alert(3000, 1000, alert_type='margin_warning')
        self.send_email_alert(title, message)
        
        # High priority mobile alert
        ntfy_msg = f"📉 MARGEM NEGATIVA!\n💣 Free Margin: {format_currency(free_margin)}"
        self.send_ntfy_notification("🚨 MARGIN CALL WARNING", ntfy_msg, priority="urgent", tags=["skull", "warning"])
        
        self._add_to_history({
            'type': 'negative_margin',
            'title': title,
            'message': message,
            'timestamp': self._get_timestamp(),
        })
        self.last_negative_margin_alert = time.time()

    def check_negative_margin(self, free_margin: float) -> bool:
        """Check if free margin is negative with state transition logic"""
        is_negative = free_margin < 0
        
        # Initialize state if missing
        if not hasattr(self, 'is_margin_negative'):
            self.is_margin_negative = False
            
        # Transition: Positive -> Negative
        if is_negative and not self.is_margin_negative:
            # Check cooldown (60 seconds)
            last_alert = getattr(self, 'last_negative_margin_alert', 0)
            if time.time() - last_alert >= 60.0:
                self.alert_negative_margin(free_margin)
            
            self.is_margin_negative = True
            return True
            
        # Transition: Negative -> Positive
        elif not is_negative and self.is_margin_negative:
            self.is_margin_negative = False
            
        return False
    
    def alert_new_position(self, ticket: int, symbol: str, position_type: str, volume: float):
        """Alert when a new position is opened"""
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
        """Alert when new maximum profit is reached"""
        # Global throttle: 5s cooldown
        if time.time() - self._last_max_profit_alert_time < 5.0:
            return
        self._last_max_profit_alert_time = time.time()
        
        title = "🎉 New Maximum Profit!"
        message = f"New record! Profit: {current_profit:.2f} (Previous max: {previous_max:.2f})"
        
        self.send_desktop_notification(title, message)
        self.send_sound_alert(alert_type=SOUND_MAX_PROFIT)
        
        # Throttled ntfy: only send if 5min passed AND profit changed by $25+
        now = time.time()
        profit_change = abs(current_profit - self._last_ntfy_max_profit_value)
        time_passed = now - self._last_ntfy_max_profit_time
        
        if time_passed >= self._ntfy_profit_cooldown or profit_change >= self._ntfy_profit_min_change:
            ntfy_msg = f"🏆 Novo recorde!\n💵 Lucro: {current_profit:.2f} USD\n📈 Anterior: {previous_max:.2f} USD"
            self.send_ntfy_notification("🎉 Max Profit!", ntfy_msg, priority="default", tags=["trophy", "chart_with_upwards_trend"])
            self._last_ntfy_max_profit_time = now
            self._last_ntfy_max_profit_value = current_profit
        
        self._add_to_history({
            'type': 'new_max_profit',
            'title': title,
            'message': message,
            'timestamp': self._get_timestamp(),
        })
    
    def alert_new_min_profit(self, current_profit: float, previous_min: float):
        """Alert when new minimum profit (maximum loss) is reached"""
        # Global throttle: 5s cooldown
        if time.time() - self._last_min_profit_alert_time < 5.0:
            return
        self._last_min_profit_alert_time = time.time()
        
        title = "⚠️ New Minimum Profit (Max Loss)"
        message = f"New record loss! Profit: {current_profit:.2f} (Previous min: {previous_min:.2f})"
        
        self.send_desktop_notification(title, message)
        self.send_sound_alert(alert_type=SOUND_MIN_PROFIT)
        
        # Throttled ntfy: only send if 5min passed AND loss changed by $25+
        now = time.time()
        profit_change = abs(current_profit - self._last_ntfy_min_profit_value)
        time_passed = now - self._last_ntfy_min_profit_time
        
        if time_passed >= self._ntfy_profit_cooldown or profit_change >= self._ntfy_profit_min_change:
            ntfy_msg = f"📉 Novo minimo!\n💸 Lucro: {current_profit:.2f} USD\n⬇️ Anterior: {previous_min:.2f} USD"
            self.send_ntfy_notification("⚠️ Min Profit!", ntfy_msg, priority="high", tags=["chart_with_downwards_trend", "warning"])
            self._last_ntfy_min_profit_time = now
            self._last_ntfy_min_profit_value = current_profit
        
        self._add_to_history({
            'type': 'new_min_profit',
            'title': title,
            'message': message,
            'timestamp': self._get_timestamp(),
        })

    def alert_profit_cross_zero(self, current_profit: float, direction: str = "up") -> None:
        """Alert when profit crosses from negative to positive or vice versa
        
        Args:
            current_profit: Current profit value
            direction: Direction of crossing ("up" or "down")
        """
        if direction == "up":
            title = "🚀 Profit Turned Green!"
            message = f"Global profit crossed 0.00! Current: {format_currency(current_profit)}"
            alert_sound = SOUND_CROSS_ZERO_UP
            alert_type = 'profit_cross_zero_up'
        else:
            title = "⚠️ Profit Turned Red!"
            message = f"Global profit dropped below zero! Current: {format_currency(current_profit)}"
            alert_sound = SOUND_CROSS_ZERO_DOWN
            alert_type = 'profit_cross_zero_down'
        
        self.send_desktop_notification(title, message)
        self.send_sound_alert(alert_type=alert_sound)
        
        # Send mobile notification with appropriate priority and tags
        if direction == "up":
            ntfy_title = "🚀 Lucro Positivo!"
            ntfy_msg = f"🟢 Profit voltou ao verde!\n💵 Atual: {current_profit:.2f} USD"
            ntfy_priority = "high"
            ntfy_tags = ["rocket", "green_circle"]
        else:
            ntfy_title = "📉 Lucro Negativo"
            ntfy_msg = f"🔴 Profit caiu abaixo de zero\n💸 Atual: {current_profit:.2f} USD"
            ntfy_priority = "default"
            ntfy_tags = ["warning", "red_circle"]
        self.send_ntfy_notification(ntfy_title, ntfy_msg, priority=ntfy_priority, tags=ntfy_tags)
        
        self._add_to_history({
            'type': alert_type,
            'title': title,
            'message': message,
            'profit': current_profit,
            'timestamp': self._get_timestamp(),
        })

    def alert_tp_hit(self, ticket: int, symbol: str, profit: float):
        """Alert when a Take Profit is hit"""
        title = "🎯 Take Profit Hit!"
        message = f"Trade {ticket} ({symbol}) closed with profit: {profit:.2f}"
        
        self.send_desktop_notification(title, message)
        self.send_sound_alert(alert_type=SOUND_TP_HIT)
        self.send_email_alert(title, message)
        ntfy_msg = f"\ud83c\udfaf Take Profit executado!\n\ud83d\udcb9 {symbol}\n\ud83d\udcb5 Lucro: ${profit:.2f}"
        self.send_ntfy_notification("\ud83c\udf89 TP Hit!", ntfy_msg, priority="high", tags=["dart", "moneybag"])
        
        self._add_to_history({
            'type': 'tp_hit',
            'title': title,
            'message': message,
            'profit': profit,
            'symbol': symbol,
            'timestamp': self._get_timestamp(),
        })
    
    
    def check_margin_warning(self, margin_level: float) -> bool:
        """Check if margin level is below threshold and alert if needed"""
        if margin_level > 0 and margin_level < self.margin_warning_threshold:
            self.alert_margin_warning(margin_level)
            return True
        return False
    
    def check_new_positions(self, current_position_count: int, positions_df):
        """Check if new positions were opened and alert"""
        if current_position_count > self.last_position_count:
            # Get new positions
            new_count = current_position_count - self.last_position_count
            if new_count > 0 and not positions_df.empty:
                # Alert for new positions (show the first new one as example)
                for idx, row in positions_df.tail(new_count).iterrows():
                    self.alert_new_position(
                        int(row['ticket']),
                        row['symbol'],
                        row['type'],
                        row['volume']
                    )
        self.last_position_count = current_position_count
    
    
    def alert_economic_event(self, event_title: str, message: str, is_urgent: bool = False):
        """Alert for high-impact economic events"""
        title = "📅 Economic Calendar Alert"
        if is_urgent:
            title = "🚨 URGENT: High Impact Event"
            # Urgent sound (similar to margin warning)
            self.send_sound_alert(2000, 1000, alert_type='economic_urgent')
            priority = "urgent"
            tags = ["rotating_light", "chart_with_downwards_trend"]
        else:
            # Standard info sound
            self.send_sound_alert(1000, 500, alert_type='economic_info')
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

    def add_alert(self, alert_type: str, message: str, data: Optional[Dict] = None):
        """Add a generic alert to history (called by other services)"""
        alert = {
            'type': alert_type,
            'title': alert_type.replace('_', ' ').title(),
            'message': message,
            'timestamp': self._get_timestamp(),
        }
        if data:
            alert.update(data)
            
        self._add_to_history(alert)

    def get_alert_history(self, limit: int = 50) -> list:
        """Get recent alert history"""
        return self.alert_history[-limit:] if len(self.alert_history) > limit else self.alert_history
    
    def disable_all_financial_alerts(self):
        """Disable all financial alerts (called when all positions are closed)"""
        self.data_storage.disable_all_financial_alerts()
        # Reset triggered alerts set
        self.triggered_financial_alerts.clear()
        logger.info("All financial alerts disabled (all positions closed)")
    
    def clear_all_financial_alerts(self):
        """Remove all financial alerts"""
        self.data_storage.clear_all_financial_alerts()
        # Reset triggered alerts set
        self.triggered_financial_alerts.clear()
        logger.info("All financial alerts cleared")
    
    def clear_alert_history(self):
        """Clear alert history"""
        self.alert_history = []
        self.data_storage.clear_alert_history()
        logger.info("Alert history cleared")
    
    def _add_to_history(self, alert: Dict):
        """Add alert to history and save (keeps last 10)"""
        self.alert_history.append(alert)
        # Keep only last 10 and save
        if len(self.alert_history) > 10:
            self.alert_history = self.alert_history[-10:]
        self.data_storage.save_alert_history(self.alert_history, max_items=10)
    
    def set_margin_warning_threshold(self, threshold: float):
        """Set margin warning threshold"""
        self.margin_warning_threshold = threshold
    
    
    def load_config(self):
        """Load alerts configuration from storage"""
        config = self.data_storage.load_alerts_config()
        # Configuration is accessed via data_storage when needed
    
    def check_financial_alerts(self, current_profit: float, account_equity: float):
        """Check if current profit triggers any financial alerts"""
        config = self.data_storage.load_alerts_config()
        financial_alerts = config.get('financial_alerts', [])
        
        for alert in financial_alerts:
            if not alert.get('enabled', True):
                continue
            
            alert_id = alert.get('id')
            alert_type = alert.get('type')  # 'profit', 'loss', 'profit_pct', 'loss_pct'
            threshold_value = alert.get('value', 0)
            
            triggered = False
            
            # Check account percentage based alerts
            if alert_type == 'profit_pct':
                threshold = account_equity * (threshold_value / 100)
                triggered = current_profit >= threshold
            elif alert_type == 'loss_pct':
                threshold = account_equity * (threshold_value / 100)
                triggered = current_profit <= -abs(threshold)
            elif alert_type == 'profit':
                # For profit alerts, threshold should be positive and trigger when profit >= threshold
                threshold = abs(threshold_value)  # Ensure positive
                triggered = current_profit >= threshold
            elif alert_type == 'loss':
                # For loss alerts, allow negative values directly
                # If user enters -300, it means alert when profit <= -300
                # If user enters 300, we treat it as -300 (for backwards compatibility)
                if threshold_value < 0:
                    threshold = threshold_value  # Use negative value directly
                else:
                    threshold = -abs(threshold_value)  # Convert positive to negative
                triggered = current_profit <= threshold
            
            # Only alert once per threshold crossing
            if triggered and alert_id not in self.triggered_financial_alerts:
                self.triggered_financial_alerts.add(alert_id)
                self._trigger_financial_alert(alert, current_profit, account_equity)
            elif not triggered and alert_id in self.triggered_financial_alerts:
                # Reset if value goes back below/above threshold
                self.triggered_financial_alerts.discard(alert_id)
    
    def _trigger_financial_alert(self, alert: Dict, current_profit: float, account_equity: float):
        """Trigger a financial alert"""
        alert_type = alert.get('type')
        threshold_value = alert.get('value', 0)
        sound_config = alert.get('sound', {})
        
        # Determine title and message based on alert type
        if alert_type == 'profit':
            title = "💰 Profit Target Reached"
            message = f"Profit reached {current_profit:.2f} (Target: {abs(threshold_value):.2f})"
            sound_type = 'profit_threshold'
        elif alert_type == 'loss':
            # Normalize threshold display (always show as negative for loss)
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
        
        # Send notifications
        self.send_desktop_notification(title, message)
        
        # Use custom sound if provided, otherwise use default
        if sound_config.get('frequency') and sound_config.get('duration'):
            self.send_sound_alert(
                frequency=sound_config.get('frequency', 1000),
                duration=sound_config.get('duration', 500),
                alert_type=sound_type
            )
        else:
            self.send_sound_alert(alert_type=sound_type)
        
        self.send_email_alert(title, message)
        
        # Add to history
        self._add_to_history({
            'type': 'financial_alert',
            'alert_type': alert_type,
            'title': title,
            'message': message,
            'timestamp': self._get_timestamp(),
        })
    
    def get_financial_alerts(self) -> List[Dict]:
        """Get all configured financial alerts"""
        config = self.data_storage.load_alerts_config()
        return config.get('financial_alerts', [])
    
    def add_financial_alert(self, alert_type: str, value: float, sound_config: Dict) -> str:
        """Add a new financial alert"""
        return self.data_storage.add_financial_alert(alert_type, value, sound_config)
    
    def remove_financial_alert(self, alert_id: str):
        """Remove a financial alert"""
        self.data_storage.remove_financial_alert(alert_id)
        self.triggered_financial_alerts.discard(alert_id)
    
    def update_financial_alert(self, alert_id: str, updates: Dict):
        """Update a financial alert"""
        self.data_storage.update_financial_alert(alert_id, updates)
    
    def update_sound_settings(self, alert_type: str, sound_config: Dict):
        """Update sound settings for a specific alert type"""
        config = self.data_storage.load_alerts_config()
        if 'sound_settings' not in config:
            config['sound_settings'] = {}
        if alert_type not in config['sound_settings']:
            config['sound_settings'][alert_type] = {}
        config['sound_settings'][alert_type].update(sound_config)
        self.data_storage.save_alerts_config(config)
    
    def get_sound_settings(self) -> Dict:
        """Get all sound settings"""
        config = self.data_storage.load_alerts_config()
        return config.get('sound_settings', {})
    
    def _get_timestamp(self) -> str:
        """Get current timestamp as string"""
        from datetime import datetime
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    def check_notification_status(self) -> Dict[str, Any]:
        """Check the status of desktop notifications and return diagnostic information"""
        status = {
            'enabled': self.enable_desktop,
            'plyer_available': False,
            'plyer_error': None,
            'powershell_available': False,
            'powershell_error': None,
            'platform': None,
            'primary_method': None,
            'recommendations': []
        }
        
        try:
            import platform
            status['platform'] = platform.system()
        except:
            pass
        
        # On Windows, PowerShell is the primary method
        if status['platform'] == "Windows":
            try:
                import subprocess
                # Check if we can run poweshell
                subprocess.run(["powershell", "-Command", "Write-Host 'Test'"], check=True, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
                status['powershell_available'] = True
                status['primary_method'] = "PowerShell (Windows native toast)"
            except Exception as e:
                status['powershell_error'] = str(e)
                status['recommendations'].append(f"⚠️ Error checking PowerShell: {e}")
                status['primary_method'] = "plyer (fallback - PowerShell failed)"
            
            # Check plyer as fallback
            try:
                from plyer import notification
                status['plyer_available'] = True
                if not status['powershell_available']:
                    status['primary_method'] = "plyer (fallback - PowerShell unavailable)"
            except ImportError as e:
                status['plyer_error'] = str(e)
                if not status['powershell_available']:
                    status['recommendations'].append("Install plyer as fallback: pip install plyer")
        else:
            # On other platforms, plyer is primary
            try:
                from plyer import notification
                status['plyer_available'] = True
                status['primary_method'] = "plyer"
            except ImportError as e:
                status['plyer_error'] = str(e)
                status['recommendations'].append("Install plyer: pip install plyer")
        
        if not status['enabled']:
            status['recommendations'].append("Enable desktop notifications in Alert Settings sidebar")
        
        return status


