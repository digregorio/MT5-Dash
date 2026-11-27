"""Supervisor that keeps the ICT alert worker alive across crashes.

Unlike running ``IctAlertWorker`` in-process, this supervisor launches the
worker as a **separate child process** (``py -m services.ict.alert_worker``)
and restarts it with exponential back-off whenever the child exits or is
killed. Because the supervisor itself is a distinct process, it survives the
child's death — a transient failure (bridge timeout, SQLite lock, a stray
``taskkill``, a terminal closed) never leaves the alert pipeline down.

Usage::

    py -m services.ict.alert_worker_supervisor

The child inherits the project working directory. Its stdout/stderr are
forwarded to the supervisor's own streams, so the usual log redirection
(``1>logs\\ict_alerts.log 2>&1``) captures both.

Environment overrides
---------------------
ICT_SUPERVISOR_START_BACKOFF_SECONDS   initial back-off between restarts (default 5)
ICT_SUPERVISOR_MAX_BACKOFF_SECONDS     capped back-off               (default 300)
ICT_SUPERVISOR_MIN_STABLE_SECONDS      worker uptime that resets back-off (default 300)
"""
from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
import threading
import time

logger = logging.getLogger("ict_alert_supervisor")


class AlertWorkerSupervisor:
    """Launches the alert worker as a child and restarts it on exit."""

    WORKER_MODULE = "services.ict.alert_worker"

    def __init__(self) -> None:
        self.start_backoff = float(os.getenv("ICT_SUPERVISOR_START_BACKOFF_SECONDS", "5"))
        self.max_backoff = float(os.getenv("ICT_SUPERVISOR_MAX_BACKOFF_SECONDS", "300"))
        self.min_stable = float(os.getenv("ICT_SUPERVISOR_MIN_STABLE_SECONDS", "300"))
        self.stop = threading.Event()
        self._child: subprocess.Popen | None = None
        self._child_lock = threading.Lock()
        self._pid = os.getpid()
        self._previous_handlers: dict[int, object] = {}

    # --------------------------------------------------------------- signals
    def _stop_handler(self, signum, _frame) -> None:  # noqa: ARG002
        logger.info("supervisor (pid %s) received signal %s - shutting down", self._pid, signum)
        self.stop.set()
        self._terminate_child()

    def _install_signal_handlers(self) -> None:
        """Install the stop handler, remembering the previous ones for restore."""
        self._previous_handlers: dict[int, object] = {}
        for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
            signum = getattr(signal, name, None)
            if signum is not None:
                try:
                    self._previous_handlers[signum] = signal.signal(signum, self._stop_handler)
                except (ValueError, OSError):
                    pass

    def _restore_signal_handlers(self) -> None:
        for signum, handler in getattr(self, "_previous_handlers", {}).items():
            try:
                signal.signal(signum, handler)
            except (ValueError, OSError, TypeError):
                pass
        self._previous_handlers = {}

    # --------------------------------------------------------------- child
    def _spawn(self) -> subprocess.Popen:
        cmd = [sys.executable, "-u", "-m", self.WORKER_MODULE]
        logger.info("spawning worker: %s (cwd=%s)", " ".join(cmd), os.getcwd())
        # Inherit the supervisor's stdout/stderr so the child's logs land in
        # the same redirected file (1>logs\ict_alerts.log 2>&1).
        proc = subprocess.Popen(cmd, cwd=os.getcwd())
        with self._child_lock:
            self._child = proc
        return proc

    def _terminate_child(self) -> None:
        with self._child_lock:
            child = self._child
            self._child = None
        if child is None:
            return
        try:
            child.terminate()
        except OSError:
            return
        try:
            child.wait(timeout=10)
        except subprocess.TimeoutExpired:
            logger.warning("worker did not exit after terminate - forcing kill")
            try:
                child.kill()
                child.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                pass

    # --------------------------------------------------------------- loop
    def _wait_and_classify(self, proc: subprocess.Popen) -> str:
        """Block until the child exits; return 'clean', 'crash' or 'killed'."""
        rc = proc.wait()
        if rc == 0:
            return "clean"
        # Windows reports a terminated process as 0xFFFFFFFF (a kill, not a crash).
        if rc == 0xFFFFFFFF or (rc < 0 and abs(rc) in (signal.SIGINT, signal.SIGTERM, getattr(signal, "SIGBREAK", -15))):
            return "killed"
        return "crash"

    def run(self) -> int:
        self._install_signal_handlers()
        # P2-01: a duplicate supervisor (e.g. double-clicked bat) must not
        # spawn duplicate workers racing on the lock. Probe the worker lock:
        # if another supervisor/worker already owns it, stand down.
        try:
            from utils.process_lock import ProcessLock as _Probe
            from pathlib import Path as _P
            import config as _cfg
            _probe = _Probe("ict_alert_worker_supervisor", _P(getattr(_cfg, "DATA_DIR", "data")))
            if not _probe.acquire():
                logger.error("another ICT alert supervisor is already running - exiting")
                return 1
            _probe.release()
        except Exception:  # noqa: BLE001 - lock probe is best-effort
            pass
        backoff = self.start_backoff
        restarts = 0

        logger.info(
            "ICT alert supervisor started (pid %s) backoff_start=%ss max=%ss",
            self._pid, self.start_backoff, self.max_backoff,
        )

        while not self.stop.is_set():
            started = time.monotonic()
            proc = self._spawn()
            outcome = self._wait_and_classify(proc)
            elapsed = time.monotonic() - started

            # A stable run resets the back-off to the minimum.
            if elapsed >= self.min_stable:
                backoff = self.start_backoff

            if self.stop.is_set():
                break
            if outcome == "clean":
                # Worker exited on its own with rc=0. Without --once that only
                # happens when ICT_ALERTS_ENABLED=false (or an internal stop),
                # so restarting in a tight loop is pointless - stand down.
                logger.info("worker exited cleanly (rc=0) after %.0fs - supervisor stopping", elapsed)
                break
            elif outcome == "killed":
                logger.warning("worker was signalled (killed) after %.0fs - restarting in %ss", elapsed, backoff)
            else:
                logger.warning("worker crashed (rc=%s) after %.0fs - restarting in %ss", proc.returncode, elapsed, backoff)
            restarts += 1

            # Sleep in small chunks so a shutdown signal is responsive.
            deadline = time.monotonic() + backoff
            while not self.stop.is_set() and time.monotonic() < deadline:
                time.sleep(min(0.5, max(0.0, deadline - time.monotonic())))

            # Exponential back-off, capped.
            backoff = min(self.max_backoff, backoff * 2)

        logger.info("supervisor stopping (restarts=%s)", restarts)
        self._terminate_child()
        return 0


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    try:
        return AlertWorkerSupervisor().run()
    except KeyboardInterrupt:  # noqa: BLE001
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
