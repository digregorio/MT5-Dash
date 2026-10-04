"""Disk cache for free, rate-limited feeds.

The calendar feed and the FXSSI page are free and rate limited (the calendar
returns 429 when polled aggressively). An in-process cache only helps while the
API stays up, so restarts used to re-hit the source. This caches the raw body
on disk with a TTL and serves it when the network is unavailable *and* the copy
is within a longer grace window — a stale-but-labelled fallback beats a silent
empty reading.
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Callable

logger = logging.getLogger(__name__)

CACHE_DIR = Path(os.getenv("STORE_DIR", "data/store")).parent / "cache" / "feeds"


def _path(key: str) -> Path:
    safe = "".join(char if char.isalnum() or char in "-_" else "_" for char in key)
    return CACHE_DIR / f"{safe}.cache"


def read(key: str, ttl_seconds: float) -> str | None:
    """Cached body when it is younger than ``ttl_seconds``, else None."""
    path = _path(key)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    if time.time() - float(payload.get("stored_at", 0)) > ttl_seconds:
        return None
    body = payload.get("body")
    return body if isinstance(body, str) else None


def read_any_age(key: str) -> tuple[str, float] | None:
    """Cached body regardless of age, with its age in seconds."""
    path = _path(key)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    body = payload.get("body")
    if not isinstance(body, str):
        return None
    return body, max(0.0, time.time() - float(payload.get("stored_at", 0)))


def write(key: str, body: str) -> None:
    from data.history import _atomic_write_json

    path = _path(key)
    try:
        _atomic_write_json(path, {"stored_at": time.time(), "body": body})
    except OSError as exc:  # pragma: no cover - cache must never break a request
        logger.warning("feed cache write failed for %s: %s", key, exc)


def fetch_cached(
    key: str,
    fetch: Callable[[], str],
    ttl_seconds: float,
    stale_grace_seconds: float = 0.0,
) -> tuple[str, str]:
    """Return ``(body, origin)``.

    ``origin`` is ``"cache"`` for a fresh cached copy, ``"network"`` for a live
    fetch, or ``"stale_cache"`` when the source failed and ``stale_grace_seconds``
    still allows serving the older copy.
    """
    cached = read(key, ttl_seconds)
    if cached is not None:
        return cached, "cache"
    try:
        body = fetch()
    except Exception:
        if stale_grace_seconds > 0:
            fallback = read_any_age(key)
            if fallback is not None and fallback[1] <= stale_grace_seconds:
                logger.warning("serving %s from cache (%.0fs old); source failed", key, fallback[1])
                return fallback[0], "stale_cache"
        raise
    write(key, body)
    return body, "network"
