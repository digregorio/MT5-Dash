"""Configuration management for MetaTrader Dashboard"""
import json
import os
from dotenv import load_dotenv
from pathlib import Path

load_dotenv()

# MetaTrader 5 Configuration
MT5_PATH = os.getenv("MT5_PATH", "")  # Path to MT5 terminal if needed
_raw_login = os.getenv("MT5_LOGIN")
try:
    MT5_LOGIN = int(_raw_login) if _raw_login else None
except ValueError:
    raise ValueError(f"MT5_LOGIN must be an integer, got { _raw_login!r }")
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

# Live signal feature toggle
# Disabled by default so signal generation is opt-in and never surprises the operator.
ENABLE_SIGNALS = os.getenv("ENABLE_SIGNALS", "false").lower() == "true"

# Runtime ownership
# Deprecated compatibility setting. The API is always bridge-only; it never owns MT5.
OPERATIONAL_API_OWNS_RUNTIME = False
OPERATIONAL_BRIDGE_DIR = Path(os.getenv("OPERATIONAL_BRIDGE_DIR", str(Path(__file__).parent / "data" / "operational_bridge")))
# Optional local-console token. When set, every /api/* mutation must present it.
OPERATIONAL_API_TOKEN = os.getenv("OPERATIONAL_API_TOKEN", "").strip()
OPERATIONAL_REQUIRE_AUTH = os.getenv("OPERATIONAL_REQUIRE_AUTH", "false").lower() == "true"
OPERATIONAL_SNAPSHOT_MAX_AGE = float(os.getenv("OPERATIONAL_SNAPSHOT_MAX_AGE", "5"))
OPERATIONAL_COMMAND_TIMEOUT = float(os.getenv("OPERATIONAL_COMMAND_TIMEOUT", "30"))
# The API is intended for the local console. Mutations still require
# confirm=true and pass the runtime's MT5/account safety validation.
# Fail closed: mutations require explicit operator enablement in .env.
OPERATIONAL_ALLOW_COMMANDS = os.getenv("OPERATIONAL_ALLOW_COMMANDS", "false").lower() == "true"

# Shared JSON contracts produced by the EdgeFinder clone (aliases, universe,
# context). Read-only for the Dash; no code is imported across projects.
SHARED_CONTRACTS_DIR = Path(os.getenv("SHARED_CONTRACTS_DIR", str(Path(__file__).parent / "shared-contracts")))
# Contract payloads older than this are treated as stale by consumers.
SHARED_CONTEXT_MAX_AGE_SECONDS = float(os.getenv("SHARED_CONTEXT_MAX_AGE_SECONDS", str(6 * 3600)))

# MT5 server clock offset relative to UTC (hours). Used when the worker cannot
# derive it from a live tick. Most brokers run UTC+2 (winter) / UTC+3 (summer).
MT5_SERVER_UTC_OFFSET_HOURS = float(os.getenv("MT5_SERVER_UTC_OFFSET_HOURS", "2"))

# ICT/SMC alert engine (separate process, read-only against the worker).
ICT_ALERTS_ENABLED = os.getenv("ICT_ALERTS_ENABLED", "true").lower() == "true"
ICT_TIMEFRAMES = [part.strip().upper() for part in os.getenv("ICT_TIMEFRAMES", "H4,H1,M15").split(",") if part.strip()]
ICT_HTF_TIMEFRAME = os.getenv("ICT_HTF_TIMEFRAME", "H4").strip().upper()
ICT_BARS = int(os.getenv("ICT_BARS", "400"))
ICT_PROXIMITY_ATR = float(os.getenv("ICT_PROXIMITY_ATR", "0.5"))
ICT_MIN_SETUP_SCORE = int(os.getenv("ICT_MIN_SETUP_SCORE", "70"))
ICT_ALERT_COOLDOWN_SECONDS = int(os.getenv("ICT_ALERT_COOLDOWN_SECONDS", "1800"))
ICT_TICK_POLL_SECONDS = float(os.getenv("ICT_TICK_POLL_SECONDS", "20"))
ICT_UNIVERSE_LIMIT = int(os.getenv("ICT_UNIVERSE_LIMIT", "80"))

# Per-symbol daily cap on PRICE_* proximity alerts (0 = unlimited). Keeps the

# alert feed/notification channel usable; structural alerts are not capped.

ICT_PRICE_ALERTS_PER_DAY = int(os.getenv("ICT_PRICE_ALERTS_PER_DAY", "24"))

# Symmetric news blackout: setups are suppressed this many minutes AFTER a

