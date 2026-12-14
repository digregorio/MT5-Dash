"""Watchdog decision table (T5.1): restart only a listener-less API after
sustained absence, cap restarts per hour, never restart on mere slowness."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

from api_watchdog import decide


def test_healthy_api_needs_no_action():
    assert decide(listener=True, health_ok=True, absent_checks=0, restarts_last_hour=0) == "none"


def test_slow_but_listening_api_is_only_logged():
    # Listener present but /health timing out must NOT restart (that false
    # positive is what produced the bogus "API DEAD" verdict in the incident).
    assert decide(listener=True, health_ok=False, absent_checks=0, restarts_last_hour=0) == "log"


def test_hung_loop_escalates_alert_then_restart():
    # Listener present (kernel completes handshake into backlog) but the
    # event loop is wedged: sustained /health failure escalates.
    assert decide(listener=True, health_ok=False, absent_checks=0, restarts_last_hour=0, health_fail_checks=5) == "log"
    assert decide(listener=True, health_ok=False, absent_checks=0, restarts_last_hour=0, health_fail_checks=6) == "alert"
    assert decide(listener=True, health_ok=False, absent_checks=0, restarts_last_hour=0, health_fail_checks=11) == "alert"
    assert decide(listener=True, health_ok=False, absent_checks=0, restarts_last_hour=0, health_fail_checks=12) == "restart"
    # Restart cap still applies on the hung path.
    assert decide(listener=True, health_ok=False, absent_checks=0, restarts_last_hour=3, health_fail_checks=12) == "alert"


def test_absent_listener_waits_for_sustained_absence():
    assert decide(listener=False, health_ok=False, absent_checks=1, restarts_last_hour=0) == "wait"
    assert decide(listener=False, health_ok=False, absent_checks=2, restarts_last_hour=0) == "wait"


def test_sustained_absence_restarts_below_cap():
    assert decide(listener=False, health_ok=False, absent_checks=3, restarts_last_hour=0) == "restart"
    assert decide(listener=False, health_ok=False, absent_checks=5, restarts_last_hour=2) == "restart"


def test_restart_cap_exhausted_alerts_instead_of_looping():
    assert decide(listener=False, health_ok=False, absent_checks=3, restarts_last_hour=3) == "alert"
    assert decide(listener=False, health_ok=False, absent_checks=9, restarts_last_hour=7) == "alert"
