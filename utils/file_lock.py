"""Simple cross-thread file lock registry.

This is a lightweight in-process lock to prevent concurrent reads/writes from
corrupting JSON files when Streamlit triggers overlapping refreshes.

Note: This does not provide cross-process locking.
"""

from __future__ import annotations

import threading
from pathlib import Path


_LOCKS: dict[str, threading.Lock] = {}


def get_lock(path: Path) -> threading.Lock:
    key = str(path.resolve())
    lock = _LOCKS.get(key)
    if lock is None:
        lock = threading.Lock()
        _LOCKS[key] = lock
    return lock
