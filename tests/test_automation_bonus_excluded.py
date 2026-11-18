"""Bonus (MT5 ``credit``) must never enter the SL/TP automation bases.

Gross MT5 equity is ``balance + profit + credit``. The credit is a
non-withdrawable bonus, so percentage SL/TP and the Equity Seeker use the
withdrawable equity ``equity - credit`` (== ``balance + profit``). Direct
profit rules (value SL/TP, Seek Zero) are unaffected.
"""
import time

import pytest

from services.automation_control import AutomationControl
from services.automation_domain import (
    AutomationPlan,
    decide,
    equity_seeker_profit_target,
    thresholds_for_account,
    validate_sample,
    withdrawable_equity,
)
from services.automation_repository import AutomationRepository
from services.automation_watch import AutomationWatch


def sample(profit=0.0, equity=1200.0, credit=200.0, balance=1000.0, tickets=(10, 11), **extra):
    tickets = list(tickets)
    return {
        "profit": profit,
        "equity": equity,
        "credit": credit,
        "balance": balance,
        "tickets": tickets,
        "positions": [{"ticket": t, "symbol": "XAUUSD"} for t in tickets],
        "positions_count": len(tickets),
        "login": 123,
        "server": "test-demo",
        "observed_at": time.time(),
        **extra,
    }


def control(tmp_path, plan):
    result = AutomationControl(AutomationRepository(tmp_path / "automation.json"))
    result.replace_plan(plan)
    return result


def confirmed(intent):
    return {"success": True, "confirmed": True, "remaining_tickets": []}


# ---------------------------------------------------------------- helpers

def test_withdrawable_equity_subtracts_the_bonus():
    assert withdrawable_equity(sample(equity=1200.0, credit=200.0)) == 1000.0


def test_withdrawable_equity_defaults_to_equity_without_credit_info():
    plain = sample(equity=1000.0)
    del plain["credit"]
    assert withdrawable_equity(plain) == 1000.0
    # An explicit None (MT5 read gap) is also a bonus-free sample.
    assert withdrawable_equity(sample(equity=1000.0, credit=None)) == 1000.0


def test_negative_bonus_is_rejected():
    with pytest.raises(ValueError, match="credit_must_not_be_negative"):
        withdrawable_equity(sample(credit=-10.0))
    with pytest.raises(ValueError, match="credit_must_not_be_negative"):
        validate_sample(sample(credit=-10.0))


def test_equity_seeker_profit_target_excludes_the_bonus():
    # Withdrawable target 1100 over balance 1000 needs 100 of profit.
    # The old gross formula (1100 - 1000 - 200) would install at -100.
    assert equity_seeker_profit_target(1100.0, 1000.0) == 100.0


def test_percentage_thresholds_use_withdrawable_equity(tmp_path):
    plan = AutomationPlan.parse(
        {"enabled": True, "stop_loss_enabled": True, "stop_loss_percentage": 5,
         "take_profit_enabled": True, "take_profit_percentage": 10}
    )
    limits = thresholds_for_account(plan, sample(equity=1200.0, credit=200.0))
    # 5% / 10% over the withdrawable 1000 — not over the gross 1200.
    assert limits["stop_loss"] == -50.0
    assert limits["take_profit"] == 100.0

    ctl = control(tmp_path, {"enabled": True, "stop_loss_enabled": True,
                             "stop_loss_percentage": 5})
    snap = ctl.snapshot(sample(equity=1200.0, credit=200.0))
    assert snap["protections"]["stop_loss"]["threshold"] == -50.0
    assert snap["withdrawable_equity"] == 1000.0
    assert snap["credit"] == 200.0


def test_percentage_stop_loss_triggers_on_withdrawable_base(tmp_path):
    ctl = control(tmp_path, {"enabled": True, "stop_loss_enabled": True,
                             "stop_loss_percentage": 5})
    ctl.arm(True, sample(profit=0.0))
    # -50 is the 5% limit over withdrawable 1000. Gross 1200 would be -60.
    assert ctl.evaluate(sample(profit=-49.0), confirmed) == {"triggered": False}
    assert ctl.evaluate(sample(profit=-50.0), confirmed)["rule"] == "stop_loss"


def test_percentage_take_profit_triggers_on_withdrawable_base(tmp_path):
    ctl = control(tmp_path, {"enabled": True, "take_profit_enabled": True,
                             "take_profit_percentage": 10})
    ctl.arm(True, sample(profit=0.0))
    # 100 is the 10% limit over withdrawable 1000. Gross 1200 would be 120.
    assert ctl.evaluate(sample(profit=99.0), confirmed) == {"triggered": False}
    assert ctl.evaluate(sample(profit=100.0), confirmed)["rule"] == "take_profit"


def test_value_stop_loss_is_unaffected_by_the_bonus(tmp_path):
    ctl = control(tmp_path, {"enabled": True, "stop_loss": -50})
    ctl.arm(True, sample(profit=0.0))
    assert ctl.evaluate(sample(profit=-50.0), confirmed)["rule"] == "stop_loss"


