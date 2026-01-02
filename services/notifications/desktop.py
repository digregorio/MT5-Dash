"""Desktop Notification Provider

Handles Windows toast notifications and cross-platform fallback via plyer.
"""

import logging
import platform
import subprocess
from typing import Optional

from services.notifications.base import NotificationProvider

logger = logging.getLogger(__name__)


class DesktopNotificationProvider(NotificationProvider):
    """Desktop notification provider using Windows Toast or plyer fallback."""
    
    def __init__(self, enabled: bool = True, app_name: str = "MetaTrader Dash"):
        """Initialize desktop notification provider.
        
        Args:
            enabled: Whether desktop notifications are enabled.
            app_name: Application name shown in notifications.
        """
        super().__init__(enabled)
        self._app_name = app_name
        self._system = platform.system()
    
    @property
    def name(self) -> str:
        return "Desktop"
    
    def send(self, title: str, message: str, **kwargs) -> bool:
        """Send a desktop notification.
        
        On Windows, uses PowerShell toast notifications.
        On other platforms, falls back to plyer.
        
        Args:
            title: Notification title.
            message: Notification body.
            **kwargs: Optional 'timeout' (seconds).
        
        Returns:
            True if notification was sent successfully.
        """
        if not self.enabled:
            logger.debug("Desktop notifications are disabled")
            return False
        
        if self._system == "Windows":
            success = self._send_windows_toast(title, message)
            if success:
                return True
            # Fallback to plyer on Windows if toast fails
            logger.debug("Windows toast failed, trying plyer fallback")
        
        return self._send_plyer(title, message, timeout=kwargs.get('timeout', 10))
    
    def _send_windows_toast(self, title: str, message: str) -> bool:
        """Send Windows toast notification using PowerShell."""
        try:
            # Escape single quotes for PowerShell
            safe_title = title.replace("'", "''")
            safe_message = message.replace("'", "''")
            
            ps_script = f"""
            $ErrorActionPreference = 'Stop'
            $notificationTitle = '{safe_title}'
            $notificationText = '{safe_message}'
            
            [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
            $template = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
            
            $textNodes = $template.GetElementsByTagName("text")
            $textNodes.Item(0).AppendChild($template.CreateTextNode($notificationTitle)) > $null
            $textNodes.Item(1).AppendChild($template.CreateTextNode($notificationText)) > $null
            
            $toast = [Windows.UI.Notifications.ToastNotification]::new($template)
            $notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("{self._app_name}")
            $notifier.Show($toast)
            """
            
            subprocess.run(
                ["powershell", "-Command", ps_script],
                check=True,
                capture_output=True,
                creationflags=subprocess.CREATE_NO_WINDOW
            )
            
            self._log_send(title, True)
            return True
            
        except subprocess.CalledProcessError as e:
            error_msg = e.stderr.decode('utf-8', errors='ignore') if e.stderr else str(e)
            logger.error(f"PowerShell notification failed: {error_msg}")
            return False
        except Exception as e:
            logger.error(f"Error sending Windows notification: {e}")
            return False
    
    def _send_plyer(self, title: str, message: str, timeout: int = 10) -> bool:
        """Send notification using plyer (cross-platform fallback)."""
        try:
            from plyer import notification
            notification.notify(
                title=title,
                message=message,
                timeout=timeout,
                app_name=self._app_name,
                app_icon=None
            )
            self._log_send(title, True)
            return True
        except ImportError:
            logger.error("plyer library not installed. Install with: pip install plyer")
            return False
        except Exception as e:
            self._log_send(title, False, str(e))
            return False
    
    def is_available(self) -> bool:
        """Check if desktop notifications are available."""
        if self._system == "Windows":
            try:
                subprocess.run(
                    ["powershell", "-Command", "Write-Host 'Test'"],
                    check=True,
                    capture_output=True,
                    creationflags=subprocess.CREATE_NO_WINDOW
                )
                return True
            except Exception:
                pass
        
        # Check plyer availability
        try:
            from plyer import notification
            return True
        except ImportError:
            return False
