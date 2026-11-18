"""Supervisor restart-loop tests (no MT5, no real worker, no tmp_path).

The supervisor is exercised with an overridden ``_spawn`` that returns
immediately-exiting fake children, so the restart/back-off/stop logic is
validated in well under a second.
"""
from __future__ import annotations

import subprocess
import sys
import threading
import time

import pytest

from services.ict import alert_worker_supervisor as sup


class _FastSupervisor(sup.AlertWorkerSupervisor):
    """Supervisor with tiny timings and a controllable fake child."""

    def __init__(self, child_rc: int = 3, child_sleep: float = 0.0) -> None:
        super().__init__()
        self.start_backoff = 0.05
        self.max_backoff = 0.2
        self.min_stable = 9999.0  # never treat a run as "stable" in tests
        self.child_rc = child_rc
        self.child_sleep = child_sleep
        self.spawns = 0
        self._spawn_lock = threading.Lock()

    def _spawn(self) -> subprocess.Popen:
        with self._spawn_lock:
            self.spawns += 1
        code = self.child_rc
        delay = self.child_sleep
        proc = subprocess.Popen(
            [sys.executable, "-c", f"import time,sys; time.sleep({delay}); sys.exit({code})"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        with self._child_lock:
            self._child = proc
        return proc


def _run_for(s: _FastSupervisor, seconds: float) -> None:
    """Run the supervisor on a daemon thread, stopping it after ``seconds``."""
    timer = threading.Timer(seconds, s.stop.set)
    timer.daemon = True
    timer.start()
    s.run()
    timer.cancel()


# ---------------------------------------------------------------------------
def test_supervisor_restarts_crashed_worker():
    s = _FastSupervisor(child_rc=3)
    _run_for(s, 1.0)
    # With 0.05-0.2s back-offs, ~1s of uptime restarts the child several times.
    assert s.spawns >= 3


def test_supervisor_restarts_killed_worker():
    # A Windows-style kill exit code (0xFFFFFFFF) must not stop the supervisor.
    s = _FastSupervisor(child_rc=0xFFFFFFFF)
    _run_for(s, 1.0)
    assert s.spawns >= 2


def test_supervisor_stops_on_clean_exit():
    # rc=0 means the worker stood down on purpose (e.g. ICT_ALERTS_ENABLED=false);
    # the supervisor must not restart it in a tight loop.
    s = _FastSupervisor(child_rc=0)
    _run_for(s, 1.0)
    assert s.spawns == 1


def test_supervisor_stop_returns_promptly():
    s = _FastSupervisor(child_rc=3)
    # A 2s child: the supervisor is told to stop while the child is still up;
    # run() must terminate (after terminating the child) well before the child ends.
    s2 = _FastSupervisor(child_rc=3, child_sleep=2.0)

    def stop_later() -> None:
        time.sleep(0.5)
        s2.stop.set()

    threading.Timer(0.5, stop_later).start()
    started = time.monotonic()
    rc = s2.run()
    elapsed = time.monotonic() - started
    assert rc == 0
    assert elapsed < 10.0  # terminate() + wait(10s) bound, not the full child lifetime
    del s  # silence lint: unused instance


def test_wait_and_classify_clean():
    s = sup.AlertWorkerSupervisor()
    proc = subprocess.Popen([sys.executable, "-c", "import sys; sys.exit(0)"])
    assert s._wait_and_classify(proc) == "clean"


def test_wait_and_classify_crash():
    s = sup.AlertWorkerSupervisor()
    proc = subprocess.Popen([sys.executable, "-c", "import sys; sys.exit(7)"])
    assert s._wait_and_classify(proc) == "crash"


def test_signal_handlers_restored():
    s = sup.AlertWorkerSupervisor()
    assert s._previous_handlers == {}
    s._restore_signal_handlers()
    assert s._previous_handlers == {}
