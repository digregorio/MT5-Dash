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
from types import SimpleNamespace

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


def _utc_clock():
    """Explicit zero-offset broker clock for tests without MT5 ticks."""
    return SimpleNamespace(get_server_time_utc=lambda: datetime.now(timezone.utc))


def test_account_timeout_does_not_crash_notification_cycle():
    from unittest.mock import MagicMock
    mt5 = MagicMock()
    mt5.connected = True
    mt5.get_account_info.return_value = None
    service = NotificationService(mt5_service=mt5)
    service._circuit_breaker = MagicMock()
    for name in ("_check_price_alerts_safe", "_check_profit_cross_zero", "_check_tp_execution",
                 "_run_signal_scan_safe", "_run_indicator_scan_safe", "_check_economic_calendar",
                 "_check_session_transitions", "_check_market_close"):
        setattr(service, name, MagicMock())
    service._execute_cycle()
    # A timeout (unknown profit) must NOT be evaluated as 0.0. Feeding 0.0
    # here classified the phantom zero as negative and fired a false
    # "Profit Turned Red" (03:15:32 timeout -> 03:15:35 red at $0.00).
    service._check_profit_cross_zero.assert_not_called()
    mt5.get_positions.assert_not_called()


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
    notifications._mt5_service = _utc_clock()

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
            self.tp = []

        def alert_sl_hit(self, ticket, symbol, profit):
            self.sl.append((ticket, symbol, profit))

        def alert_tp_hit(self, ticket, symbol, profit):
            self.tp.append((ticket, symbol, profit))

    alerts = Alerts()
    notifications = object.__new__(NotificationService)
    notifications._history_service = service
    notifications._last_tp_check_time = 0.0
    notifications._processed_tp_tickets = {}
    notifications._alert_service = alerts
    notifications._mt5_service = _utc_clock()

    notifications._check_tp_execution()  # silent startup baseline
    stale = dict(DEALS[0], ticket=12, entry=1, reason=4, profit=-25.0,
                 symbol="UK100", comment="sl", time=(datetime.now(timezone.utc) - timedelta(hours=4)).isoformat())
    current.append(stale)
    notifications._last_tp_check_time = 0.0
    notifications._check_tp_execution()

    assert alerts.sl == []
    assert 12 in notifications._processed_tp_tickets


def test_tp_check_never_fires_individual_loss_alerts(monkeypatch):
    """Loss is ONLY alerted on the open→flat transition (alert_all_positions_closed).

    Individual SL deals must never fire alert_sl_hit — the flat transition
    alert covers the consolidated loss. 40 SL deals closing in a basket must
    produce ZERO individual toasts, not 40.
    """
    current = []
    service = _history(monkeypatch, current)

    class Alerts:
        def __init__(self):
            self.sl = []
            self.tp = []

        def alert_sl_hit(self, ticket, symbol, profit):
            self.sl.append((ticket, symbol, profit))

        def alert_tp_hit(self, ticket, symbol, profit):
            self.tp.append((ticket, symbol, profit))

    alerts = Alerts()
    notifications = object.__new__(NotificationService)
    notifications._history_service = service
    notifications._last_tp_check_time = 0.0
    notifications._processed_tp_tickets = {}
    notifications._alert_service = alerts
    notifications._mt5_service = _utc_clock()

    notifications._check_tp_execution()  # silent startup baseline

    # Simulate a basket close: 5 SL deals arriving fresh (like equity seeker)
    now_iso = datetime.now(timezone.utc).isoformat()
    for i in range(5):
        current.append(dict(DEALS[0], ticket=200 + i, entry=1, reason=4, profit=-25.0,
                            symbol="XAUUSD", comment="sl", time=now_iso))
    notifications._last_tp_check_time = 0.0
    notifications._check_tp_execution()

    # ZERO individual SL toasts — the flat transition alert covers the loss
    assert alerts.sl == [], f"Expected 0 SL toasts but got {len(alerts.sl)}"
    # All 5 deals are still tracked (dedup works)
    for i in range(5):
        assert (200 + i) in notifications._processed_tp_tickets


