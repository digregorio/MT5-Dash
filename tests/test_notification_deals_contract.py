"""Regression: the deal feed the alerts read must exist on the service they get.

`NotificationService` is injected a `TradeHistoryService` (the worker is the
sole MT5 owner, so it cannot use `services.history_service` — that module
imports MT5 at import time and would break the bridge-only API boundary).

But `NotificationService` called `get_deals()` and expected the
`HistoryService` DataFrame API. `TradeHistoryService` only had a private
`_fetch_deals()` returning a list of dicts, so every TP/SL check raised
`AttributeError: 'TradeHistoryService' object has no attribute 'get_deals'`
and the worker logged the traceback every ~5 seconds, forever.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd

from services.notification_service import NotificationService
from services.trade_history_service import TradeHistoryService


DEALS = [
    {
        "ticket": 11, "order": 7, "position_id": 42, "time": "2026-10-21T10:00:00",
        "type": 0, "entry": 1, "reason": 0, "volume": 1.0, "price": 100.0,
        "profit": 12.5, "commission": 0.0, "swap": 0.0, "fee": 0.0,
        "symbol": "EURUSD", "comment": "tp", "magic": 0,
    },
]


def _history(monkeypatch, deals):
    """A TradeHistoryService with the MT5 read stubbed at the fetch boundary."""
    service = TradeHistoryService(mt5_service=object(), data_storage=object())
    monkeypatch.setattr(service, "_fetch_deals", lambda date_from, date_to: list(deals))
    return service


def _window():
    end = datetime(2026, 10, 21, 10, 5)
    return end - timedelta(minutes=5), end


def test_get_deals_returns_the_dataframe_the_alerts_expect(monkeypatch):
    service = _history(monkeypatch, DEALS)
    date_from, date_to = _window()

    frame = service.get_deals(date_from=date_from, date_to=date_to)

    assert isinstance(frame, pd.DataFrame)
    for column in ("ticket", "position_id", "comment", "reason", "symbol", "profit"):
        assert column in frame.columns, column
    assert len(frame) == 1
    assert frame.iloc[0]["ticket"] == 11


def test_get_deals_keeps_the_schema_on_an_empty_window(monkeypatch):
    service = _history(monkeypatch, [])
    date_from, date_to = _window()

    frame = service.get_deals(date_from=date_from, date_to=date_to)

    assert frame.empty
    # The enrichment path checks for the column before indexing it.
    assert "position_id" in frame.columns


def test_get_deals_filters_by_symbol_and_ticket(monkeypatch):
    other = dict(DEALS[0], ticket=12, symbol="GBPUSD")
    service = _history(monkeypatch, DEALS + [other])
    date_from, date_to = _window()

    assert len(service.get_deals(date_from=date_from, date_to=date_to, symbol="EURUSD")) == 1
    assert len(service.get_deals(date_from=date_from, date_to=date_to, ticket=12)) == 1


def test_tp_check_seeds_history_then_alerts_only_a_new_live_exit(monkeypatch):
    """Restart baselines are silent; an exit arriving after them still alerts."""
    current = []
    service = _history(monkeypatch, current)

    class Alerts:
        def __init__(self):
            self.tp = []

        def alert_tp_hit(self, ticket, symbol, profit):
            self.tp.append((ticket, symbol, profit))

    alerts = Alerts()
    notifications = object.__new__(NotificationService)
    notifications._history_service = service
    notifications._last_tp_check_time = 0.0
    notifications._processed_tp_tickets = set()
    notifications._alert_service = alerts

    # No historical deals at boot: this successful read establishes the silent
    # baseline.  A new deal must then be picked up on a later poll.
    notifications._check_tp_execution()
    assert alerts.tp == []

    live = dict(DEALS[0], entry=1, time=datetime.now(timezone.utc).isoformat())
    current.append(live)
    notifications._last_tp_check_time = 0.0
    notifications._check_tp_execution()

    assert alerts.tp == [(11, "EURUSD", 12.5)]
    # The ticket is remembered so the same deal is not alerted twice.
    assert 11 in notifications._processed_tp_tickets


def test_tp_check_rejects_a_stale_stop_even_after_the_baseline(monkeypatch):
    """A delayed history response must never turn an old SL into a live toast."""
    current = []
    service = _history(monkeypatch, current)

    class Alerts:
        def __init__(self):
            self.sl = []

        def alert_sl_hit(self, ticket, symbol, profit):
            self.sl.append((ticket, symbol, profit))

    alerts = Alerts()
    notifications = object.__new__(NotificationService)
    notifications._history_service = service
    notifications._last_tp_check_time = 0.0
    notifications._processed_tp_tickets = set()
    notifications._alert_service = alerts

    notifications._check_tp_execution()  # silent startup baseline
    stale = dict(DEALS[0], ticket=12, entry=1, reason=4, profit=-25.0,
                 symbol="UK100", comment="sl", time=(datetime.now(timezone.utc) - timedelta(hours=4)).isoformat())
    current.append(stale)
    notifications._last_tp_check_time = 0.0
    notifications._check_tp_execution()

    assert alerts.sl == []
    assert 12 in notifications._processed_tp_tickets
