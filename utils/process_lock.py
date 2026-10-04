"""Small cross-platform process lock for operational ownership."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Optional


class ProcessLock:
    """Exclusive lock held for the lifetime of a worker/runtime."""

    def __init__(self, key: str, directory: Optional[Path] = None):
        root = directory or Path(__file__).resolve().parent.parent / "data" / "locks"
        root.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
        self.path = root / f"operational-{digest}.lock"
        self._handle = None
        self._locked = False

    def acquire(self) -> bool:
        """Attempt a non-blocking exclusive lock."""
        if self._locked:
            return True
        self._handle = self.path.open("a+b")
        try:
            self._handle.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(self._handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._locked = True
            return True
        except (BlockingIOError, OSError):
            self._handle.close()
            self._handle = None
            return False

    def release(self) -> None:
        """Release the lock and close its handle."""
        if self._handle is None:
            return
        try:
            if self._locked:
                if os.name == "nt":
                    import msvcrt

                    self._handle.seek(0)
                    msvcrt.locking(self._handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(self._handle.fileno(), fcntl.LOCK_UN)
        finally:
            self._handle.close()
            self._handle = None
            self._locked = False

    def __enter__(self) -> "ProcessLock":
        if not self.acquire():
            raise RuntimeError(f"Operational lock is already held: {self.path}")
        return self

    def __exit__(self, *_args) -> None:
        self.release()
