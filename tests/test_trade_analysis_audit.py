"""Regression tests for the Trade Analysis audit.

These tests cover the identity used across historical trades and the journal,
date/direction normalization, multi-account/multi-currency safety, and failed
history ingestion.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

import api.main as main
from services.data_storage import DataStorage
import services.data_storage as data_storage_module
from services.storage.sqlite_store import SQLiteStore
from services.trade_analytics_service import TradeAnalyticsService
from services.trade_history_service import TradeHistoryService
from tests.test_trade_history_analytics import _FakeMT5, _FakeStorage, _deal


ACCOUNT_A = {"account_key": "A:1:ServerA", "broker": "BrokerA", "login": 1, "currency": "USD"}
ACCOUNT_B = {"account_key": "B:2:ServerB", "broker": "BrokerB", "login": 2, "currency": "EUR"}


def _trade(
    account=ACCOUNT_A,
    *,
    position_id=100,
    trade_id=None,
    exit_time="2026-01-05T10:00:00",
    net_profit=100.0,
    direction="Buy",
    outcome="WIN",
    source="history",
):
    return {
        "trade_id": trade_id or f"{account['account_key']}:position:{position_id}",
        "position_id": position_id,
        "account": account,
        "canonical_symbol": "XAUUSD",
        "broker_symbol": "GOLD",
        "direction": direction,
        "entry_time": "2026-01-05T09:00:00",
        "entry_session": "london",
        "exit_time": exit_time,
        "status": "closed",
        "net_profit": net_profit,
        "outcome": outcome,
        "source": source,
    }


def test_deduplicate_uses_account_position_not_exit_time():
    history = _trade(exit_time="2026-01-05T10:00:00", net_profit=100.0, source="history")
    journal_after_reconciliation = _trade(
        exit_time="2026-01-05T11:00:00",
        net_profit=999.0,
        source="journal",
    )
    other_account_same_position = _trade(
        ACCOUNT_B,
        exit_time="2026-01-05T12:00:00",
        net_profit=-10.0,
        outcome="LOSS",
    )

    result = TradeAnalyticsService.deduplicate_trades(
        [history, journal_after_reconciliation, other_account_same_position]
    )

    assert len(result) == 2
    assert result[0] is history
    assert result[0]["net_profit"] == 100.0
    assert result[1]["account"] is ACCOUNT_B


def test_direction_and_date_filters_are_normalized_and_strict():
    trades = [
        _trade(direction=0, exit_time="2026-01-05T10:00:00"),
        _trade(position_id=101, direction="Sell", exit_time=None),
        _trade(position_id=102, direction="Sell", exit_time="corrupt"),
    ]

    assert len(TradeAnalyticsService.filter_trades(trades, direction="buy")) == 1
    assert TradeAnalyticsService.filter_trades(
        trades, date_from="2026-01-01", date_to="2026-01-31"
    )[0]["position_id"] == 100
    assert len(
        TradeAnalyticsService.filter_trades(
            trades, date_from="05/01/2026", date_to="05/01/2026"
        )
    ) == 1


def test_analytics_never_sums_different_currencies():
    trades = [
        _trade(ACCOUNT_A, position_id=100, net_profit=100.0),
        _trade(ACCOUNT_A, position_id=100, net_profit=999.0, exit_time="2026-01-05T11:00:00"),
        _trade(ACCOUNT_B, position_id=100, net_profit=-25.0, outcome="LOSS"),
    ]

    report = TradeAnalyticsService.analyze(trades)

    assert report["status"] == "mixed_currency"
    assert "net_profit" not in report["summary"]
    assert report["coverage"]["duplicates_removed"] == 1
    by_currency = {row["currency"]: row for row in report["by_currency"]}
    assert by_currency["USD"]["net_profit"] == 100.0
    assert by_currency["EUR"]["net_profit"] == -25.0


def test_build_trades_deduplicates_replayed_deal_tickets():
    base = datetime(2026, 1, 5, 10, 15)
    deals = [
        _deal(1, 100, 0, 0, "GOLD", base, 2000.0),
        _deal(2, 100, 1, 1, "GOLD", base + timedelta(minutes=30), 2010.0, profit=100.0),
        _deal(2, 100, 1, 1, "GOLD", base + timedelta(minutes=30), 2010.0, profit=100.0),
    ]
    account = {"login": 1, "server": "BrokerA-Live", "currency": "USD"}
    service = TradeHistoryService(_FakeMT5(deals, account), _FakeStorage(), server_offset_hours=3.0)

    trades = service._build_trades([service._deal_dict(d) for d in deals], account)

    assert len(trades) == 1
    assert trades[0]["net_profit"] == 99.0  # 100 profit - 1 commission, no replayed exit
    assert trades[0]["deal_count"] == 2


def test_failed_history_fetch_is_recorded_as_error_not_empty_success(monkeypatch):
    storage = _FakeStorage()
    account = {"login": 1, "server": "BrokerA-Live", "currency": "USD"}
    service = TradeHistoryService(_FakeMT5([], account), storage)

    def unavailable(*_args):
        raise RuntimeError("history_deals_get unavailable")

    monkeypatch.setattr(service, "_fetch_deals", unavailable)
    result = service.sync(days=30)

    assert result["status"] == "error"
    assert result["error"] == "history_deals_get unavailable"
    assert storage.trades == []
    assert storage.metadata["status"] == "error"


def test_sync_metadata_retains_one_entry_per_account(monkeypatch, tmp_path):
    path = tmp_path / "trade_history_sync.json"
    monkeypatch.setattr(data_storage_module, "TRADE_HISTORY_SYNC_FILE", path)
    storage = DataStorage()

    storage.save_history_sync_metadata(
        {"status": "ok", "account": {"account_key": ACCOUNT_A["account_key"]}, "trades_imported": 1}
    )
    storage.save_history_sync_metadata(
        {"status": "error", "account": {"account_key": ACCOUNT_B["account_key"]}}
    )

    metadata = storage.load_history_sync_metadata()
    assert set(metadata["accounts"]) == {ACCOUNT_A["account_key"], ACCOUNT_B["account_key"]}
    assert metadata["accounts"][ACCOUNT_A["account_key"]]["status"] == "ok"
    assert metadata["accounts"][ACCOUNT_B["account_key"]]["status"] == "error"


def _client(tmp_path, monkeypatch, historical, journal):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    fake_storage = SimpleNamespace(
        sql=store,
        load_historical_trades=lambda: historical,
        load_trade_journal=lambda: journal,
        load_history_sync_metadata=lambda: {"status": "ok"},
        get_value=lambda key, default=None: default,
        set_value=lambda key, value: None,
    )
    monkeypatch.setattr(main, "storage", fake_storage)
    return TestClient(main.app)


def test_analytics_and_periods_deduplicate_reconciled_journal_record(tmp_path, monkeypatch):
    today = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)
    history = _trade(
        ACCOUNT_A,
        position_id=100,
        exit_time=(today - timedelta(hours=1)).isoformat(timespec="seconds"),
        net_profit=100.0,
        source="history",
    )
    journal_after_reconciliation = {
        **history,
        "exit_time": (today - timedelta(minutes=30)).isoformat(timespec="seconds"),
        "net_profit": 999.0,
        "account_identity": ACCOUNT_A,
        "source": "journal",
    }
    client = _client(
        tmp_path,
        monkeypatch,
        [history],
        {"trades": [journal_after_reconciliation]},
    )

    analytics = client.get("/api/trade-analytics").json()
    periods = client.get("/api/trade-analytics/periods").json()

    assert analytics["status"] == "ready"
    assert analytics["summary"]["trades"] == 1
    assert analytics["summary"]["net_profit"] == 100.0
    assert analytics["coverage"]["duplicates_removed"] == 1
    assert periods["today"]["trades"] == 1
    assert periods["today"]["net_profit"] == 100.0


def test_periods_do_not_sum_mixed_currencies(tmp_path, monkeypatch):
    today = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)
    trades = [
        _trade(ACCOUNT_A, position_id=100, exit_time=today.isoformat(timespec="seconds"), net_profit=100.0),
        _trade(ACCOUNT_B, position_id=100, exit_time=today.isoformat(timespec="seconds"), net_profit=-25.0),
    ]
    client = _client(tmp_path, monkeypatch, trades, {"trades": []})

    periods = client.get("/api/trade-analytics/periods").json()

    assert periods["today"]["mixed_currencies"] is True
    assert periods["today"]["net_profit"] is None
    by_currency = {row["currency"]: row for row in periods["today"]["by_currency"]}
    assert by_currency["USD"]["net_profit"] == 100.0
    assert by_currency["EUR"]["net_profit"] == -25.0
