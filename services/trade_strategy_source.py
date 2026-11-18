"""Evidence-based attribution shared by live positions and historical deals."""
import json
import os
import re
from typing import Any


def strategy_source(item: dict[str, Any], *, origin: str = "mt5_position") -> dict[str, Any]:
    strategy = item.get("strategy") or item.get("strategy_name")
    attribution = "explicit" if strategy else "unknown"
    magic = item.get("magic")
    try:
        mapping = json.loads(os.getenv("MT5_STRATEGY_MAGIC_MAP", "{}"))
        mapped = mapping.get(str(int(magic))) if isinstance(mapping, dict) and magic else None
    except (ValueError, TypeError, OverflowError):
        mapped = None
    if not strategy and isinstance(mapped, str) and mapped.strip():
        strategy, attribution = mapped.strip(), "magic"
    if not strategy:
        tag = re.match(r"^\s*(ICT|DST)(?=$|[\s:|/#_-])", str(item.get("comment") or ""), re.I)
        if tag:
            strategy, attribution = tag[1].upper(), "comment"
    return {"origin": origin, "magic": magic, "comment": item.get("comment"),
            "strategy": strategy or None, "attribution": attribution}
