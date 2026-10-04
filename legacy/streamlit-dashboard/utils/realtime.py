"""Shared helpers for real-time UI sections.

Goal: keep real-time refresh behavior consistent across tabs while minimizing
flicker and duplicated error-handling code.

This module is intentionally small and UI-oriented.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Optional

import streamlit as st


@dataclass
class RealtimeStatus:
    ok: bool
    last_updated: Optional[float] = None
    error: Optional[str] = None


def render_realtime_status(
    *,
    key_prefix: str,
    now_ts: float,
    ok: bool,
    error: Optional[str] = None,
) -> RealtimeStatus:
    """Render a small, stable status line and keep last-success timestamp.

    - Avoids spinners (which can feel like flicker when running every second)
    - On error, shows warning + last-successful update time

    The caller should pass `now_ts=time.time()`.
    """

    last_ok_key = f"_{key_prefix}_last_ok"
    last_ok = float(st.session_state.get(last_ok_key, 0.0) or 0.0)

    if ok:
        st.session_state[last_ok_key] = now_ts
        st.caption(f"Last updated: {datetime.now().strftime('%H:%M:%S')}")
        return RealtimeStatus(ok=True, last_updated=now_ts)

    # error path
    from utils.emojis import WARNING

    st.warning(f"{WARNING} {error or 'Temporarily unavailable'}")
    if last_ok:
        st.caption(f"Last successful update: {datetime.fromtimestamp(last_ok).strftime('%H:%M:%S')}")

    return RealtimeStatus(ok=False, last_updated=last_ok or None, error=error)


def safe_call(fn: Callable[[], object], *, error_prefix: str) -> tuple[bool, Optional[object], Optional[str]]:
    """Call `fn` and convert exceptions to (ok, value, error_message)."""
    try:
        return True, fn(), None
    except Exception as e:
        return False, None, f"{error_prefix}: {e}"
