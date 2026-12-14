"""Regression: arming automation (incl. defining a TP) must never be blocked
by the number of open positions or by drawdown.

Incident: with 54 positions open, saving/arm a plan with a take-profit was
refused with ``PRE_TRADE_RISK: exposure 54 positions > limit 50`` — the old
pre-trade gate also refused on drawdown > 50%. The gate module stays for
reversibility, but both limits default to 0 (off): protections arm
regardless of account exposure unless the operator opts in via env.
"""
from types import SimpleNamespace


def _runtime(sample):
    from services.operational_runtime import OperationalRuntime

    installed = []
    armed = []

    def install_tp(target):
        installed.append(target)
        return {"success": True, "confirmed": True, "installed": 1}

    automation = SimpleNamespace(
        plan=SimpleNamespace(
            enabled=True,
            take_profit_enabled=True,
            take_profit_value=250.0,
            equity_seeker_enabled=False,
            equity_seeker_target=None,
            rules=lambda: ["take_profit"],
        ),
        revision="rev-1",
        replace_plan=lambda payload: {"saved": True},
        arm=lambda value, sample_arg, revision=None: armed.append((value, revision)) or {"armed": True},
        revert_to_disabled=lambda: None,
        _installed=installed,
        _armed=armed,
    )
    runtime = object.__new__(OperationalRuntime)
    runtime.running = True
    runtime.automation = automation
    runtime.automation_watch = SimpleNamespace(is_running=True)
    runtime.mt5 = SimpleNamespace(
        connected=True,
        get_automation_sample=lambda: dict(sample),
        install_aggregate_take_profit=install_tp,
    )
    return runtime, automation


# 54 open positions and 60% drawdown: both used to trip PRE_TRADE_RISK.
_SAMPLE = {
    "balance": 1000.0,
    "equity": 400.0,
    "profit": -600.0,
    "positions_count": 54,
    "tickets": list(range(1, 55)),
}


def test_pretrade_limits_default_off_in_config():
    """Review fix: the pre-trade gate module stays (reversible by env) but
    both limits default to 0 = desligado, so arming is never blocked by
    position count or drawdown unless the operator opts in."""
    import config

    assert config.PRE_TRADE_MAX_POSITIONS == 0
    assert config.PRE_TRADE_MAX_DD_PCT == 0.0


def test_plan_replace_with_tp_arms_despite_exposure_and_drawdown():
    runtime, automation = _runtime(_SAMPLE)

    result = runtime.execute_command("AUTOMATION_PLAN_REPLACE", {"take_profit_value": 250.0})

    assert result == {"armed": True}
    assert automation._installed == [250.0]
    assert automation._armed == [(True, "rev-1")]


def test_automation_arm_arms_despite_exposure_and_drawdown():
    runtime, automation = _runtime(_SAMPLE)

    result = runtime.execute_command("AUTOMATION_ARM", {"armed": True, "revision": "rev-1"})

    assert result == {"armed": True}
    assert automation._installed == [250.0]
    assert automation._armed == [(True, "rev-1")]
