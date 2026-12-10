"""Regression: open->flat alerts must report the complete realized day P/L."""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pandas as pd
import pytest

from services.notification_service import NotificationService


def _closed_trade(position_id: int, profit: float, account: dict, exit_time: str) -> dict:
    return {
        "trade_id": f"{account['account_key']}:position:{position_id}",
        "position_id": position_id,
        "account": account,
        "status": "closed",
        "outcome": "WIN" if profit > 0 else "LOSS",
        "net_profit": profit,
        "exit_time": exit_time,
        "canonical_symbol": "XAUUSD",
    }


def _freeze_now(monkeypatch, now: datetime) -> None:
    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now if tz is None else now.replace(tzinfo=tz)

    monkeypatch.setattr("services.notification_service.datetime", FrozenDateTime)


def test_flat_notification_uses_full_persisted_day_instead_of_post_boot_total(monkeypatch):
    """Trades closed before a worker restart belong in the same daily total.

    The journal also contains an older copy of the historical trade. As in the
    Analysis page, the historical record wins deduplication: +100 - 30 = +70.
    """
    now = datetime(2026, 12, 5, 15, 0, 0)
    _freeze_now(monkeypatch, now)
    exit_time = now.isoformat(timespec="seconds")
    account_info = {
        "login": 123,
        "server": "Broker-Server",
        "currency": "USD",
        "profit": 0.0,
        "margin": 0.0,
        "equity": 1070.0,
        "balance": 1070.0,
    }
    account = {
        "account_key": "BROKER:123:Broker-Server",
        "login": 123,
        "broker": "BROKER",
        "server": "Broker-Server",
        "currency": "USD",
    }
    historical = [_closed_trade(1, 100.0, account, exit_time)]
    journal = [
        {**_closed_trade(1, 98.0, account, exit_time), "account_identity": account},
        {**_closed_trade(2, -30.0, account, exit_time), "account_identity": account},
    ]
    storage = SimpleNamespace(
        load_historical_trades=lambda: list(historical),
        load_trade_journal=lambda: {"trades": list(journal)},
    )

    class Alerts:
        def __init__(self):
            self.last_position_count = 1
            self.flat_calls = []

        def check_negative_margin(self, _value):
            return None

        def check_margin_warning(self, _value, **_kwargs):
            return False

        def check_financial_alerts(self, *_args):
            return None

        def check_new_positions(self, count, _positions, **kwargs):
            self.last_position_count = count
            self.flat_calls.append(kwargs)

    alerts = Alerts()
    mt5 = SimpleNamespace(
        connected=True,
        last_positions_snapshot_valid=True,
        get_account_info=lambda: dict(account_info),
        get_positions=lambda force_refresh: pd.DataFrame(),
    )
    service = NotificationService(
        mt5_service=mt5,
        alert_service=alerts,
        data_storage=storage,
        state_store=MagicMock(),
        event_manager=MagicMock(),
    )
    service._circuit_breaker = SimpleNamespace(is_available=lambda: True)
    for name in (
        "_announce_session_extremes", "_save_trade_snapshot_throttled",
        "_check_withdrawal_reminder_safe", "_check_price_alerts_safe",
        "_check_profit_cross_zero", "_check_tp_execution", "_run_signal_scan_safe",
        "_run_indicator_scan_safe", "_check_economic_calendar",
        "_check_session_transitions", "_check_market_close",
    ):
        monkeypatch.setattr(service, name, lambda *args, **kwargs: None)

    # This is the partial total accumulated since the simulated worker boot.
    service._day_realized_date = now.strftime("%Y-%m-%d")
    service._day_realized_profit = -30.0
    service._day_realized_trades = 1

    service._execute_cycle()

    assert len(alerts.flat_calls) == 1
    assert alerts.flat_calls[0]["day_profit"] == pytest.approx(70.0)
    assert alerts.flat_calls[0]["day_trades"] == 2


def test_day_refresh_filters_by_date_before_deduplicating_reconciled_trades(monkeypatch):
    """Match Trade Analytics when reconciliation moves an exit across midnight."""
    account = {
        "account_key": "BROKER:123:Broker-Server",
        "login": 123,
        "broker": "BROKER",
        "server": "Broker-Server",
        "currency": "USD",
    }
    historical = [_closed_trade(1, 100.0, account, "2026-12-04T23:59:59")]
    journal = [{
        **_closed_trade(1, 98.0, account, "2026-12-05T00:00:01"),
        "account_identity": account,
    }]
    service = object.__new__(NotificationService)
    service._data_storage = SimpleNamespace(
        load_historical_trades=lambda: list(historical),
        load_trade_journal=lambda: {"trades": list(journal)},
    )
    service._day_realized_date = "2026-12-05"
    service._day_realized_profit = 0.0
    service._day_realized_trades = 0
    _freeze_now(monkeypatch, datetime(2026, 12, 5, 0, 30, 0))

    refreshed = service._refresh_day_realized_from_history({
        "login": 123, "server": "Broker-Server", "currency": "USD",
    })

    assert refreshed is True
    assert service._day_realized_profit == pytest.approx(98.0)
    assert service._day_realized_trades == 1


def test_day_refresh_keeps_live_total_when_journal_read_fails(tmp_path, monkeypatch):
    """DataStorage's empty default on corruption must not erase newer live P/L."""
    from services.data_storage import DataStorage

    account = {
        "account_key": "BROKER:123:Broker-Server",
        "login": 123,
        "broker": "BROKER",
        "server": "Broker-Server",
        "currency": "USD",
    }
    storage = DataStorage()
    monkeypatch.setattr(
        storage,
        "load_historical_trades",
        lambda: [_closed_trade(1, 5.0, account, "2026-12-05T10:00:00")],
    )
    journal_file = tmp_path / "corrupt-trade-journal.json"
    journal_file.write_text("{not valid json", encoding="utf-8")
    monkeypatch.setattr("services.data_storage.TRADE_JOURNAL_FILE", journal_file)

    service = object.__new__(NotificationService)
    service._data_storage = storage
    service._day_realized_date = "2026-12-05"
    service._day_realized_profit = -30.0
    service._day_realized_trades = 1
    _freeze_now(monkeypatch, datetime(2026, 12, 5, 15, 0, 0))

    refreshed = service._refresh_day_realized_from_history({
        "login": 123, "server": "Broker-Server", "currency": "USD",
    })

    assert refreshed is False
    assert service._day_realized_profit == pytest.approx(-30.0)
    assert service._day_realized_trades == 1
