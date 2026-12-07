"""Independent notification checks survive bad account data and stage errors."""
import logging
from unittest.mock import MagicMock

import pandas as pd
import pytest

from services.notification_service import NotificationService


INDEPENDENT_STEPS = (
    "_check_price_alerts_safe",
    "_check_tp_execution",
    "_run_signal_scan_safe",
    "_run_indicator_scan_safe",
    "_check_economic_calendar",
    "_check_session_transitions",
    "_check_market_close",
)


def _service(account_info):
    mt5 = MagicMock()
    mt5.connected = True
    mt5.get_account_info.return_value = account_info
    mt5.get_positions.return_value = pd.DataFrame()
    mt5.last_positions_snapshot_valid = True

    alerts = MagicMock()
    alerts.last_position_count = None
    alerts.check_margin_warning.return_value = False
    service = NotificationService(
        mt5_service=mt5,
        alert_service=alerts,
        state_store=MagicMock(),
    )
    service._circuit_breaker = MagicMock()
    service._circuit_breaker.is_available.return_value = True
    service._announce_session_extremes = MagicMock()
    service._update_trade_journal = MagicMock(return_value=None)
    service._save_trade_snapshot_throttled = MagicMock()
    service._check_withdrawal_reminder_safe = MagicMock()
    service._check_profit_cross_zero = MagicMock()
    return service, alerts


def _record_independent_steps(service, calls, fail=None):
    for name in INDEPENDENT_STEPS:
        def record(*args, _name=name, **kwargs):
            calls.append(_name)
            if _name == fail:
                raise RuntimeError(f"injected {_name}")

        setattr(service, name, MagicMock(side_effect=record))


def test_partial_account_keeps_equity_unknown():
    service, alerts = _service({"profit": None, "equity": None})
    calls = []
    _record_independent_steps(service, calls)

    service._execute_cycle()

    alerts.check_financial_alerts.assert_called_once_with(None, None)
    assert calls == list(INDEPENDENT_STEPS)


def test_financial_failure_does_not_skip_price_deals_or_calendar(caplog):
    service, alerts = _service({"profit": 1.0, "equity": 100.0})
    alerts.check_financial_alerts.side_effect = TypeError("injected financial")
    calls = []
    _record_independent_steps(service, calls)

    with caplog.at_level(logging.ERROR, logger="services.notification_service"):
        service._execute_cycle()

    assert calls == list(INDEPENDENT_STEPS)
    error = next(record for record in caplog.records if "financial" in record.getMessage())
    assert error.exc_info is not None
    assert error.exc_info[0] is TypeError


@pytest.mark.parametrize("failed_step", INDEPENDENT_STEPS)
def test_one_independent_failure_does_not_skip_following_steps(failed_step, caplog):
    service, _ = _service(None)
    calls = []
    _record_independent_steps(service, calls, fail=failed_step)

    with caplog.at_level(logging.ERROR, logger="services.notification_service"):
        service._execute_cycle()

    assert calls == list(INDEPENDENT_STEPS)
    error = next(record for record in caplog.records if failed_step in record.getMessage())
    assert error.exc_info is not None
    assert error.exc_info[0] is RuntimeError


def test_account_timeout_keeps_silent_baseline():
    service, alerts = _service(None)
    calls = []
    _record_independent_steps(service, calls)

    service._execute_cycle()

    service._check_profit_cross_zero.assert_not_called()
    alerts.check_new_positions.assert_not_called()
    alerts.check_financial_alerts.assert_not_called()
    assert calls == list(INDEPENDENT_STEPS)
