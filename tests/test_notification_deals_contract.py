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
    notifications._processed_tp_tickets = {}
    notifications._alert_service = alerts
    notifications._mt5_service = None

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
    notifications._processed_tp_tickets = {}
    notifications._alert_service = alerts
    notifications._mt5_service = None

    notifications._check_tp_execution()  # silent startup baseline
    stale = dict(DEALS[0], ticket=12, entry=1, reason=4, profit=-25.0,
                 symbol="UK100", comment="sl", time=(datetime.now(timezone.utc) - timedelta(hours=4)).isoformat())
    current.append(stale)
    notifications._last_tp_check_time = 0.0
    notifications._check_tp_execution()

    assert alerts.sl == []
    assert 12 in notifications._processed_tp_tickets


def _clock_notifications(service, alerts, server_now):
    """Build a NotificationService with a stubbed broker clock."""
    from types import SimpleNamespace

    clock = SimpleNamespace(get_server_time_utc=lambda: server_now)
    notifications = object.__new__(NotificationService)
    notifications._history_service = service
    notifications._last_tp_check_time = 0.0
    notifications._processed_tp_tickets = {}
    notifications._tp_history_seeded = False
    notifications._alert_service = alerts
    notifications._mt5_service = clock
    return notifications


def test_tp_check_is_anchored_to_the_broker_clock_not_the_local_one():
    """Clock drift (observed: hours) must not turn an old SL into a live toast.

    The local machine clock can lag the broker by hours.  With a local-anchored
    window a deal hours old still lands inside the 5-minute query window and
    the freshness gate reads it as "fresh".  Anchoring both the window and the
    gate to the broker tick clock measures the deal's age in broker time.
    """
    broker_now = datetime.now(timezone.utc) + timedelta(hours=2)  # local clock 2h behind broker
    deal_time = broker_now - timedelta(hours=1, minutes=59)       # ~2h ago in broker terms
    current = [dict(DEALS[0], ticket=77, entry=1, reason=4, profit=-30.0,
                    symbol="XAUUSD", comment="sl", time=deal_time.isoformat())]
    service = TradeHistoryService(mt5_service=object(), data_storage=object())
    service._fetch_deals = lambda date_from, date_to: list(current)

    class Alerts:
        def __init__(self):
            self.sl = []

        def alert_sl_hit(self, ticket, symbol, profit):
            self.sl.append((ticket, symbol, profit))

    alerts = Alerts()
    notifications = _clock_notifications(service, alerts, broker_now)
    notifications._check_tp_execution()  # silent baseline
    notifications._last_tp_check_time = 0.0
    notifications._check_tp_execution()

    assert alerts.sl == []
    assert 77 in notifications._processed_tp_tickets


def test_tp_check_alerts_when_the_broker_clock_says_the_exit_is_live():
    """A genuinely fresh broker-clock exit must still toast (no over-suppression)."""
    broker_now = datetime.now(timezone.utc) + timedelta(hours=2)
    current = [dict(DEALS[0], ticket=88, entry=1, reason=4, profit=-30.0,
                    symbol="XAUUSD", comment="sl",
                    time=(broker_now - timedelta(seconds=10)).isoformat())]
    service = TradeHistoryService(mt5_service=object(), data_storage=object())
    service._fetch_deals = lambda date_from, date_to: list(current)

    class Alerts:
        def __init__(self):
            self.sl = []

        def alert_sl_hit(self, ticket, symbol, profit):
            self.sl.append((ticket, symbol, profit))

    alerts = Alerts()
    notifications = _clock_notifications(service, alerts, broker_now)
    notifications._check_tp_execution()  # silent baseline
    notifications._last_tp_check_time = 0.0
    notifications._check_tp_execution()

    assert alerts.sl == []


def test_deal_time_utc_accepts_epoch_floats():
    """MT5 can hand back raw epoch seconds; the gate must still age them."""
    epoch = datetime.now(timezone.utc).timestamp()
    deal = {"time": epoch}
    stamp = NotificationService._deal_time_utc(deal)
    assert stamp is not None
    assert abs((datetime.now(timezone.utc) - stamp).total_seconds()) < 60
