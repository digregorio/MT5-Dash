"""Windows-only accept-storm tests (slow, opt-in via env).

Main test: uvicorn with --loop asyncio:SelectorEventLoop survives a storm
of connection resets during accept (the zombie-API failure mode).
Sentinel: without the flag (Proactor), the listener still dies — if this
starts passing as ALIVE after a Python/uvicorn upgrade, the flag can go.

Enable:  $env:MT5_ACCEPT_STORM = "1"            (main test)
         $env:MT5_ACCEPT_STORM_SENTINEL = "1"   (sentinel test)
"""
import http.client
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPRO_DIR = Path(__file__).resolve().parent.parent / "tools" / "repro"
pytestmark = pytest.mark.skipif(
    sys.platform != "win32",
    reason="Windows-only event-loop failure mode",
)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _spawn_uvicorn(port: int, selector: bool):
    cmd = [sys.executable, "-m", "uvicorn", "mini_app:app",
           "--host", "127.0.0.1", "--port", str(port)]
    if selector:
        cmd += ["--loop", "asyncio:SelectorEventLoop"]
    # Log to a FILE, never a PIPE: under storm load uvicorn emits a log line
    # per request and a filled pipe buffer blocks the event loop itself,
    # producing a fake "dead" server (learned the hard way).
    import tempfile

    log_fh = tempfile.TemporaryFile(mode="w+")
    proc = subprocess.Popen(cmd, cwd=REPRO_DIR, stdout=log_fh,
                            stderr=subprocess.STDOUT, text=True)
    proc._log_fh = log_fh  # keep handle alive for the child's duplicate
    return proc


def _wait_health(port: int, timeout: float = 20.0) -> bool:
    # http.client, not urllib: tests/conftest.py blocks urllib.request.urlopen.
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
            try:
                conn.request("GET", "/health")
                resp = conn.getresponse()
                resp.read()
                if resp.status == 200:
                    return True
            finally:
                conn.close()
        except OSError:
            time.sleep(0.25)
    return False


def _run_storm(port: int, seconds: float) -> str:
    result = subprocess.run(
        [sys.executable, str(REPRO_DIR / "storm.py"), str(port), str(seconds)],
        capture_output=True, text=True, timeout=seconds + 30,
    )
    return result.stdout + result.stderr


@pytest.mark.skipif(os.getenv("MT5_ACCEPT_STORM") != "1",
                    reason="set MT5_ACCEPT_STORM=1 to run the accept storm (slow)")
def test_selector_listener_survives_rst_storm():
    port = _free_port()
    proc = _spawn_uvicorn(port, selector=True)
    try:
        assert _wait_health(port), "mini app did not come up"
        out = _run_storm(port, seconds=15)
        match = re.search(r"rst=(\d+)", out)
        assert match and int(match.group(1)) > 100, out
        # Discriminator is RECOVERY, not latency under flood: a dead listener
        # never answers again, a merely saturated selector answers as soon
        # as the RST clients stop. (During the storm the 3 s probe can time
        # out consecutively without the listener being dead.)
        assert proc.poll() is None, "uvicorn process died"
        assert _wait_health(port, timeout=10), \
            f"listener did not recover after storm:\n{out}"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


@pytest.mark.skipif(os.getenv("MT5_ACCEPT_STORM_SENTINEL") != "1",
                    reason="set MT5_ACCEPT_STORM_SENTINEL=1 to run the Proactor sentinel")
def test_proactor_sentinel_still_dies_without_flag():
    port = _free_port()
    proc = _spawn_uvicorn(port, selector=False)
    try:
        assert _wait_health(port), "mini app did not come up"
        out = _run_storm(port, seconds=30)
        assert "VERDICT: API DEAD" in out, out
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
