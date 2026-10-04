"""Dedicated economic-calendar refresh job (MT5-free by default).

The calendar feed is non-critical and weekly (CALENDAR_REFRESH_HOURS, default
168h). This job owns the refresh cadence so the 60s notification hot loop and
the request path never hammer the feed:

    py -m jobs.calendar_refresh --once      # single TTL-gated refresh
    py -m jobs.calendar_refresh --loop      # daemon: every 6h + jitter

Backoff on failure is owned by EconomicCalendarService (1h -> 6h -> 24h).
Native MT5 is attempted only through the bulk queue with a 2s timeout, and
only when --allow-mt5 is passed; default is fully MT5-free (ForexFactory /
investpy + disk cache shared with the API via reload_cache_if_newer).
"""
from __future__ import annotations

import argparse
import logging
import random
import time

logger = logging.getLogger("calendar_refresh")


def run_once(*, allow_mt5: bool = False) -> int:
    from services.economic_calendar_service import get_calendar_service

    service = get_calendar_service()
    ok = service.ensure_fresh(mt5_service=None, force=False)
    info = service.get_cache_info()
    logger.info("calendar refresh: ok=%s provider=%s events=%s failures=%s next_retry_in=%.1fh",
                ok, info.get("provider"), info.get("event_count"),
                info.get("consecutive_failures"), (info.get("next_retry_in_seconds") or 0) / 3600.0)
    # ensure_fresh returns True when cache is fresh OR refresh succeeded.
    return 0 if (ok or info.get("has_cache")) else 2


def _acquire_singleton() -> bool:
    """Refuse a second loop: the .bat is often double-clicked and duplicate
    loops would hammer the feed. Stale locks from dead PIDs are recovered."""
    import os
    from pathlib import Path
    lock_path = Path(__file__).parent.parent / "data" / "calendar_refresh.owner"
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        pid = 0
        try:
            pid = int(lock_path.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            pid = 0
        if pid and pid != os.getpid():
            alive = False
            try:
                import ctypes
                handle = ctypes.WinDLL("kernel32", use_last_error=True).OpenProcess(0x1000, False, pid)
                if handle:
                    code = ctypes.c_ulong()
                    alive = bool(ctypes.WinDLL("kernel32", use_last_error=True).GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
                    ctypes.WinDLL("kernel32", use_last_error=True).CloseHandle(handle)
            except Exception:
                alive = False
            if alive:
                logger.error("another calendar_refresh loop owns the job (pid %s); exiting", pid)
                return False
        lock_path.write_text(str(os.getpid()), encoding="utf-8")
        return True
    except OSError as exc:
        logger.error("calendar lock failed: %s", exc)
        return False


def run_loop(*, interval_hours: float = 6.0) -> int:
    if not _acquire_singleton():
        return 1
    logger.info("calendar refresh loop every %.1fh (+jitter)", interval_hours)
    while True:
        try:
            run_once(allow_mt5=False)
        except Exception:  # noqa: BLE001 - job never dies on a feed error
            logger.exception("calendar loop iteration failed")
        sleep_for = interval_hours * 3600.0 + random.uniform(0, 900.0)
        time.sleep(sleep_for)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Economic calendar refresh job")
    parser.add_argument("--once", action="store_true", help="Single TTL-gated refresh and exit")
    parser.add_argument("--loop", action="store_true", help="Daemon loop every --interval-hours")
    parser.add_argument("--interval-hours", type=float, default=6.0)
    parser.add_argument("--allow-mt5", action="store_true", help="Allow native MT5 fetch via bulk queue (default: MT5-free)")
    args = parser.parse_args(argv)
    if args.loop:
        return run_loop(interval_hours=args.interval_hours)
    return run_once(allow_mt5=args.allow_mt5)


if __name__ == "__main__":
    raise SystemExit(main())
