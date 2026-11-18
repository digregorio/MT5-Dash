"""Atomic local transport between the MT5 worker and the web API.

The worker remains the only process that talks to MetaTrader 5.  The API writes
small command files and reads worker snapshots, so restarting a browser or API
process cannot create a second MT5 owner.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from config import OPERATIONAL_BRIDGE_DIR, OPERATIONAL_COMMAND_TIMEOUT
from services.data_storage import FileLock

_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{8,128}$")


class OperationalBridge:
    """File-based IPC using atomic replace operations.

    Each command is an individual JSON file.  This avoids read-modify-write
    races between a web process and the worker and works on Windows without an
    external broker.
    """

    def __init__(self, root: Optional[Path | str] = None):
        self.root = Path(root or OPERATIONAL_BRIDGE_DIR)
        self.pending_dir = self.root / "pending"
        self.processing_dir = self.root / "processing"
        self.results_dir = self.root / "results"
        self.snapshot_path = self.root / "snapshot.json"
        self.owner_path = self.root / "worker.owner"
        self._audit_lock = threading.RLock()
        self._command_file_lock = self.root / "command_queue"
        for directory in (
            self.pending_dir,
            self.processing_dir,
            self.results_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _process_alive(pid: int) -> bool:
        if pid <= 0:
            return False
        if os.name != "nt":
            try:
                os.kill(pid, 0)
                return True
            except OSError:
                return False
        try:
            import ctypes
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            handle = kernel32.OpenProcess(0x1000, False, pid)
            if not handle:
                return False
            exit_code = ctypes.c_ulong()
            try:
                if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                    return False
                return exit_code.value == 259  # STILL_ACTIVE
            finally:
                kernel32.CloseHandle(handle)
        except (AttributeError, OSError):
            return False

    def acquire_worker(self) -> None:
        """Acquire exclusive ownership, recovering only a dead worker lock."""
        try:
            fd = os.open(self.owner_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(str(os.getpid()))
                handle.flush()
                os.fsync(handle.fileno())
        except FileExistsError as exc:
            try:
                owner_pid = int(self.owner_path.read_text(encoding="utf-8").strip())
            except (OSError, ValueError):
                owner_pid = 0
            if self._process_alive(owner_pid):
                raise RuntimeError(f"Another operational worker owns {self.root}") from exc
            self.owner_path.unlink(missing_ok=True)
            self.acquire_worker()

    def release_worker(self) -> None:
        try:
            self.owner_path.unlink(missing_ok=True)
        except OSError:
            pass

    @staticmethod
    def _write_atomic(path: Path, payload: dict[str, Any]) -> None:
        """Write JSON atomically, retrying transient Windows replace locks.

        Readers never see a partial snapshot.  Windows can briefly reject
        ``os.replace`` while another process is closing a handle; retry that
        narrow hand-off instead of dropping an otherwise valid publication.
        """
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, default=str)
                handle.flush()
                os.fsync(handle.fileno())
            last_error = None
            for attempt in range(5):
                try:
                    os.replace(temporary, path)
                    return
                except PermissionError as exc:
                    last_error = exc
                    if attempt == 4:
                        raise
                    time.sleep(0.05 * (attempt + 1))
            if last_error is not None:
                raise last_error
        finally:
            # A failed replace must not leave a pile of stale temporary files.
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass

    @staticmethod
    def validate_id(value: str) -> str:
        value = str(value)
        if not _SAFE_ID.fullmatch(value):
            raise ValueError("Invalid command id")
        return value

    @staticmethod
    def _read_json(path: Path) -> Optional[dict[str, Any]]:
        try:
            with path.open("r", encoding="utf-8") as handle:
                value = json.load(handle)
            return value if isinstance(value, dict) else None
        except (OSError, json.JSONDecodeError, TypeError):
            return None

    def publish_snapshot(self, snapshot: dict[str, Any]) -> dict[str, Any]:
        """Publish a complete snapshot without exposing partial JSON."""
        envelope = {
            "schema_version": 1,
            "published_at": time.time(),
            **snapshot,
        }
        self._write_atomic(self.snapshot_path, envelope)
        return envelope

    def read_snapshot(self, max_age: Optional[float] = None) -> Optional[dict[str, Any]]:
        """Read the latest snapshot, optionally rejecting stale worker data."""
        snapshot = self._read_json(self.snapshot_path)
        if snapshot is None:
            return None
        if snapshot.get("schema_version") != 1:
            snapshot["schema_error"] = "Unsupported worker snapshot schema"
            snapshot["stale"] = True
        if max_age is not None:
            published_at = snapshot.get("published_at", 0.0)
            if not isinstance(published_at, (int, float)) or time.time() - published_at > max_age:
                snapshot["stale"] = True
        return snapshot

    @staticmethod
    def fingerprint_command(action: str, payload: Optional[dict[str, Any]] = None) -> str:
        canonical = json.dumps({"action": action.upper().strip(), "payload": payload or {}}, sort_keys=True, default=str)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def submit_command(
        self,
        action: str,
        payload: Optional[dict[str, Any]] = None,
        request_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Queue one idempotent command for the worker."""
        command_id = self.validate_id(request_id) if request_id else uuid.uuid4().hex
        fingerprint = self.fingerprint_command(action, payload)
        # The idempotency check and queue write must be one cross-process
        # transaction so concurrent API calls cannot enqueue the same request.
        with FileLock(self._command_file_lock, timeout=2.0):
            existing = self.read_result(command_id)
            if existing is not None and existing.get("fingerprint") != fingerprint:
                raise ValueError("request_id was already used with another command payload")
            if existing is not None:
                return existing
            pending_path = self.pending_dir / f"{command_id}.json"
            pending = self._read_json(pending_path)
            processing_path = self.processing_dir / f"{command_id}.json"
            processing = self._read_json(processing_path)
            for active in (pending, processing):
                if active is not None:
                    if active.get("fingerprint") != fingerprint:
                        raise ValueError("request_id is already active with another command payload")
                    return active
            command = {
                "schema_version": 1,
                "id": command_id,
                "action": action,
                "payload": payload or {},
                "fingerprint": fingerprint,
                "submitted_at": time.time(),
            }
            self._write_atomic(self.pending_dir / f"{command_id}.json", command)
            return command

    def read_result(self, command_id: str) -> Optional[dict[str, Any]]:
        """Read a completed command result, if available."""
        safe_id = self.validate_id(command_id)
        return self._read_json(self.results_dir / f"{safe_id}.json")

    def wait_for_result(self, command_id: str, timeout: float = OPERATIONAL_COMMAND_TIMEOUT) -> Optional[dict[str, Any]]:
        """Wait for a worker result without executing any MT5 code in the caller."""
        safe_id = self.validate_id(command_id)
        deadline = time.monotonic() + max(0.0, float(timeout))
        while True:
            result = self.read_result(safe_id)
            if result is not None:
                return result
            if time.monotonic() >= deadline:
                return None
            time.sleep(0.05)

    def cleanup(self, *, result_max_age: float = 86400.0, temp_max_age: float = 3600.0) -> None:
        """Remove old result/temp files while preserving pending work."""
        now = time.time()
        for directory in (self.results_dir, self.root):
            if not directory.exists():
                continue
            for path in directory.glob("*.tmp") if directory == self.root else directory.glob("*.json"):
                try:
                    if now - path.stat().st_mtime > (temp_max_age if path.suffix == ".tmp" else result_max_age):
                        path.unlink(missing_ok=True)
                except OSError:
                    continue

    def recover_processing(self, max_age: float = OPERATIONAL_COMMAND_TIMEOUT) -> None:
        """Replay only reads. A crashed mutation has an unknown outcome."""
        with FileLock(self._command_file_lock, timeout=2.0):
            now = time.time()
            for source in self.processing_dir.glob("*.json"):
                command = self._read_json(source)
                submitted_at = command.get("submitted_at", 0) if command else 0
                if command and not str(command.get('action', '')).upper().startswith('GET_'):
                    command['_processing_path'] = str(source)
                    self.complete_command(command, success=False,
                                          error='execution_outcome_unknown_after_restart; manual reconciliation required')
                    continue
                if isinstance(submitted_at, (int, float)) and now - submitted_at <= max_age:
                    try:
                        os.replace(source, self.pending_dir / source.name)
                    except OSError:
                        continue
                else:
                    source.unlink(missing_ok=True)

    def claim_pending(self, limit: int = 20) -> list[dict[str, Any]]:
        """Atomically move pending commands to processing and return them.

        Commands execute oldest-first (by ``submitted_at``). Sorting by the
        random UUID filename would run a later enable/disable save before an
        earlier one whenever the worker queues more than one command.
        """
        claimed: list[dict[str, Any]] = []
        with FileLock(self._command_file_lock, timeout=2.0):
            def _submitted(path: Path) -> float:
                cmd = self._read_json(path)
                ts = cmd.get("submitted_at") if cmd else 0
                return float(ts) if isinstance(ts, (int, float)) else 0.0

            sources = sorted(self.pending_dir.glob("*.json"), key=lambda p: (_submitted(p), p.name))[:limit]
            for source in sources:
                target = self.processing_dir / source.name
                try:
                    os.replace(source, target)
                except OSError:
                    continue
                command = self._read_json(target)
                if command is not None:
                    command["_processing_path"] = str(target)
                    submitted_at = command.get("submitted_at", 0)
                    command["_expired"] = not isinstance(submitted_at, (int, float)) or time.time() - submitted_at > OPERATIONAL_COMMAND_TIMEOUT
                    claimed.append(command)
                else:
                    target.unlink(missing_ok=True)
        return claimed

    def append_audit(self, entry: dict[str, Any]) -> None:
        """Append a durable command audit record through the same atomic bridge."""
        audit_path = self.root / "audit.json"
        with self._audit_lock:
            with FileLock(audit_path, timeout=2.0):
                existing = self._read_json(audit_path) or {"items": []}
                items = existing.get("items") if isinstance(existing.get("items"), list) else []
                items.append({"recorded_at": time.time(), **entry})
                self._write_atomic(audit_path, {"schema_version": 1, "items": items[-1000:]})

    def complete_command(
        self,
        command: dict[str, Any],
        *,
        success: bool,
        result: Any = None,
        error: Optional[str] = None,
    ) -> dict[str, Any]:
        """Persist a command result and remove its processing file."""
        command_id = self.validate_id(str(command["id"]))
        response = {
            "schema_version": 1,
            "id": command_id,
            "action": command.get("action"),
            "fingerprint": command.get("fingerprint") or self.fingerprint_command(str(command.get("action", "")), command.get("payload")),
            "success": success,
            "result": result,
            "error": error,
            "completed_at": time.time(),
        }
        self._write_atomic(self.results_dir / f"{command_id}.json", response)
        processing_path = command.get("_processing_path")
        if processing_path:
            Path(processing_path).unlink(missing_ok=True)
        return response
