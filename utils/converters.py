"""Type conversion and parsing utilities."""

from datetime import datetime
from typing import Any

def safe_float(value: Any, default: float = 0.0) -> float:
    """Safely convert value to float."""
    try:
        if value is None:
            return default
        return float(value)
    except Exception:
        return default

def parse_timestamp(ts: Any) -> float:
    """Parse timestamp into epoch seconds."""
    if not ts:
        return 0.0

    if isinstance(ts, (int, float)):
        return float(ts)

    if isinstance(ts, datetime):
        return ts.timestamp()

    if isinstance(ts, str):
        # Fast path for the known format "YYYY-MM-DD HH:MM:SS"
        if len(ts) == 19 and ts[4] == '-' and ts[10] == ' ':
            try:
                return datetime.strptime(ts, "%Y-%m-%d %H:%M:%S").timestamp()
            except ValueError:
                pass
        
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
            try:
                return datetime.strptime(ts, fmt).timestamp()
            except Exception:
                pass

        try:
            return datetime.fromisoformat(ts.replace('Z', '+00:00')).timestamp()
        except Exception:
            return 0.0

    return 0.0
