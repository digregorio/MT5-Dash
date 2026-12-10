"""Phase B contract tests: aliases, historical ingestion, analytics."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from services import instrument_identity as identity
from services.trade_analytics_service import TradeAnalyticsService
from services.trade_enrichment import killzone_label, session_label
from services.trade_history_service import TradeHistoryService


# ----------------------------------------------------------------- aliases
def test_alias_resolution_broker_variants_and_unknown_preserved():
    assert identity.canonical_symbol("GOLD") == "XAUUSD"
    assert identity.canonical_symbol("XAUUSDm") == "XAUUSD"
    assert identity.canonical_symbol("XAUUSD.pro") == "XAUUSD"
    assert identity.canonical_symbol("US30.cash") == "US30"
    # unknown names are never rewritten into known ones
    assert identity.canonical_symbol("ZQXm") == "ZQXM"
    assert identity.canonical_symbol("") == "UNKNOWN"


def test_alias_contract_overlay_and_distinct_instruments(tmp_path):
    contract = tmp_path / "instrument_aliases.v1.json"
    contract.write_text(json.dumps({
        "schema_version": 1,
        "aliases": {"XAUUSD": ["GOLD", "OURO"], "PLATINUM": ["XPTUSD", "PLAT"]},
        "distinct_instruments": {"GC": "COMEX gold futures are not spot gold"},
    }), encoding="utf-8")
    health = identity.reload_aliases(contract)
    try:
        assert health["source"] == "shared_contract"
        assert identity.canonical_symbol("XPTUSD") == "PLATINUM"
        assert identity.canonical_symbol("GC") == "GC"
        assert identity.is_distinct_instrument("GC")
        assert identity.canonical_symbol("GOLD") == "XAUUSD"
    finally:
        # restore the project contract (or the internal table when absent)
        from config import SHARED_CONTRACTS_DIR
        identity.reload_aliases(SHARED_CONTRACTS_DIR / "instrument_aliases.v1.json")


def test_resolve_broker_symbols_prefers_exact_match():
    mapping = identity.resolve_broker_symbols(["XAUUSD", "US30", "PLATINUM"], ["GOLD", "XAUUSD", "XAUUSDm", "US30.cash", "EURUSD"])
    assert mapping["XAUUSD"]["broker_symbol"] == "XAUUSD"
    assert mapping["XAUUSD"]["status"] == "mapped"
    assert mapping["US30"]["broker_symbol"] == "US30.cash"
    assert mapping["PLATINUM"]["status"] == "unmapped"


def test_account_identity_key():
    acc = identity.account_identity({"login": 123, "server": "ICMarkets-Demo", "currency": "USD"})
    assert acc["account_key"] == "ICMARKETS:123:ICMarkets-Demo"
    assert acc["broker"] == "ICMARKETS"


# ----------------------------------------------------------------- sessions
def test_session_and_killzone_labels():
    assert session_label(datetime(2026, 3, 2, 3, 0)) == "asia"
    assert session_label(datetime(2026, 3, 2, 10, 0)) == "london"
    assert session_label(datetime(2026, 3, 2, 16, 0)) == "overlap"
    assert session_label(datetime(2026, 3, 2, 20, 0)) == "new_york"
    assert session_label(datetime(2026, 3, 2, 23, 30)) == "off_hours"
    assert killzone_label(datetime(2026, 3, 2, 16, 0)) == "ny_am_kz"
    assert killzone_label(datetime(2026, 3, 2, 13, 0)) is None


# ----------------------------------------------------------------- history
def _deal(ticket, position_id, entry, kind, symbol, when, price, profit=0.0, volume=1.0):
    # MT5 encodes server time as if it were a UTC epoch.
    epoch = when.replace(tzinfo=timezone.utc).timestamp()
    return SimpleNamespace(ticket=ticket, order=ticket, position_id=position_id, time=epoch, type=kind, entry=entry,
                           reason=0, volume=volume, price=price, profit=profit, commission=-1.0 if entry == 1 else 0.0, swap=0.0, fee=0.0,
                           symbol=symbol, comment="", magic=0)


class _FakeMT5:
    def __init__(self, deals, account):
        self.deals = deals
        self.account = account
        self.connected = True

    def get_account_info(self):
        return self.account

    def run_serialized(self, func, *args, timeout=10.0):
        return self.deals

    def get_server_utc_offset_hours(self):
        return 3.0


class _FakeStorage:
    def __init__(self):
        self.trades = []
        self.metadata = None

    def save_historical_trades(self, trades):
        self.trades.extend(trades)

    def save_history_sync_metadata(self, metadata):
        self.metadata = metadata


def _history_fixture():
    base = datetime(2026, 3, 2, 10, 15)  # server time, London session
    deals_a = [
        _deal(1, 100, 0, 0, "GOLD", base, 2000.0),
        _deal(2, 100, 1, 1, "GOLD", base + timedelta(minutes=40), 2010.0, profit=100.0),
        _deal(3, 101, 0, 1, "US30.cash", base + timedelta(hours=6), 39000.0),           # 16:15 overlap, sell
        _deal(4, 101, 1, 0, "US30.cash", base + timedelta(hours=6, minutes=20), 39050.0, profit=-50.0),
        _deal(5, 0, 2, 0, "", base, 0.0, profit=1000.0),                                # balance deal, ignored
    ]
    deals_b = [
        _deal(9, 200, 0, 0, "XAUUSDm", base + timedelta(days=1), 2020.0),
        _deal(10, 200, 1, 1, "XAUUSDm", base + timedelta(days=1, minutes=10), 2015.0, profit=-25.0),
    ]
    acc_a = {"login": 1, "server": "BrokerA-Live", "currency": "USD"}
    acc_b = {"login": 2, "server": "BrokerB-Real", "currency": "USD"}
    return deals_a, acc_a, deals_b, acc_b


def test_history_build_normalizes_multi_account_and_enriches_time():
    deals_a, acc_a, deals_b, acc_b = _history_fixture()
    svc = TradeHistoryService(_FakeMT5(deals_a, acc_a), _FakeStorage(), server_offset_hours=3.0)
    trades = svc._build_trades([svc._deal_dict(d) for d in deals_a], acc_a)
    assert len(trades) == 2
    gold = next(t for t in trades if t["broker_symbol"] == "GOLD")
    assert gold["canonical_symbol"] == "XAUUSD"
    assert gold["direction"] == "Buy"
    assert gold["net_profit"] == pytest.approx(99.0)   # 100 - 1 commission
    assert gold["outcome"] == "WIN"
    assert gold["entry_session"] == "london"
    assert gold["entry_hour"] == 10
    assert gold["entry_time_utc"].startswith("2026-03-02T07:15")  # server 10:15 - 3h
    assert gold["trade_id"] == "BROKERA:1:BrokerA-Live:position:100"
    dow = next(t for t in trades if t["canonical_symbol"] == "US30")
    assert dow["direction"] == "Sell" and dow["outcome"] == "LOSS" and dow["entry_session"] == "overlap"

    svc_b = TradeHistoryService(_FakeMT5(deals_b, acc_b), _FakeStorage(), server_offset_hours=3.0)
    trades_b = svc_b._build_trades([svc_b._deal_dict(d) for d in deals_b], acc_b)
    assert trades_b[0]["canonical_symbol"] == "XAUUSD"
    assert trades_b[0]["account"]["account_key"] != gold["account"]["account_key"]


def test_sync_refuses_without_account_identity():
    storage = _FakeStorage()
    svc = TradeHistoryService(_FakeMT5([], {}), storage)
    result = svc.sync(days=30)
    assert result["status"] == "error"
    assert "account" in result["error"].lower()
    assert storage.trades == []
    assert storage.metadata["status"] == "error"


def test_sync_fetches_complete_position_when_opening_is_outside_window(monkeypatch):
    deals, account, _, _ = _history_fixture()
    storage = _FakeStorage()
    service = TradeHistoryService(_FakeMT5(deals[:2], account), storage)
    monkeypatch.setattr(service, "_fetch_deals", lambda *args: [service._deal_dict(deals[1])])
    result = service.sync(days=16)
    assert result["trades_imported"] == 1
    assert storage.trades[0]["net_profit"] == 99
    assert storage.metadata["status"] == "ok"


def test_sync_ok_records_coverage():
    deals_a, acc_a, *_ = _history_fixture()
    storage = _FakeStorage()
    svc = TradeHistoryService(_FakeMT5(deals_a, acc_a), storage)
    result = svc.sync(days=30)
    assert result["status"] == "ok"
    assert result["trades_imported"] == 2
    assert result["server_utc_offset_hours"] == 3.0
    assert result["coverage"]["first_exit"] is not None


# ----------------------------------------------------------------- analytics
def test_analytics_consolidates_by_canonical_and_separates_accounts():
    deals_a, acc_a, deals_b, acc_b = _history_fixture()
    svc_a = TradeHistoryService(_FakeMT5(deals_a, acc_a), _FakeStorage(), server_offset_hours=3.0)
    svc_b = TradeHistoryService(_FakeMT5(deals_b, acc_b), _FakeStorage(), server_offset_hours=3.0)
    trades = svc_a._build_trades([svc_a._deal_dict(d) for d in deals_a], acc_a) + svc_b._build_trades([svc_b._deal_dict(d) for d in deals_b], acc_b)
    report = TradeAnalyticsService.analyze(trades, {"status": "ok"})

    assert report["status"] == "ready"
    assert report["summary"]["trades"] == 3
    gold = next(r for r in report["by_asset"] if r["asset"] == "XAUUSD")
    assert gold["trades"] == 2                       # GOLD + XAUUSDm consolidated
    assert len(report["by_account"]) == 2
    assert report["coverage"]["multi_account_assets"] == ["XAUUSD"]
    assert {r["session"] for r in report["by_session"]} >= {"london", "overlap"}
    assert any(r["entry_hour"] == "10:00" for r in report["by_entry_hour"])
    assert report["summary"]["max_drawdown"] <= 0
    assert report["coverage"]["small_sample"] is True
    assert len(report["equity_curve"]) == 3
    assert report["heatmap"]


def test_analytics_edge_and_loss_clusters_require_sample():
    trades = []
    for i in range(12):
        hour = 9 if i % 2 == 0 else 20
        trades.append({
            "trade_id": f"t{i}", "canonical_symbol": "EURUSD", "direction": "Buy", "outcome": "WIN" if hour == 9 else "LOSS",
            "net_profit": 10.0 if hour == 9 else -8.0,
            "entry_time": f"2026-03-{2 + i % 5:02d}T{hour:02d}:00:00", "exit_time": f"2026-03-{2 + i % 5:02d}T{hour + 1:02d}:00:00",
            "account": {"account_key": "X:1:S", "broker": "X"},
        })
    report = TradeAnalyticsService.analyze(trades)
    winners = [c for c in report["edge_candidates"] if c["dimension"] == "entry_hour"]
    losers = [c for c in report["loss_clusters"] if c["dimension"] == "entry_hour"]
    assert winners and winners[0]["value"] == "09:00"
    assert losers and losers[0]["value"] == "20:00"
    assert all(c["sample_size"] >= 5 for c in report["edge_candidates"])


def test_filter_trades():
    trades = [
        {"canonical_symbol": "XAUUSD", "direction": "Buy", "entry_session": "london", "exit_time": "2026-01-05T10:00:00", "account": {"broker": "A", "account_key": "A:1:s"}},
        {"canonical_symbol": "US30", "direction": "Sell", "entry_session": "overlap", "exit_time": "2026-02-05T10:00:00", "account": {"broker": "B", "account_key": "B:2:s"}},
    ]
    assert len(TradeAnalyticsService.filter_trades(trades, broker="a")) == 1
    assert len(TradeAnalyticsService.filter_trades(trades, asset="us30")) == 1
    assert len(TradeAnalyticsService.filter_trades(trades, direction="buy")) == 1
    assert len(TradeAnalyticsService.filter_trades(trades, session="overlap")) == 1
    assert len(TradeAnalyticsService.filter_trades(trades, date_from="2026-02-01")) == 1
    assert len(TradeAnalyticsService.filter_trades(trades, date_to="2026-01-31")) == 1


def test_selected_period_curve_excludes_old_profit_and_includes_both_boundary_days():
    trades = [
        {"trade_id": str(i), "canonical_symbol": "EURUSD", "direction": "Buy",
         "account": {"account_key": "A:1:s", "broker": "A", "currency": "USD"},
         "exit_time": when, "entry_time": when, "net_profit": profit,
         "outcome": "WIN" if profit > 0 else "LOSS"}
        for i, (when, profit) in enumerate([
            ("2026-11-05T23:59:59", 9000),
            ("2026-11-06T00:00:00", 120),
            ("2026-12-05T23:59:59", -40),
            ("2026-12-06T00:00:00", 700),
        ])
    ]
    filtered = TradeAnalyticsService.filter_trades(trades, date_from="2026-11-06", date_to="2026-12-05")
    report = TradeAnalyticsService.analyze(filtered)
    assert report["summary"]["trades"] == 2
    assert report["summary"]["net_profit"] == 80
    assert [row["cumulative_profit"] for row in report["equity_curve"]] == [120, 80]
    assert report["equity_curve"][-1]["drawdown"] == -40