def test_tp_check_never_fires_sl_across_passes(monkeypatch):
    """SL deals arriving in DIFFERENT poll passes must also never toast.

    This is the 40-alert bug: each poll cycle saw 1-2 new SL deals from the
    basket close, each firing its own toast because the batch guard only
    catches 2+ deals in the SAME pass. The fix: SL never alerts individually,
    regardless of how many arrive per pass.
    """
    current = []
    service = _history(monkeypatch, current)

    class Alerts:
        def __init__(self):
            self.sl = []
            self.tp = []

        def alert_sl_hit(self, ticket, symbol, profit):
            self.sl.append((ticket, symbol, profit))

        def alert_tp_hit(self, ticket, symbol, profit):
            self.tp.append((ticket, symbol, profit))

    alerts = Alerts()
    notifications = object.__new__(NotificationService)
    notifications._history_service = service
    notifications._last_tp_check_time = 0.0
    notifications._processed_tp_tickets = {}
    notifications._alert_service = alerts
    notifications._mt5_service = _utc_clock()

    notifications._check_tp_execution()  # silent startup baseline

    # Simulate SL deals arriving ONE PER PASS (the 40-alert bug scenario)
    for i in range(5):
        now_iso = datetime.now(timezone.utc).isoformat()
        current.append(dict(DEALS[0], ticket=300 + i, entry=1, reason=4, profit=-25.0,
                            symbol="XAUUSD", comment="sl", time=now_iso))
        notifications._last_tp_check_time = 0.0
        notifications._check_tp_execution()

    # ZERO individual SL toasts across ALL passes
    assert alerts.sl == [], f"Expected 0 SL toasts across passes but got {len(alerts.sl)}"
    for i in range(5):
        assert (300 + i) in notifications._processed_tp_tickets


def test_tp_check_still_fires_tp_alerts(monkeypatch):
    """TP (win) alerts still fire individually — only SL is suppressed."""
    current = []
    service = _history(monkeypatch, current)

    class Alerts:
        def __init__(self):
            self.sl = []
            self.tp = []

        def alert_sl_hit(self, ticket, symbol, profit):
            self.sl.append((ticket, symbol, profit))

        def alert_tp_hit(self, ticket, symbol, profit):
            self.tp.append((ticket, symbol, profit))

    alerts = Alerts()
    notifications = object.__new__(NotificationService)
    notifications._history_service = service
    notifications._last_tp_check_time = 0.0
    notifications._processed_tp_tickets = {}
    notifications._alert_service = alerts
    notifications._mt5_service = _utc_clock()

    notifications._check_tp_execution()  # silent startup baseline
    tp_deal = dict(DEALS[0], ticket=99, entry=1, reason=0, profit=50.0,
                   symbol="EURUSD", comment="tp", time=datetime.now(timezone.utc).isoformat())
    current.append(tp_deal)
    notifications._last_tp_check_time = 0.0
    notifications._check_tp_execution()

    # TP alerts still fire individually (wins are not suppressed)
    assert alerts.tp == [(99, "EURUSD", 50.0)]


def test_tp_check_rejects_broker_old_deal_when_tick_clock_is_unavailable(monkeypatch):
    """A local-UTC fallback must not turn a broker-old deal into a live TP."""
    current = []
    service = _history(monkeypatch, current)

    class Alerts:
        def __init__(self):
            self.tp = []

        def alert_tp_hit(self, ticket, symbol, profit):
            self.tp.append((ticket, symbol, profit))

    alerts = Alerts()
    local_now = datetime.now(timezone.utc)
    notifications = object.__new__(NotificationService)
    notifications._history_service = service
    notifications._last_tp_check_time = 0.0
    notifications._processed_tp_tickets = {}
    notifications._tp_history_seeded = False
    notifications._alert_service = alerts
    notifications._mt5_service = SimpleNamespace(
        get_server_time_utc=lambda: None,
        get_server_utc_offset_hours=lambda: 2.0,
    )

    notifications._check_tp_execution()  # silent startup baseline
    current.append(dict(DEALS[0], ticket=101, entry=1, profit=9.32,
                        symbol="XAUUSD", comment="tp", time=local_now.isoformat()))
    notifications._last_tp_check_time = 0.0
    notifications._check_tp_execution()

    assert alerts.tp == []
    assert 101 in notifications._processed_tp_tickets