# ------------------------------------------------------------- equity seeker

def test_equity_seeker_uses_withdrawable_equity_up(tmp_path):
    ctl = control(tmp_path, {"enabled": True, "equity_target": 1100})
    # Gross equity 1250 is above the target, but the withdrawable 1050 is
    # below it: the direction must be UP (bonus must not fake the side).
    ctl.arm(True, sample(profit=50.0, equity=1250.0, credit=200.0, balance=1000.0))
    assert ctl.runtime.equity_side == "up"
    assert ctl.runtime.initial_equity == 1050.0
    # Gross equity still rising but withdrawable not there yet: no trigger.
    assert not ctl.evaluate(
        sample(profit=99.0, equity=1299.0, credit=200.0, balance=1000.0),
        confirmed,
    )["triggered"]
    # Withdrawable crosses 1100 (gross 1300) — even though profit alone
    # (100) is below the gross-equity framing, the rule must fire.
    result = ctl.evaluate(
        sample(profit=100.0, equity=1300.0, credit=200.0, balance=1000.0),
        confirmed,
    )
    assert result["rule"] == "equity_seeker"


def test_equity_seeker_uses_withdrawable_equity_down(tmp_path):
    ctl = control(tmp_path, {"enabled": True, "equity_target": 900})
    # Withdrawable 1000 above the target: direction must be DOWN.
    ctl.arm(True, sample(profit=0.0, equity=1200.0, credit=200.0, balance=1000.0))
    assert ctl.runtime.equity_side == "down"
    # Gross equity 1150 still above target, withdrawable 950 — no trigger.
    assert not ctl.evaluate(
        sample(profit=-50.0, equity=1150.0, credit=200.0, balance=1000.0),
        confirmed,
    )["triggered"]
    # Withdrawable 900 (gross 1100) crosses the target downward.
    result = ctl.evaluate(
        sample(profit=-100.0, equity=1100.0, credit=200.0, balance=1000.0),
        confirmed,
    )
    assert result["rule"] == "equity_seeker"


def test_decide_snapshot_current_is_withdrawable(tmp_path):
    ctl = control(tmp_path, {"enabled": True, "equity_target": 1100})
    snap = ctl.snapshot(sample(profit=50.0, equity=1250.0, credit=200.0))
    assert snap["protections"]["equity_seeker"]["current"] == 1050.0
    plan = AutomationPlan.parse({"enabled": True, "equity_target": 1100})
    rule, _, _ = decide(plan, sample(equity=1300.0, credit=200.0), "up", None)
    assert rule == "equity_seeker"
    rule, _, _ = decide(plan, sample(equity=1299.0, credit=200.0), "up", None)
    assert rule is None


def test_arm_refuses_bonus_only_account(tmp_path):
    ctl = control(tmp_path, {"enabled": True, "stop_loss_enabled": True,
                             "stop_loss_percentage": 5})
    with pytest.raises(ValueError, match="sem bônus.*positivo"):
        ctl.arm(True, sample(equity=150.0, credit=200.0, balance=0.0, profit=-50.0))
    assert not ctl.runtime.armed


def test_negative_bonus_sample_never_triggers(tmp_path):
    ctl = control(tmp_path, {"enabled": True, "stop_loss_enabled": True,
                             "stop_loss_percentage": 5})
    ctl.arm(True, sample(profit=0.0))
    result = ctl.evaluate(sample(profit=-100.0, credit=-1.0), confirmed)
    assert not result["triggered"]
    assert "credit_must_not_be_negative" in result["reason"]


# --------------------------------------------------------- server-side TP

class BonusMT5:
    connected = True

    def __init__(self):
        self.current = sample(profit=0.0, equity=1200.0, credit=200.0, balance=1000.0)
        self.installed_targets = []
        self.closed = []

    def get_automation_sample(self):
        return self.current

    def install_aggregate_take_profit(self, target, tickets=None):
        self.installed_targets.append(round(target, 2))
        return {"success": True, "confirmed": True, "installed": 1, "changed": [], "missing": []}

    def remove_aggregate_take_profit(self):
        return {"success": True, "removed": 0}

    def execute_automation_close(self, intent):
        self.closed.append(intent)
        return {"success": True, "confirmed": True, "remaining_tickets": []}


def test_server_tp_for_equity_seeker_excludes_the_bonus(tmp_path):
    mt5 = BonusMT5()
    ctl = control(tmp_path, {"enabled": True, "equity_target": 1100})
    ctl.arm(True, mt5.get_automation_sample())
    watch = AutomationWatch(mt5, ctl, interval=999)
    watch.cycle()
    # profit needed = withdrawable target (1100) - balance (1000) = 100,
    # never 1100 - 1000 - 200 = -100.
    assert mt5.installed_targets and mt5.installed_targets[-1] == 100.0
