"""Read-only health of EdgeFinder's external ``context.v1.json``.

Aware publication times are converted to UTC; legacy naive times mean UTC,
not MT5 server time. Future publications are invalid. The unrelated technical
``market_context.v1.json`` fixture is never read here.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path


def context_status(directory: Path, max_age_seconds: float, *, now: datetime | None = None) -> dict:
    path = Path(directory) / "context.v1.json"
    result = {"status": "unavailable", "reason": "missing", "path": str(path),
              "age_seconds": None, "usable": False, "payload": None,
              "live_items": [], "coverage": {"live": 0, "suppressed": 0, "total": 0}}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return result
    except OSError:
        return {**result, "reason": "unreadable"}
    except (ValueError, UnicodeError):
        return {**result, "reason": "invalid_json"}
    if (not isinstance(payload, dict) or type(payload.get("schema_version")) is not int
            or payload["schema_version"] != 1 or payload.get("contract") != "context"
            or not isinstance(payload.get("scores"), list)
            or not all(isinstance(s, dict) and isinstance(s.get("symbol"), str)
                       for s in payload["scores"])
            or not isinstance(payload.get("high_impact_events"), list)
            or not all(isinstance(e, dict) for e in payload["high_impact_events"])
            or not isinstance(payload.get("warnings", []), list)
            or not isinstance(payload.get("quality_summary", {}), dict)):
        return {**result, "reason": "invalid_schema"}
    result["payload"] = payload
    try:
        generated = datetime.fromisoformat(str(payload.get("generated_at")).replace("Z", "+00:00"))
        if generated.tzinfo is None:
            generated = generated.replace(tzinfo=timezone.utc)
        current = now if now is not None else datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        age = (current - generated).total_seconds()
    except (TypeError, ValueError, OverflowError):
        return {**result, "reason": "invalid_timestamp"}
    result["age_seconds"] = age
    if age < 0:
        return {**result, "reason": "future_timestamp"}
    status = payload.get("status", "unknown")
    if status not in ("live", "delayed", "mixed"):
        return {**result, "status": status if isinstance(status, str) else "unavailable",
                "reason": "producer_" + str(status)}
    if age > max_age_seconds:
        return {**result, "status": "stale", "reason": "stale"}
    scores = payload["scores"]
    live = [s for s in scores if str(s.get("quality") or "live").lower() in {"live", "delayed"}]
    suppressed = len(scores) - len(live)
    result["coverage"] = {"live": len(live), "suppressed": suppressed, "total": len(scores)}
    if not live:
        return {**result, "status": "fixture" if scores else "unavailable", "reason": "no_live_scores"}
    return {**result, "status": "mixed" if suppressed else status,
            "reason": "partial_coverage" if suppressed or status == "mixed" else "ok",
            "usable": True, "live_items": live}
