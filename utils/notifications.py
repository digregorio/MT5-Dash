"""Notification utilities for MetaTrader Dashboard"""
import logging
import platform
import os
from typing import Optional

logger = logging.getLogger(__name__)

def send_notification(title: str, message: str, timeout: int = 10, app_name: str = "MT5 Dashboard") -> bool:
    """
    Send a desktop notification using the most robust method available.
    
    Args:
        title: Notification title
        message: Notification content
        timeout: How long to show the notification (seconds)
        app_name: Name of the application
        
    Returns:
        bool: True if notification was sent successfully, False otherwise
    """
    system = platform.system()
    success = False
    
    # Try Streamlit toast first if we're in a streamlit environment
    # This ensures the user sees the message in the browser even if OS notifications fail
    try:
        import streamlit as st
        # We check if we're in a script run context by checking if st.session_state is accessible
        # or if we're not in a background thread that st doesn't like
        st.toast(f"**{title}**: {message}", icon="🔔")
        # Note: st.toast doesn't block and doesn't return a status, so we continue to OS notifications
    except:
        pass

    # Primary method for Windows: PowerShell XML Toast (Modern and highly reliable)
    if system == "Windows":
        if _send_windows_toast_powershell(title, message, app_name):
            logger.info(f"Desktop notification sent via PowerShell: {title}")
            return True

    # Secondary method: plyer (more robust than win10toast on newer Windows versions)
    try:
        from plyer import notification
        notification.notify(
            title=title,
            message=message,
            app_name=app_name,
            timeout=timeout
        )
        logger.info(f"Desktop notification sent via plyer: {title}")
        return True
    except (ImportError, Exception) as e:
        logger.debug(f"plyer notification failed: {e}")

    # Fallback for Windows: win10toast (deprecated but kept as last resort)
    if system == "Windows":
        try:
            from win10toast import ToastNotifier
            toaster = ToastNotifier()
            # We use threaded=True to avoid blocking the main thread
            toaster.show_toast(
                title=title,
                msg=message,
                duration=timeout,
                threaded=True
            )
            logger.info(f"Desktop notification sent via win10toast: {title}")
            return True
        except Exception as e:
            logger.error(f"Error sending notification via win10toast: {e}")
            
    return False

def _send_windows_toast_powershell(title: str, message: str, app_name: str) -> bool:
    """
    Send a modern Windows Toast notification using PowerShell and XML.
    This method is highly reliable on Windows 10/11 and shows content even when libraries fail.
    """
    import subprocess
    
    # Escape single quotes for PowerShell
    t = title.replace("'", "''")
    m = message.replace("'", "''")
    a = app_name.replace("'", "''")
    
    # PowerShell script to show a modern Toast notification
    # We use a simplified version that doesn't require complex assemblies if possible,
    # but the XML approach is the most robust for "content not showing" issues.
    ps_script = f"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null

$template = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$nodes = $template.GetElementsByTagName("text")
$nodes.Item(0).AppendChild($template.CreateTextNode('{t}')) | Out-Null
$nodes.Item(1).AppendChild($template.CreateTextNode('{m}')) | Out-Null

$toast = [Windows.UI.Notifications.ToastNotification]::new($template)
$notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{a}')
$notifier.Show($toast)
"""
    try:
        # Run PowerShell command
        subprocess.run(["powershell", "-Command", ps_script], capture_output=True, check=True)
        return True
    except Exception as e:
        logger.debug(f"PowerShell notification failed: {e}")
        # Fallback to a simpler BurntToast-like shell command if the XML one fails
        try:
            simple_ps = f"powershell -Command \"[void] [System.Reflection.Assembly]::LoadWithPartialName('System.Windows.Forms'); $objNotifyIcon = New-Object System.Windows.Forms.NotifyIcon; $objNotifyIcon.Icon = [System.Drawing.Icon]::ExtractAssociatedIcon((Get-Process -id $pid).Path); $objNotifyIcon.BalloonTipIcon = 'Info'; $objNotifyIcon.BalloonTipText = '{m}'; $objNotifyIcon.BalloonTipTitle = '{t}'; $objNotifyIcon.Visible = $True; $objNotifyIcon.ShowBalloonTip(10000)\""
            subprocess.run(simple_ps, shell=True, capture_output=True)
            return True
        except:
            return False

def check_notification_support() -> dict:
    """Check which notification methods are available on this system"""
    status = {
        "platform": platform.system(),
        "plyer_available": False,
        "win10toast_available": False
    }
    
    try:
        import plyer
        status["plyer_available"] = True
    except ImportError:
        pass
        
    if status["platform"] == "Windows":
        try:
            import win10toast
            status["win10toast_available"] = True
        except ImportError:
            pass
            
    return status
