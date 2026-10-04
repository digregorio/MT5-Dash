"""Supervisor: restart the EdgeFinder refresh worker when it is dead or mute.

The launcher (.bat) only starts the worker at boot; a crash hours later went
unnoticed for 9.5h (stale status, dead pid). Run this every 5 minutes from the
Windows Task Scheduler (see scripts/register_worker_supervisor.bat):

    py scripts/ensure_edgefinder_worker.py            # check + restart if needed
    py scripts/ensure_edgefinder_worker.py --check    # exit 1 when intervention needed

A restart is a fresh detached process; the store lock guarantees a single
writer, so a racing supervisor can never duplicate the worker.
"""
from __future__ import annotations

import datetime
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATUS = ROOT / "data" / "store" / "refresh_worker_status.json"
MAX_SILENCE_SECONDS = 300.0


def _alive(pid: int) -> bool:
    try:
        import ctypes

        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return False
        ctypes.windll.kernel32.CloseHandle(handle)
        return True
    except (OSError, ValueError, AttributeError):
        return False


def check() -> tuple[bool, str]:
    """Return (healthy, reason). Healthy = live pid AND fresh heartbeat."""
    try:
        payload = json.loads(STATUS.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return False, f"status unreadable: {exc}"
    try:
        updated = datetime.datetime.fromisoformat(str(payload.get("updated_at")))
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=datetime.timezone.utc)
        age = (datetime.datetime.now(datetime.timezone.utc) - updated).total_seconds()
    except (TypeError, ValueError):
        return False, "status has no parseable updated_at"
    pid = payload.get("pid")
    if not isinstance(pid, int) or not _alive(pid):
        return False, f"worker pid {pid} is not alive (heartbeat age {age:.0f}s)"
    if age > MAX_SILENCE_SECONDS:
        return False, f"worker mute for {age:.0f}s (> {MAX_SILENCE_SECONDS:.0f}s)"
    return True, f"worker pid {pid} alive, heartbeat {age:.0f}s old"


def ensure() -> int:
    healthy, reason = check()
    print(f"supervisor: {reason}")
    if healthy:
        return 0
    print("supervisor: restarting refresh worker")
    logs = ROOT / "logs"
    logs.mkdir(exist_ok=True)
    with (logs / "edgefinder_worker.stdout.log").open("ab") as out:
        subprocess.Popen(
            [sys.executable, "-u", "-m", "jobs.refresh_worker"],
            cwd=str(ROOT),
            stdout=out,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "DETACHED_PROCESS", 0),
        )
    return 0


if __name__ == "__main__":
    if "--check" in sys.argv:
        healthy, reason = check()
        print(reason)
        raise SystemExit(0 if healthy else 1)
    raise SystemExit(ensure())