# high-impact release as well (the before-window is 30 min in the engine).

ICT_NEWS_BLACKOUT_AFTER_MIN = int(os.getenv("ICT_NEWS_BLACKOUT_AFTER_MIN", "30"))

# Trade ideas (docs/PLANO_ALERTAS_ICT_IA.md, phases 1-2). A setup with at least
# ICT_IDEA_MIN_SCORE becomes an idea that is followed until its outcome (liquidity
# target before stop, after an M5 confirmation). Only ideas with tier A/A+ (score
# >= ICT_NOTIFY_MIN_SCORE) reach the desktop; once the calibration model ships, the
# gate becomes its expected R (p x RR - (1 - p)) >= ICT_NOTIFY_MIN_EXP_R.
ICT_IDEA_MIN_SCORE = int(os.getenv("ICT_IDEA_MIN_SCORE", "55"))
ICT_NOTIFY_MIN_SCORE = int(os.getenv("ICT_NOTIFY_MIN_SCORE", "70"))
ICT_NOTIFY_MIN_EXP_R = float(os.getenv("ICT_NOTIFY_MIN_EXP_R", "0.15"))
ICT_MIN_RR_CONFIRMED = float(os.getenv("ICT_MIN_RR_CONFIRMED", "1.0"))
# Desktop only by default: Windows toast window + sound, never the phone.
ICT_PUSH_PER_DAY = int(os.getenv("ICT_PUSH_PER_DAY", "20"))
ICT_NOTIFY_NTFY = os.getenv("ICT_NOTIFY_NTFY", "false").lower() == "true"
ICT_DASHBOARD_URL = os.getenv("ICT_DASHBOARD_URL", "http://127.0.0.1:5173").rstrip("/")
# M5 bars kept per symbol with ideas in progress (7000 bars ~ 24 days of a 24/7 market,
# longer than the longest idea: H4 = 7 d to the zone + 8 h to confirm + 12 d of trade).
ICT_M5_BARS_KEEP = int(os.getenv("ICT_M5_BARS_KEEP", "7000"))
# Optional JSON overrides of services.ict.engine.DEFAULT_CONFIG, e.g. {"min_rr": 2.0}.
try:
    ICT_ENGINE_CONFIG = json.loads(os.getenv("ICT_ENGINE_CONFIG", "") or "{}")
except ValueError:
    ICT_ENGINE_CONFIG = {}
if not isinstance(ICT_ENGINE_CONFIG, dict):
    ICT_ENGINE_CONFIG = {}

# F5: retencao das tabelas de maior crescimento (alerts, commands_audit, JSONL diario).
ICT_RETENTION_DAYS = int(os.getenv("ICT_RETENTION_DAYS", "90"))
# Auto-disarm protections when an authoritative account sample shows zero
# positions. This is the fail-safe default: thresholds are scoped to the
# operation that armed them, so an armed plan from a previous cycle must
# never fire on a new trade. Set to "false" only if you accept the risk of a
# stale threshold closing the next position the moment it opens.
OPERATIONAL_AUTO_DISABLE_WHEN_FLAT = os.getenv("OPERATIONAL_AUTO_DISABLE_WHEN_FLAT", "true").lower() == "true"

# Profit Management
DEFAULT_TAKE_PROFIT_TARGET = float(os.getenv("DEFAULT_TAKE_PROFIT_TARGET", "0.0"))
AUTO_CLOSE_ON_TARGET = os.getenv("AUTO_CLOSE_ON_TARGET", "false").lower() == "true"

# Economic calendar: how often the cache may be refreshed (hours).
# D1: weekly by default (168h). The feed is non-critical and MT5-free;
# a dedicated job refreshes it, never the 60s notification hot loop.
CALENDAR_REFRESH_HOURS = float(os.getenv("CALENDAR_REFRESH_HOURS", "168"))

# Indicator Cache Configuration
# Path to store persistent indicator cache files (JSON format)
DATA_DIR = Path(__file__).parent / "data"
INDICATOR_CACHE_DIR = Path(os.getenv("INDICATOR_CACHE_DIR", str(DATA_DIR / "indicator_cache")))
INDICATOR_CACHE_ENABLED = os.getenv("INDICATOR_CACHE_ENABLED", "true").lower() == "true"


# External Data APIs (SMT Divergence Strategy)
FRED_API_KEY = os.getenv("FRED_API_KEY", "")  # FRED API key for US10Y data
DXY_SYMBOL = os.getenv("DXY_SYMBOL", "USDX-MAR26")  # Default DXY symbol (e.g., USDX-MAR26)


