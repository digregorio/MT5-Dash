"""Ntfy.sh Notification Provider

Handles push notifications via ntfy.sh for mobile alerts.
"""

import base64
import json
import logging
import subprocess
import threading
from typing import List, Optional

from services.notifications.base import NotificationProvider

logger = logging.getLogger(__name__)


class NtfyNotificationProvider(NotificationProvider):
    """Ntfy.sh push notification provider.
    
    Sends notifications in a background thread to avoid blocking.
    Uses PowerShell with Base64-encoded JSON payload to avoid encoding issues.
    """
    
    DEFAULT_SERVER = "https://ntfy.sh"
    DEFAULT_PRIORITY = "default"
    
    def __init__(
        self,
        enabled: bool = False,
        server: str = "",
        topic: str = "",
        default_priority: str = "default"
    ):
        """Initialize ntfy notification provider.
        
        Args:
            enabled: Whether ntfy notifications are enabled.
            server: ntfy server URL (default: https://ntfy.sh).
            topic: ntfy topic name (required).
            default_priority: Default priority (min, low, default, high, urgent).
        """
        super().__init__(enabled)
        self._server = server or self.DEFAULT_SERVER
        self._topic = topic
        self._default_priority = default_priority
    
    @property
    def name(self) -> str:
        return "Ntfy"
    
    def send(self, title: str, message: str, **kwargs) -> bool:
        """Send a push notification via ntfy.sh.
        
        Runs in a background thread to avoid blocking the main thread.
        
        Args:
            title: Notification title.
            message: Notification body.
            **kwargs:
                - priority: Override priority (min, low, default, high, urgent).
                - tags: List of emoji tags (e.g., ['money_with_wings', 'chart']).
        
        Returns:
            True if notification was queued successfully.
        """
        if not self.enabled:
            logger.debug("ntfy.sh notifications are disabled")
            return False
        
        if not self._topic:
            logger.warning("ntfy.sh topic not configured")
            return False
        
        priority = kwargs.get('priority', self._default_priority)
        tags = kwargs.get('tags', [])
        
        # Run in background thread
        thread = threading.Thread(
            target=self._send_notification,
            args=(title, message, priority, tags),
            daemon=True
        )
        thread.start()
        
        logger.debug(f"ntfy.sh notification queued: {title}")
        return True
    
    def _send_notification(
        self,
        title: str,
        message: str,
        priority: str,
        tags: List[str]
    ):
        """Send notification in background thread."""
        try:
            url = f"{self._server}/{self._topic}"
            
            payload = {
                "message": message,
                "title": title,
            }
            
            if priority:
                payload["priority"] = priority
            
            if tags:
                payload["tags"] = tags
            
            # Encode as Base64 to safely pass to PowerShell
            json_str = json.dumps(payload)
            b64_payload = base64.b64encode(json_str.encode('utf-8')).decode('ascii')
            
            ps_cmd = f'''
$OutputEncoding = [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$b64 = "{b64_payload}"
$jsonBytes = [System.Convert]::FromBase64String($b64)
$json = [System.Text.Encoding]::UTF8.GetString($jsonBytes)

Invoke-RestMethod -Uri "{url}" -Method Post -Body $json -ContentType "application/json; charset=utf-8"
'''
            
            result = subprocess.run(
                ["powershell", "-Command", ps_cmd],
                capture_output=True,
                timeout=15,
                creationflags=subprocess.CREATE_NO_WINDOW
            )
            
            if result.returncode == 0:
                logger.info(f"ntfy.sh notification sent: {title}")
            else:
                stderr = result.stderr.decode('utf-8', errors='ignore') if result.stderr else ''
                logger.error(f"ntfy.sh PowerShell error: {stderr}")
                
        except subprocess.TimeoutExpired:
            logger.error("ntfy.sh notification timed out")
        except Exception as e:
            logger.error(f"Error sending ntfy.sh notification: {e}")
    
    def is_available(self) -> bool:
        """Check if ntfy is configured."""
        return bool(self._topic)
