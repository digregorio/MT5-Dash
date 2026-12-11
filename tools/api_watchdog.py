"""Watchdog for the zombie-API failure mode (Phase 5 / T5.1).

A uvicorn process can stay alive while its listening socket is gone
(Windows ProactorEventLoop + WinError 64). This watchdog checks, every
10 s: (1) a TCP listener accepts on 127.0.0.1:<port>, (2) /health answers.
It restarts the API only after sustained listener absence (>= 3 checks),
caps restarts at 3/hour, and never restarts a merely slow API.

Windows only (uses PowerShell process matching like stop_dashboard.bat).
The restart command mirrors run_dashboard.bat exactly (SelectorEventLoop
flag, append to api.log).

Usage:
    py -3.14 tools/api_watchdog.py [--port 8000] [--once]
"""
import argparse
import logging
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

logger = logging.getLogger("api_watchdog")
ROOT = Path(__file__).resolve().parent.parent


def decide(*, listener: bool, health_ok: bool, absent_checks: int, restarts_last_hour: int) -> str:
    """Pure decision: none | log | wait | restart | alert (spec 6.3 table)."""
    if listener:
        return "none" if health_ok else "log"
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
    launch = (
        f'py -3.14 -u -m uvicorn api.main:app --host 127.0.0.1 --port {port} '
        "--loop asyncio:SelectorEventLoop >> api.log 2>&1"
    )
    subprocess.Popen(["cmd", "/c", launch], cwd=ROOT, creationflags=0x08000000)  # CREATE_NO_WINDOW


def run(port: int = 8000, once: bool = False) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    absent = 0
    restarts: list[datetime] = []
    cooldown_until = 0.0
    while True:
        listener = check_listener(port)
        health_ok = check_health(port) if listener else False
        absent = 0 if listener else absent + 1
        restarts = [t for t in restarts if datetime.now() - t < timedelta(hours=1)]
        action = decide(listener=listener, health_ok=health_ok,
                        absent_checks=absent, restarts_last_hour=len(restarts))
        logger.info("listener=%s health_ok=%s absent=%s action=%s", listener, health_ok, absent, action)
        if action == "restart" and time.time() >= cooldown_until:
            logger.error("restarting API on port %s (sustained listener absence)", port)
            restart_api(port)
            restarts.append(datetime.now())
            absent = 0
            cooldown_until = time.time() + 60
        elif action == "alert":
            logger.error("API listener absent and restart cap reached; operator action needed")
        if once:
            return
        time.sleep(10)


def main() -> None:
    if sys.platform != "win32":
        raise SystemExit("api_watchdog targets the Windows zombie-API failure mode")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    run(port=args.port, once=args.once)


if __name__ == "__main__":
    main()
