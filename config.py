"""Configuration management for MetaTrader Dashboard"""
import os
from dotenv import load_dotenv
from pathlib import Path

load_dotenv()

# MetaTrader 5 Configuration
MT5_PATH = os.getenv("MT5_PATH", "")  # Path to MT5 terminal if needed
MT5_LOGIN = int(os.getenv("MT5_LOGIN", "0")) if os.getenv("MT5_LOGIN") else None
MT5_PASSWORD = os.getenv("MT5_PASSWORD", "")
MT5_SERVER = os.getenv("MT5_SERVER", "")

# Dashboard Configuration
REFRESH_INTERVAL = int(os.getenv("REFRESH_INTERVAL", "2"))  # seconds
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

# Alert Configuration
ENABLE_DESKTOP_NOTIFICATIONS = os.getenv("ENABLE_DESKTOP_NOTIFICATIONS", "true").lower() == "true"
ENABLE_SOUND_ALERTS = os.getenv("ENABLE_SOUND_ALERTS", "true").lower() == "true"

# Email Configuration (optional)
EMAIL_ENABLED = os.getenv("EMAIL_ENABLED", "false").lower() == "true"
EMAIL_SMTP_SERVER = os.getenv("EMAIL_SMTP_SERVER", "smtp.gmail.com")
EMAIL_SMTP_PORT = int(os.getenv("EMAIL_SMTP_PORT", "587"))
EMAIL_USERNAME = os.getenv("EMAIL_USERNAME", "")
EMAIL_PASSWORD = os.getenv("EMAIL_PASSWORD", "")
EMAIL_TO = os.getenv("EMAIL_TO", "")

# ntfy.sh Push Notifications (Mobile)
NTFY_ENABLED = os.getenv("NTFY_ENABLED", "false").lower() == "true"
NTFY_SERVER = os.getenv("NTFY_SERVER", "https://ntfy.sh")  # Can self-host
NTFY_TOPIC = os.getenv("NTFY_TOPIC", "")  # Your unique topic name
NTFY_PRIORITY = os.getenv("NTFY_PRIORITY", "default")  # min, low, default, high, urgent

# Signal/Backtest Feature Toggle
# DISABLED by default - feature deprecated due to poor backtest results
# To re-enable, set ENABLE_SIGNALS=true in .env file
ENABLE_SIGNALS = os.getenv("ENABLE_SIGNALS", "false").lower() == "true"

# Profit Management
DEFAULT_TAKE_PROFIT_TARGET = float(os.getenv("DEFAULT_TAKE_PROFIT_TARGET", "0.0"))
AUTO_CLOSE_ON_TARGET = os.getenv("AUTO_CLOSE_ON_TARGET", "false").lower() == "true"

# Indicator Cache Configuration
# Path to store persistent indicator cache files (JSON format)
DATA_DIR = Path(__file__).parent / "data"
INDICATOR_CACHE_DIR = Path(os.getenv("INDICATOR_CACHE_DIR", str(DATA_DIR / "indicator_cache")))
INDICATOR_CACHE_ENABLED = os.getenv("INDICATOR_CACHE_ENABLED", "true").lower() == "true"


# External Data APIs (SMT Divergence Strategy)
FRED_API_KEY = os.getenv("FRED_API_KEY", "")  # FRED API key for US10Y data
DXY_SYMBOL = os.getenv("DXY_SYMBOL", "USDX-MAR26")  # Default DXY symbol (e.g., USDX-MAR26)


