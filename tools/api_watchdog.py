"""Watchdog for the zombie-API failure mode (Phase 5 / T5.1).

A uvicorn process can stay alive while its listening socket is gone
(Windows ProactorEventLoop + WinError 64). This watchdog checks, every
10 s: (1) a TCP listener accepts on 127.0.0.1:<port>, (2) /health answers.
It restarts the API only after sustained listener absence (>= 3 checks),
caps restarts at 3/hour, and never restarts a merely slow API.

Windows only (uses PowerShell process matching like stop_dashboard.bat).
Restarts go through start_api.cmd (the single launch-command source).
Supervision: run it from run_dashboard.bat and/or as the scheduled task
MT5Dash-APIWatchdog (see tools/install_watchdog_task.ps1); its heartbeat
file logs/watchdog_heartbeat.json is surfaced by the API /health endpoint.

Usage:
    py -3.14 tools/api_watchdog.py [--port 8000] [--once]
"""
import argparse
import json
import logging
import os
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

logger = logging.getLogger("api_watchdog")
ROOT = Path(__file__).resolve().parent.parent


def decide(*, listener: bool, health_ok: bool, absent_checks: int, restarts_last_hour: int,
           health_fail_checks: int = 0) -> str:
    """Pure decision: none | log | wait | restart | alert (spec 6.3 table).

    Hung-loop path: the kernel completes the TCP handshake into the listen
    backlog even when the event loop is wedged, so /health failures with a
    listener present escalate log -> alert (>=6) -> restart (>=12, capped).
    Conservative by design: a merely slow API under load must not restart.
    """
    if listener:
        if health_ok:
            return "none"
        if health_fail_checks >= 12:
            return "alert" if restarts_last_hour >= 3 else "restart"
        if health_fail_checks >= 6:
            return "alert"
        return "log"
    if absent_checks < 3:
        return "wait"
    if restarts_last_hour >= 3:
        return "alert"
    return "restart"


def check_listener(port: int, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def check_health(port: int, timeout: float = 10.0) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=timeout) as resp:
            return resp.status == 200
    except Exception:  # noqa: BLE001 - any failure is just "not ok"
        return False


def restart_api(port: int) -> None:
    """Stop the (zombie) API by command line and relaunch it like the launcher."""
    stop_cmd = (
        "Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | "
        f"Where-Object {{ $_.Name -like 'py*.exe' -and $_.CommandLine -like '*uvicorn api.main:app*--port {port}*' }} | "
        "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", stop_cmd], check=False,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(2)
    # Single source of truth for the launch command: start_api.cmd (repo root).
    log_fh = open(ROOT / "api.log", "a", encoding="utf-8")
    proc = subprocess.Popen(
        ["cmd", "/c", "call", "start_api.cmd", str(port)],
        cwd=ROOT, stdout=log_fh, stderr=subprocess.STDOUT, creationflags=0x08000000,
    )
    log_fh.close()
    return proc


def write_heartbeat(path: Path, state: dict) -> None:
    """Atomically replace the heartbeat file the API /health endpoint reads."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"ts": time.time(), **state}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    tmp.replace(path)


_LOCK_FH = None


def _acquire_single_instance() -> bool:
    """One watchdog at a time (launcher + scheduled task may both start it).
    Windows byte-range lock on logs/watchdog.lock, held for process life."""
    global _LOCK_FH
    import msvcrt

    lock_path = ROOT / "logs" / "watchdog.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(lock_path, "a+")
    try:
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        fh.close()
        return False
    fh.seek(0)
    fh.write(str(os.getpid()))
    fh.flush()
    _LOCK_FH = fh
    return True


def run(port: int = 8000, once: bool = False, heartbeat_path: Path | None = None,
        log_file: Path | None = None) -> None:
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    if log_file is not None:
        from logging.handlers import RotatingFileHandler

        log_file = Path(log_file)
        log_file.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(log_file, maxBytes=5_000_000, backupCount=3, encoding="utf-8")
        handler.setFormatter(fmt)
        logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    else:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if not _acquire_single_instance():
        logger.error("another api_watchdog instance is already active; exiting")
        return
    if heartbeat_path is None:
        heartbeat_path = ROOT / "logs" / "watchdog_heartbeat.json"
    absent = 0
    health_fails = 0
    restarts: list[datetime] = []
    cooldown_until = 0.0
    prev_action = ""
    while True:
        listener = check_listener(port)
        health_ok = check_health(port) if listener else False
        absent = 0 if listener else absent + 1
        if listener and health_ok:
            health_fails = 0
        elif listener:
            health_fails += 1
        else:
            health_fails = 0
        restarts = [t for t in restarts if datetime.now() - t < timedelta(hours=1)]
        action = decide(listener=listener, health_ok=health_ok,
                        absent_checks=absent, restarts_last_hour=len(restarts),
                        health_fail_checks=health_fails)
        write_heartbeat(heartbeat_path, {
            "listener": listener, "health_ok": health_ok,
            "absent_checks": absent, "health_fail_checks": health_fails,
            "restarts_last_hour": len(restarts), "action": action,
        })
        logger.info("listener=%s health_ok=%s absent=%s health_fails=%s action=%s",
                    listener, health_ok, absent, health_fails, action)
        if action == "restart" and time.time() >= cooldown_until:
            logger.error("restarting API on port %s (action=restart)", port)
            restart_api(port)
            restarts.append(datetime.now())
            absent = 0
            health_fails = 0
            cooldown_until = time.time() + 60
        elif action == "alert" and prev_action != "alert":
            logger.error("API unhealthy and restart cap reached; operator action needed")
        prev_action = action
        if once:
            return
        time.sleep(10)


def main() -> None:
    if sys.platform != "win32":
        raise SystemExit("api_watchdog targets the Windows zombie-API failure mode")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--log-file", type=Path, default=None,
                        help="rotating log file (default: stderr, redirect by the launcher)")
    parser.add_argument("--heartbeat", type=Path, default=None,
                        help="heartbeat JSON path (default: logs/watchdog_heartbeat.json)")
    args = parser.parse_args()
    run(port=args.port, once=args.once, heartbeat_path=args.heartbeat, log_file=args.log_file)


if __name__ == "__main__":
    main()
