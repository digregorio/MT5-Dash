"""First-asset TP scope: automation touches only the operation's first asset.

Operator decision (2026-11-09): with 2+ assets open, automated TP/SL applies to
the FIRST asset only; later assets are left for manual analysis. Global rules
(equity seeker, stop) keep evaluating on the FULL account. Disarming removes the
installed TP and no cycle may reinstall it until a new arm.
"""
from __future__ import annotations

import logging
import tempfile

logging.disable(logging.CRITICAL)

from services.automation_watch import AutomationWatch
from services.automation_control import AutomationControl
from services.automation_repository import AutomationRepository


class FakeMT5:
    """Records every install/remove call with the tickets it touched."""

    def __init__(self, tickets):
        self._tickets = list(tickets)
        self.installed_scopes = []
        self.removes = 0

    connected = True

    def set_tickets(self, tickets):
        self._tickets = list(tickets)

    def get_automation_sample(self):
        return {"login": 1, "server": "S", "profit": 10.0, "equity": 1010.0, "balance": 1000.0,
                "credit": 0.0, "tickets": list(self._tickets), "positions_count": len(self._tickets),
                "observed_at": __import__("time").time()}

    def install_aggregate_take_profit(self, target, tickets=None):
        self.installed_scopes.append({"target": round(target, 2), "tickets": sorted(tickets or [])})
        return {"success": True, "confirmed": True, "installed": len(tickets or []),
                "changed": [], "missing": []}

    def remove_aggregate_take_profit(self):
        self.removes += 1
        return {"success": True, "removed": 1}

    def execute_automation_close(self, intent):
        return {"success": False, "confirmed": False}


def _control(tmp_path, on_disarm=None):
    repo = AutomationRepository(tmp_path / "automation.json")
    control = AutomationControl(repo, on_disarm=on_disarm)
    control.replace_plan({"enabled": True, "take_profit_enabled": True, "take_profit_value": 50.0})
    return control


def test_scope_frozen_at_first_asset(tmp_path):
    """Later tickets never enter the TP scope (manual analysis stays manual)."""
    control = _control(tmp_path)
    mt5 = FakeMT5([101])                       # GOLD open -> operator arms
    watch = AutomationWatch(mt5, control, interval=999)
    control.arm(True, mt5.get_automation_sample())

    mt5.set_tickets([101, 202])                # second asset appears
    watch.cycle(); watch.cycle()

    assert control.runtime.scope_tickets == (101,)
    for install in mt5.installed_scopes:
        assert install["tickets"] == [101], "the second asset must never receive a TP"


def test_disarmed_never_installs_and_removes_tp(tmp_path):
    """Disarm is sticky: no cycle reinstalls the TP; disarm itself clears it."""
    removed = {"n": 0}

    def on_disarm():
        removed["n"] += 1

    control = _control(tmp_path, on_disarm=on_disarm)
    mt5 = FakeMT5([101])
    watch = AutomationWatch(mt5, control, interval=999)
    control.arm(True, mt5.get_automation_sample())
    watch.cycle()
    assert mt5.installed_scopes, "armed: TP installed"

    control.arm(False)                         # operator disarms
    assert removed["n"] == 1, "disarm must clear the installed TP"
    mt5.installed_scopes.clear()
    for _ in range(3):
        watch.cycle()
    assert mt5.installed_scopes == [], "a disarmed plan must never reinstall the TP"


def test_disarm_cleanup_failure_never_breaks_disarm(tmp_path):
    """A failing TP cleanup must not leave the runtime armed (fail-safe)."""
    control = _control(tmp_path, on_disarm=lambda: (_ for _ in ()).throw(RuntimeError("mt5 gone")))
    mt5 = FakeMT5([101])
    control.arm(True, mt5.get_automation_sample())
    control.arm(False)
    assert control.runtime.armed is False
