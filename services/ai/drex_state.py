"""Canonical stamping for Drex state snapshots (Drex System One D1).

Every call to Drex sends a state snapshot. The stamp makes each snapshot
self-describing for the calibration pipeline: when the state was captured
(``as_of``, UTC) and which schema version produced it. Lookahead stays out by
construction — the caller builds the state from closed data only.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

STATE_SCHEMA_VERSION = 1


def stamp_state(state: Any) -> dict[str, Any]:
    """Return a copy of ``state`` with ``as_of`` and ``state_schema_version``.

    Idempotent: an already-stamped snapshot keeps its original stamp.
    """
    if not isinstance(state, dict):
        state = {}
    stamped = dict(state)
    stamped.setdefault("as_of", datetime.now(tz=timezone.utc).isoformat(timespec="seconds"))
    stamped.setdefault("state_schema_version", STATE_SCHEMA_VERSION)
    return stamped
