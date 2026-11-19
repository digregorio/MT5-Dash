"""Regression: a failed positions read must never be announced as "flat".

Observed in production on 2026-11-18 05:04 (worker.log):

    05:04:29,235 NotificationService MT5 call to _get_positions_task timed out after 3.0s
    05:04:29,445 NotificationService get_positions timed out — treating as invalid snapshot, not flat
    05:04:31,713 NotificationService [Desktop] Notification sent: 📉 Operação encerrada — prejuízo
    05:04:33,014 NotificationService All positions closed: 16 position(s), P/L -25.06 (loss), day 46.67
    05:04:54,042 (snapshot) 16 positions, floating -24.17   <- still open

The alert was built entirely from stale state: the position count (16) and the
floating P/L (-25.06) came from the last *valid* snapshot at 05:03:36, and the
day P/L (46.67 / 11 trades) from the real closure at 02:58. The account reading
of the same cycle reported ``profit = -26.31`` with an empty positions list —
an internally contradictory pair that was accepted as a flat account.

Two independent defects produced that:

1. ``MT5Service._last_positions_snapshot_valid`` was a single boolean shared by
   every caller, so a successful read by one thread (poll, safety, command)
   validated the failed read another thread was holding.
2. An empty ``positions_get()`` was trusted as flat with no cross-check against
   the account reading, which still showed open exposure.

These tests pin both.
"""
from __future__ import annotations

import threading

import pandas as pd
import pytest
from unittest.mock import MagicMock

from services.notification_service import NotificationService
from services.mt5_service import MT5Service


def _service(*, account_profit: float, margin: float, flag_after_read: bool,
             positions=None, journal=None):
    """A NotificationService whose positions read mimics an MT5 timeout."""
    mt5 = MagicMock()
    mt5.connected = True
    mt5.get_account_info.return_value = {
        "profit": account_profit,
        "equity": 76.57,
        "balance": 99.62,
        "free_margin": -26.19,
        "margin_level": 74.3,
        "margin": margin,
    }
    state = {"valid": True}

    def get_positions(force_refresh=False, symbol=None):
        state["valid"] = bool(flag_after_read)
        return pd.DataFrame() if positions is None else positions

    mt5.get_positions.side_effect = get_positions
    type(mt5).last_positions_snapshot_valid = property(lambda self: state["valid"])

    service = NotificationService(mt5_service=mt5, trade_journal=journal)
    service._circuit_breaker = MagicMock()
    service._circuit_breaker.is_available.return_value = True
    for name in ("_check_price_alerts_safe", "_check_profit_cross_zero", "_check_tp_execution",
                 "_run_signal_scan_safe", "_run_indicator_scan_safe", "_check_economic_calendar",
                 "_check_session_transitions", "_check_market_close", "_check_withdrawal_reminder_safe"):
        setattr(service, name, MagicMock())

    alerts = MagicMock()
    alerts.last_position_count = 16
    service._alert_service = alerts
    # Stale state that produced the false alert's numbers.
    service._last_positions_profit = -25.06
    service._cycle_closed_count = 0
    service._cycle_closed_profit = 0.0
    return service, alerts


def test_timed_out_read_is_not_announced_as_flat():
    """The read failed and nothing else validated it: the guard must hold."""
    service, alerts = _service(account_profit=-26.31, margin=102.76, flag_after_read=False)

    service._execute_cycle()

    alerts.check_new_positions.assert_not_called()


def test_empty_snapshot_contradicting_the_account_is_not_flat():
    """The 05:04 case: flag flipped True by a concurrent read, account says open.

    ``positions_get()`` answered with an empty list while ``account_info``
    reported -26.31 floating and 102.76 margin — 16 positions were still open.
    """
    service, alerts = _service(account_profit=-26.31, margin=102.76, flag_after_read=True)

    service._execute_cycle()

    alerts.check_new_positions.assert_not_called()


def test_confirmed_flat_still_announces_all_positions_closed():
    """A genuine flat account (no floating P/L, no margin) must still alert."""
    service, alerts = _service(account_profit=0.0, margin=0.0, flag_after_read=True)

    service._execute_cycle()

    assert alerts.check_new_positions.called
    count = alerts.check_new_positions.call_args.args[0]
    assert count == 0


def test_unknown_account_reading_is_not_a_flat_confirmation():
    """Fail closed: a missing profit reading cannot confirm a flat book."""
    service, alerts = _service(account_profit=None, margin=None, flag_after_read=True)

    service._execute_cycle()

    alerts.check_new_positions.assert_not_called()


def test_failed_read_is_not_persisted_in_the_operational_curve():
    """The phantom frame wrote a 0-position point at 05:04:29,559."""
    service, _ = _service(account_profit=-26.31, margin=102.76, flag_after_read=False)
    storage = MagicMock()
    service._data_storage = storage

    service._save_trade_snapshot_throttled(
        {"profit": -26.31}, pd.DataFrame(), -26.31, snapshot_valid=False)

    storage.save_trade_snapshot.assert_not_called()


def test_phantom_flat_does_not_reach_the_journal():
    """An invalid frame must not finalize every open ticket as closed."""
    journal = MagicMock()
    service, _ = _service(account_profit=-26.31, margin=102.76,
                          flag_after_read=True, journal=journal)

    result = service._update_trade_journal(
        {"profit": -26.31}, pd.DataFrame(), snapshot_valid=False)

    assert result is None
    journal.observe.assert_not_called()


def test_positions_validity_is_per_thread():
    """A successful read on another thread must not validate this thread's read.

    This is the root cause: the shared boolean let the poll thread's good read
    validate the notification thread's timed-out frame.
    """
    service = object.__new__(MT5Service)
    service._positions_valid_tls = threading.local()

    service._mark_positions_snapshot(False)
    assert service.last_positions_snapshot_valid is False

    other = threading.Thread(target=service._mark_positions_snapshot, args=(True,))
    other.start()
    other.join()

    # The other thread's success is invisible here; ours still says invalid.
    assert service.last_positions_snapshot_valid is False

    service._mark_positions_snapshot(True)
    assert service.last_positions_snapshot_valid is True