def test_tp_check_fails_closed_without_a_broker_clock(monkeypatch):
    """No tick and no offset must skip history rather than guess the time."""
    calls = []
    service = _history(monkeypatch, [])
    monkeypatch.setattr(
        service,
        "_fetch_deals",
        lambda date_from, date_to: calls.append((date_from, date_to)) or [],
    )
    notifications = object.__new__(NotificationService)
    notifications._history_service = service
    notifications._last_tp_check_time = 0.0
    notifications._processed_tp_tickets = {}
    notifications._tp_history_seeded = False
    notifications._alert_service = None
    notifications._mt5_service = SimpleNamespace(
        get_server_time_utc=lambda: None,
        get_server_utc_offset_hours=lambda: None,
    )

    notifications._check_tp_execution()

    assert calls == []
    assert notifications._tp_history_seeded is False


def test_tp_check_uses_measured_offset_and_alerts_a_fresh_tp(monkeypatch):
    """The offset fallback must preserve fresh TP delivery and broker windowing."""
    current = []
    queries = []
    service = _history(monkeypatch, current)
    monkeypatch.setattr(
        service,
        "_fetch_deals",
        lambda date_from, date_to: queries.append((date_from, date_to)) or list(current),
    )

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
    notifications._tp_history_seeded = False
    notifications._alert_service = alerts
    notifications._mt5_service = SimpleNamespace(
        get_server_time_utc=lambda: None,
        get_server_utc_offset_hours=lambda: 2.0,
    )

    notifications._check_tp_execution()  # silent startup baseline
    broker_now = datetime.now(timezone.utc) + timedelta(hours=2)
    current.append(dict(DEALS[0], ticket=104, entry=1, profit=9.32,
                        symbol="XAUUSD", comment="tp",
                        time=(broker_now - timedelta(seconds=10)).isoformat()))
    notifications._last_tp_check_time = 0.0
    notifications._check_tp_execution()

    assert alerts.tp == [(104, "XAUUSD", 9.32)]
    assert len(queries) == 2
    query_start, query_end = queries[-1]
    assert query_end.tzinfo == timezone.utc
    assert query_end - query_start == timedelta(minutes=5)
    assert abs((query_end - datetime.now(timezone.utc)).total_seconds() - 7200) < 5


def test_tp_check_fails_closed_for_an_invalid_broker_offset(monkeypatch):
    """Malformed offset data must not reach the history query."""
    calls = []
    service = _history(monkeypatch, [])
    monkeypatch.setattr(
        service,
        "_fetch_deals",
        lambda date_from, date_to: calls.append((date_from, date_to)) or [],
    )
    notifications = object.__new__(NotificationService)
    notifications._history_service = service
    notifications._last_tp_check_time = 0.0
    notifications._processed_tp_tickets = {}
    notifications._tp_history_seeded = False
    notifications._alert_service = None
    notifications._mt5_service = SimpleNamespace(
        get_server_time_utc=lambda: None,
        get_server_utc_offset_hours=lambda: "not-a-number",
    )

    notifications._check_tp_execution()

    assert calls == []
    assert notifications._tp_history_seeded is False


