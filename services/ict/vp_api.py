"""Presentation shaping for persisted value-profile diagnostic artifacts."""
from __future__ import annotations

from datetime import datetime
import math
import time
from typing import Any

from services.ict.vp_metrics import roadmap


_ACTIVE = {"queued", "running"}


def _epoch(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else None
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        result = parsed.timestamp()
    except (TypeError, ValueError, OverflowError, OSError):
        return None
    return result if math.isfinite(result) else None


def _heartbeat_limit(tick_poll_seconds: float) -> float:
    return max(120.0, 3 * float(tick_poll_seconds))


def worker_heartbeat(
    status: dict | None, *, tick_poll_seconds: float, now_epoch: float | None = None,
) -> dict:
    """Shape the persisted ICT worker heartbeat without reading the bridge."""
    status = status if isinstance(status, dict) else {}
    at = status.get("heartbeat_at") or status.get("updated_at")
    heartbeat_epoch = _epoch(at)
    now = time.time() if now_epoch is None else now_epoch
    age = now - heartbeat_epoch if heartbeat_epoch is not None else None
    limit = _heartbeat_limit(tick_poll_seconds)
    return {
        "status": "unknown" if age is None else "fresh" if 0 <= age <= limit else "stale",
        "at": at,
        "age_seconds": age,
        "max_age_seconds": limit,
    }


def effective_status(
    run: dict | None, *, tick_poll_seconds: float, now_epoch: float | None = None,
) -> str:
    """Derive stalled for display only; never mutate the persisted run state."""
    if run is None:
        return "not_started"
    status = str(run.get("status") or "unknown")
    heartbeat_epoch = _epoch(run.get("heartbeat_at"))
    now = time.time() if now_epoch is None else now_epoch
    if (
        status in _ACTIVE and heartbeat_epoch is not None
        and now - heartbeat_epoch > _heartbeat_limit(tick_poll_seconds)
    ):
        return "stalled"
    return status


def diagnostic_report(
    run: dict | None, runs: list[dict], worker_status: dict | None, *,
    source: str, kind: str, tick_poll_seconds: float, now_epoch: float | None = None,
) -> dict:
    """Return only the selected run's persisted summary and derived presentation."""
    return {
        "run": run,
        "runs": runs,
        "summary": run.get("summary") if run is not None else None,
        "roadmap": roadmap(run),
        "effective_status": effective_status(
            run, tick_poll_seconds=tick_poll_seconds, now_epoch=now_epoch,
        ),
        "worker_heartbeat": worker_heartbeat(
            worker_status, tick_poll_seconds=tick_poll_seconds, now_epoch=now_epoch,
        ),
        "source": source,
        "kind": kind,
    }


def chart_value_profile(observation: dict | None, run: dict | None) -> dict | None:
    """Embed an included persisted observation; never derive one from chart bars."""
    if not isinstance(observation, dict) or not isinstance(run, dict):
        return None
    if observation.get("status") != "included" or observation.get("run_id") != run.get("run_id"):
        return None
    profile = observation.get("profile")
    if not isinstance(profile, dict):
        return None
    summary = run.get("summary")
    partial = summary.get("partial") if isinstance(summary, dict) else None
    if partial is None:
        partial = run.get("status") in _ACTIVE
    return {
        **profile,
        "run_id": run.get("run_id"),
        "run_status": run.get("status"),
        "partial": partial,
        "diagnostics": observation.get("diagnostics"),
    }
