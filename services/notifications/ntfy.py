"""Ntfy.sh Notification Provider

Handles push notifications via ntfy.sh for mobile alerts.
"""

import logging
import threading
from typing import Any, List

import requests

from services.notifications.base import NotificationProvider

logger = logging.getLogger(__name__)


class NtfyNotificationProvider(NotificationProvider):
    """Ntfy.sh push notification provider.
    
    Sends notifications in a background thread to avoid blocking.
    Uses Python requests for reliable JSON delivery and UTF-8 handling.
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

    def send_with_receipt(self, title: str, message: str, **kwargs) -> dict[str, Any]:
        """Opt-in synchronous HTTP acceptance evidence; never human delivery.

        Unlike ``send()``, this waits for the shared transport (10s timeout).
        ``accepted`` means an HTTP 2xx response, ``failed`` means explicit HTTP
        rejection or a preflight/configuration error, and ``unknown`` means the
        publish may have happened without an acknowledgement. In particular a
        request timeout is NOT safe evidence for an automatic retry.
        """
        if not self.enabled:
            return {"status": "failed", "receipt": None, "http_status": None, "reason": "disabled"}
        if not self._topic:
            return {"status": "failed", "receipt": None, "http_status": None, "reason": "not_configured"}
        return self._send_notification(title, message, kwargs.get("priority", self._default_priority), kwargs.get("tags", []),
                                       allow_redirects=False)
    
    def _send_notification(
        self,
        title: str,
        message: str,
        priority: str,
        tags: List[str],
        *,
        allow_redirects: bool = True,
    ) -> dict[str, Any]:
        """Shared transport for the asynchronous and receipt-bearing entrypoints."""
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
            
            # Use requests with json parameter to automatically handle:
            # 1. Content-Type: application/json
            # 2. UTF-8 encoding of the body (emojis)
            # Receipt mode must not mistake a redirected GET/login page for
            # publish acceptance. Legacy asynchronous sends retain redirects.
            response = requests.post(url, json=payload, timeout=10, allow_redirects=allow_redirects)
            
            if 200 <= response.status_code < 300:
                logger.info(f"ntfy.sh HTTP accepted: {title}")
                return {"status": "accepted", "receipt": "ntfy_http_accepted", "http_status": response.status_code, "reason": None}
            else:
                logger.error(f"ntfy.sh error {response.status_code}: {response.text}")
                return {"status": "failed", "receipt": None, "http_status": response.status_code, "reason": "http_error"}

        except (requests.exceptions.InvalidURL, requests.exceptions.MissingSchema, requests.exceptions.InvalidSchema) as e:
            logger.error(f"Invalid ntfy.sh request: {e}")
            return {"status": "failed", "receipt": None, "http_status": None, "reason": "invalid_request"}
        except requests.RequestException as e:
            logger.error(f"Error sending ntfy.sh notification: {e}")
            return {"status": "unknown", "receipt": "unconfirmed", "http_status": None,
                    "reason": "timeout" if isinstance(e, requests.Timeout) else "transport_error"}
        except Exception as e:
            logger.error(f"Unexpected error in ntfy.sh provider: {e}")
            return {"status": "unknown", "receipt": "unconfirmed", "http_status": None, "reason": "unexpected_error"}
    
    def is_available(self) -> bool:
        """Check if ntfy is configured."""
        return bool(self._topic)