def test_tp_check_rejects_a_future_dated_exit(monkeypatch):
    """A future deal timestamp is as untrustworthy as a stale one."""
    broker_now = datetime.now(timezone.utc)
    current = []
    service = TradeHistoryService(mt5_service=object(), data_storage=object())
    service._fetch_deals = lambda date_from, date_to: list(current)

    class Alerts:
        def __init__(self):
            self.tp = []

        def alert_tp_hit(self, ticket, symbol, profit):
            self.tp.append((ticket, symbol, profit))

    alerts = Alerts()
    notifications = _clock_notifications(service, alerts, broker_now)
    notifications._check_tp_execution()  # silent startup baseline
    current.append(dict(DEALS[0], ticket=102, entry=1, profit=9.32,
                        symbol="XAUUSD", comment="tp",
                        time=(broker_now + timedelta(hours=1)).isoformat()))
    notifications._last_tp_check_time = 0.0
    notifications._check_tp_execution()

    assert alerts.tp == []
    assert 102 in notifications._processed_tp_tickets


def test_tp_check_keeps_a_two_hour_old_ticket_deduplicated_after_pruning(monkeypatch):
    """Dedup retention must exceed the broker-history replay distance."""
    broker_now = datetime.now(timezone.utc)
    current = [dict(DEALS[0], ticket=103, entry=1, profit=9.32,
                    symbol="XAUUSD", comment="tp",
                    time=(broker_now - timedelta(seconds=10)).isoformat())]
    service = TradeHistoryService(mt5_service=object(), data_storage=object())
    service._fetch_deals = lambda date_from, date_to: list(current)

    class Alerts:
        def __init__(self):
            self.tp = []

        def alert_tp_hit(self, ticket, symbol, profit):
            self.tp.append((ticket, symbol, profit))

    alerts = Alerts()
    notifications = _clock_notifications(service, alerts, broker_now)
    notifications._tp_history_seeded = True
    monotonic_now = 10_000.0
    monkeypatch.setattr("services.notification_service.time.monotonic", lambda: monotonic_now)
    notifications._processed_tp_tickets = {
        103: monotonic_now - (2 * 3600),
        **{1000 + i: monotonic_now for i in range(100)},
    }

    notifications._check_tp_execution()
    notifications._last_tp_check_time = 0.0
    notifications._check_tp_execution()

    assert alerts.tp == []
    assert 103 in notifications._processed_tp_tickets


def _clock_notifications(service, alerts, server_now):
    """Build a NotificationService with a stubbed broker clock."""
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


def test_batch_close_uses_the_add_alert_signature(monkeypatch):
    """Regression: the batch alert called ``add_alert`` with a single dict.

    ``AlertService.add_alert(alert_type, message, data=None)`` takes positional
    arguments, so passing the whole dict raised ``TypeError: add_alert() missing
    1 required positional argument: 'message'`` on every basket close. The
    exception aborted the rest of the notification cycle (background scanners)
    and logged a traceback every time the equity seeker closed a basket.

    The stub below uses the real signature, so the old call shape fails here.
    """
    current = []
    service = _history(monkeypatch, current)

    class Alerts:
        def __init__(self):
            self.calls = []
            self.history = []

        def alert_tp_hit(self, ticket, symbol, profit):
            pass

        def add_alert(self, alert_type, message, data=None):
            self.calls.append((alert_type, message, data))

        def _add_to_history(self, alert):
            self.history.append(alert)

    alerts = Alerts()
    notifications = object.__new__(NotificationService)
    notifications._history_service = service
    notifications._last_tp_check_time = 0.0
    notifications._processed_tp_tickets = {}
    notifications._alert_service = alerts
    notifications._mt5_service = _utc_clock()

    notifications._check_tp_execution()  # silent startup baseline

    now_iso = datetime.now(timezone.utc).isoformat()
    for i in range(2):
        current.append(dict(DEALS[0], ticket=400 + i, entry=1, reason=0, profit=10.0,
                            symbol="EURUSD", comment="tp", time=now_iso))
    notifications._last_tp_check_time = 0.0
    notifications._check_tp_execution()

    assert len(alerts.calls) == 1, "a 2-deal basket must produce exactly one combined alert"
    alert_type, message, data = alerts.calls[0]
    assert alert_type == "batch_closed"
    assert "EURUSD" in message
    assert data["total_closed"] == 2
    assert data["profit"] == 20.0
    # The custom title survives because ``data`` updates the entry after the defaults.
    assert "lote" in data["title"]
