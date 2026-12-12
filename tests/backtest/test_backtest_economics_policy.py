"""Contrato aditivo de economia e publicação honesta de resultados bloqueados."""
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from services.backtest import engine as engine_mod
from services.backtest.engine import BacktestEngine
from services.backtest.metrics import calculate_metrics, create_empty_result
from services.backtest.models import BacktestResult, Trade
from services.backtest.reporting import generate_report
from services.economics_policy import EconomicsPolicy
from scripts.audit_backtest_economics_history import (
    audit_available_history, audit_runs, write_history_report,
)


START = datetime(2026, 1, 1)
END = datetime(2026, 2, 1)


def _economics(basis="blocked"):
    verified = basis == "verified_metadata"
    return {
        "economics_version": "1",
        "economics_basis": basis,
        "economics_reason": "verified" if verified else "symbol_not_verified",
        "evidence": "test-evidence" if verified else None,
        "evidence_scope": "test-scope" if verified else None,
        "directional": False,
        "costs": "gross",
        "spread_points": 7.0,
        "account_currency": "USD",
        "symbol_info_snapshot": {
            "currency_profit": "JPY",
            "trade_tick_size": 0.001,
            "trade_tick_value_profit": 9.0,
            "trade_tick_value_loss": 11.0,
            "volume_min": 0.01,
            "captured_at": "2026-01-01T00:00:00Z",
        },
    }


def test_empty_result_declares_blocked_economics_and_error():
    economics = _economics()

    result = create_empty_result(
        "EURJPY", 15, START, END,
        error="Economia não verificada",
        error_code="ECONOMICS_UNVERIFIED",
        economics=economics,
    )

    assert isinstance(result, BacktestResult)
    assert result.status == "failed"
    assert result.error == "Economia não verificada"
    assert result.error_code == "ECONOMICS_UNVERIFIED"
    assert result.economics_version == "1"
    assert result.economics_basis == "blocked"
    assert result.economics_reason == "symbol_not_verified"
    assert result.evidence is None
    assert result.evidence_scope is None
    assert result.directional is False
    assert result.costs == "gross"
    assert result.spread_points == 7.0
    assert result.account_currency == "USD"
    assert result.symbol_info_snapshot == economics["symbol_info_snapshot"]


def test_report_uses_nd_for_blocked_and_exposes_costs_snapshot():
    economics = _economics()
    result = create_empty_result(
        "EURJPY", 15, START, END,
        error="Economia não verificada",
        error_code="ECONOMICS_UNVERIFIED",
        economics=economics,
    )

    report = generate_report(result)

    assert report["status"] == "failed"
    assert report["error"] == "Economia não verificada"
    assert report["error_code"] == "ECONOMICS_UNVERIFIED"
    assert report["economics_version"] == "1"
    assert report["economics_basis"] == "blocked"
    assert report["economics_reason"] == "symbol_not_verified"
    assert report["evidence"] == "N/D"
    assert report["evidence_scope"] == "N/D"
    assert report["directional"] is False
    assert report["costs"] == "gross"
    assert report["spread_points"] == 7.0
    assert report["account_currency"] == "USD"
    assert report["symbol_info_snapshot"] == economics["symbol_info_snapshot"]
    for field in (
        "win_rate", "total_profit", "total_profit_pct", "avg_profit", "avg_loss",
        "profit_factor", "max_drawdown", "max_drawdown_pct", "sharpe_ratio",
        "max_ohlc_adverse_drawdown",
    ):
        assert report[field] == "N/D", field


def _trade(profit):
    return Trade(
        symbol="EURUSD", action="BUY", entry_time=START,
        entry_price=100.0, exit_time=START + timedelta(days=1), exit_price=110.0,
        stop_loss=95.0, take_profit=110.0, volume=0.1, profit=profit,
    )


def _metrics_args():
    curve = [(START + timedelta(days=index), 10000.0 * (1.01 ** index))
             for index in range(31)]
    trades = [_trade(10.0 if index % 2 == 0 else -5.0) for index in range(10)]
    return ("EURUSD", 15, START, END, 10000.0, curve[-1][1], trades, curve, 0.0, 0.0)


def test_calculate_metrics_publishes_economics_without_changing_sharpe():
    args = _metrics_args()
    baseline = calculate_metrics(*args)
    economics = _economics("verified_metadata")

    result = calculate_metrics(*args, economics=economics)

    assert baseline.risk_stats["sharpe_state"] == "ok"
    assert result.sharpe_ratio == baseline.sharpe_ratio
    assert result.risk_stats == baseline.risk_stats
    assert result.status == "succeeded"
    assert result.error is None
    assert result.error_code is None
    assert result.economics_version == "1"
    assert result.economics_basis == "verified_metadata"
    assert result.economics_reason == "verified"
    assert result.evidence == "test-evidence"
    assert result.evidence_scope == "test-scope"
    assert result.costs == "gross"
    assert result.spread_points == 7.0
    assert result.account_currency == "USD"
    assert result.symbol_info_snapshot == economics["symbol_info_snapshot"]


def test_empty_result_enforces_failed_status_and_blocked_basis_on_error():
    for error, error_code in (("Falha de economia", None), (None, "ECONOMICS_UNVERIFIED")):
        result = create_empty_result(
            "EURJPY", 15, START, END,
            error=error,
            error_code=error_code,
            economics=_economics("verified_metadata"),
        )

        assert result.status == "failed"
        assert result.economics_basis == "blocked"


def test_empty_result_blocked_economics_without_error_is_failed():
    result = create_empty_result(
        "EURJPY", 15, START, END,
        economics=_economics("blocked"),
    )

    assert result.status == "failed"
    assert result.economics_basis == "blocked"
    assert result.error is None
    assert result.error_code is None


def test_calculate_metrics_enforces_blocked_status_without_changing_sharpe():
    args = _metrics_args()
    baseline = calculate_metrics(*args)

    result = calculate_metrics(*args, economics=_economics("blocked"))

    assert baseline.risk_stats["sharpe_state"] == "ok"
    assert result.status == "failed"
    assert result.economics_basis == "blocked"
    assert result.sharpe_ratio == baseline.sharpe_ratio
    assert result.risk_stats == baseline.risk_stats
    assert result.directional is False


def test_report_sanitizes_risk_stats_when_economics_blocked():
    args = _metrics_args()
    baseline = calculate_metrics(*args)
    result = calculate_metrics(*args, economics=_economics("blocked"))
    original_risk_stats = dict(result.risk_stats)
    assert original_risk_stats["sharpe"] == baseline.sharpe_ratio
    assert original_risk_stats["sharpe"] is not None

    report = generate_report(result)

    assert report["sharpe_ratio"] == "N/D"
    assert report["risk_stats"] == {**original_risk_stats, "sharpe": None}
    assert report["risk_stats"] is not result.risk_stats
    assert result.risk_stats == original_risk_stats


def test_report_uses_nd_for_missing_error_code():
    result = create_empty_result(
        "EURJPY", 15, START, END,
        economics=_economics("blocked"),
    )

    report = generate_report(result)

    assert report["error"] == "N/D"
    assert report["error_code"] == "N/D"
    assert report["directional"] is False


def _engine_policy(*symbols, directional=False):
    return EconomicsPolicy({
        "schema_version": "mt5-economics-policy/1",
        "economics_version": "1",
        "server": "SRV",
        "account_currency": "USD",
        "symbols": {
            symbol: {
                "economics_version": "1",
                "economics_basis": "verified_metadata",
                "directional": directional,
                "evidence": "two-stable-runs",
                "evidence_scope": "test-scope",
            }
            for symbol in symbols
        },
    })


def _symbol_info(**overrides):
    values = {
        "point": 0.001,
        "trade_contract_size": 100000.0,
        "trade_tick_size": 0.001,
        "trade_tick_value": 10.0,
        "trade_tick_value_profit": 9.0,
        "trade_tick_value_loss": 11.0,
        "volume_min": 0.01,
        "volume_step": 0.01,
        "currency_profit": "JPY",
        "bid": 150.0,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _engine_bars(n=55):
    return [
        {
            "time": START + timedelta(minutes=15 * index),
            "open": 149.9,
            "high": 150.1,
            "low": 149.8,
            "close": 150.0,
            "tick_volume": 10,
            "spread": 1,
            "real_volume": 10,
        }
        for index in range(n)
    ]


class _NoTradeAutomation:
    def __init__(self, *args, **kwargs):
        self.min_confluence_score = 60
        self.default_volume = 0.1

    def generate_signal(self, *args, **kwargs):
        return None


_UNSET = object()


def _run_engine(
    monkeypatch, *, symbol="EURJPY", policy=_UNSET, account=_UNSET, info=_UNSET,
    bars=_UNSET, automation=_UNSET, spread_points=7.0,
):
    if policy is _UNSET:
        policy = _engine_policy(symbol)
    if account is _UNSET:
        account = SimpleNamespace(server="SRV", currency="USD")
    if info is _UNSET:
        info = _symbol_info()
    if bars is _UNSET:
        bars = _engine_bars()
    if automation is _UNSET:
        automation = _NoTradeAutomation

    symbol_calls = []

    def get_symbol_info(requested):
        symbol_calls.append(requested)
        if requested != symbol:
            raise AssertionError(f"FX/synthetic lookup is forbidden: {requested}")
        return info

    monkeypatch.setattr(engine_mod.mt5, "account_info", lambda: account)
    monkeypatch.setattr(engine_mod.mt5, "symbol_select", lambda *args: True)
    monkeypatch.setattr(engine_mod.mt5, "symbol_info", get_symbol_info)
    monkeypatch.setattr(engine_mod, "SmartMoneyAutomation", automation)
    monkeypatch.setattr("utils.symbol_validator.normalize_symbol", lambda value: value)

    engine = BacktestEngine(
        smart_money_service=None,
        asset_service=None,
        economics_policy=policy,
    )
    monkeypatch.setattr(engine, "_get_smart_money_data_for_backtest", lambda *args: {"ok": True})
    result = engine.run(
        symbol, 15, START, END,
        bars=bars,
        spread_points=spread_points,
    )
    return result, symbol_calls


def test_verified_foreign_metadata_runs_without_fx(monkeypatch):
    result, symbol_calls = _run_engine(monkeypatch)

    assert isinstance(result, BacktestResult)
    assert result.status == "succeeded"
    assert result.error is None
    assert result.error_code is None
    assert result.economics_basis == "verified_metadata"
    assert result.economics_reason == "verified"
    assert result.evidence == "two-stable-runs"
    assert result.evidence_scope == "test-scope"
    assert result.costs == "gross"
    assert result.spread_points == 7.0
    assert result.account_currency == "USD"
    assert result.total_trades == 0
    assert symbol_calls == ["EURJPY"]

    snapshot = dict(result.symbol_info_snapshot)
    captured_at = snapshot.pop("captured_at")
    assert snapshot == {
        "point": 0.001,
        "trade_contract_size": 100000.0,
        "trade_tick_size": 0.001,
        "trade_tick_value": 10.0,
        "trade_tick_value_profit": 9.0,
        "trade_tick_value_loss": 11.0,
        "volume_min": 0.01,
        "volume_step": 0.01,
        "currency_profit": "JPY",
    }
    assert datetime.fromisoformat(captured_at.replace("Z", "+00:00")).tzinfo is not None


def test_unverified_symbol_is_blocked_even_same_currency(monkeypatch):
    result, symbol_calls = _run_engine(
        monkeypatch,
        symbol="EURUSD",
        policy=_engine_policy("EURJPY"),
        info=_symbol_info(currency_profit="USD"),
    )

    assert isinstance(result, BacktestResult)
    assert result.status == "failed"
    assert result.error_code == "ECONOMICS_UNVERIFIED"
    assert result.economics_basis == "blocked"
    assert result.economics_reason == "symbol_not_verified"
    assert result.account_currency == "USD"
    assert result.symbol_info_snapshot["currency_profit"] == "USD"
    assert result.total_trades == 0
    assert symbol_calls == ["EURUSD"]


@pytest.mark.parametrize("account,reason", [
    (SimpleNamespace(server="OTHER", currency="USD"), "server_mismatch"),
    (SimpleNamespace(server="SRV", currency="JPY"), "account_currency_mismatch"),
])
def test_wrong_server_or_currency_is_blocked(monkeypatch, account, reason):
    result, symbol_calls = _run_engine(monkeypatch, account=account)

    assert result.status == "failed"
    assert result.error_code == "ECONOMICS_UNVERIFIED"
    assert result.economics_basis == "blocked"
    assert result.economics_reason == reason
    assert result.total_trades == 0
    assert symbol_calls == ["EURJPY"]


@pytest.mark.parametrize("info,reason,error_fragment", [
    (None, "symbol_info_unavailable", "Cannot get symbol info for 'EURJPY'"),
    (
        _symbol_info(trade_tick_value=0.0),
        "invalid_tick_value",
        "invalid trade_tick_value: 0.0",
    ),
    (
        _symbol_info(trade_tick_size=0.0),
        "invalid_tick_size",
        "invalid trade_tick_size: 0.0",
    ),
], ids=["missing", "zero_tick_value", "zero_tick_size"])
def test_symbol_info_unavailable_returns_typed_failed_result(
    monkeypatch, info, reason, error_fragment,
):
    result, symbol_calls = _run_engine(monkeypatch, info=info)

    assert isinstance(result, BacktestResult)
    assert result.status == "failed"
    assert result.error_code == "SYMBOL_INFO_UNAVAILABLE"
    assert result.error is not None
    assert error_fragment in result.error
    assert result.economics_basis == "blocked"
    assert result.economics_reason == reason
    assert result.total_trades == 0
    assert symbol_calls == ["EURJPY"]
    if info is None:
        assert result.symbol_info_snapshot is None
    else:
        assert result.symbol_info_snapshot["trade_tick_value"] == info.trade_tick_value
        assert result.symbol_info_snapshot["trade_tick_size"] == info.trade_tick_size


@pytest.mark.parametrize("overrides", [
    {"trade_tick_value_profit": 0.0},
    {"trade_tick_value_loss": None},
])
def test_directional_symbol_requires_both_tick_values(monkeypatch, overrides):
    result, symbol_calls = _run_engine(
        monkeypatch,
        symbol="USDJPY",
        policy=_engine_policy("USDJPY", directional=True),
        info=_symbol_info(**overrides),
    )

    assert result.status == "failed"
    assert result.error_code == "DIRECTIONAL_TICK_VALUES_REQUIRED"
    assert result.economics_basis == "blocked"
    assert result.total_trades == 0
    assert symbol_calls == ["USDJPY"]


def test_missing_profit_currency_is_rejected(monkeypatch):
    result, _ = _run_engine(
        monkeypatch,
        info=_symbol_info(currency_profit=""),
    )

    assert result.status == "failed"
    assert result.error_code == "SYMBOL_INFO_UNAVAILABLE"
    assert result.economics_basis == "blocked"
    assert result.total_trades == 0


@pytest.mark.parametrize("account", [
    None,
    SimpleNamespace(server="SRV", currency=""),
    SimpleNamespace(server="", currency="USD"),
])
def test_account_info_and_identity_are_required(monkeypatch, account):
    result, symbol_calls = _run_engine(monkeypatch, account=account)

    assert result.status == "failed"
    assert result.error_code == "ACCOUNT_INFO_UNAVAILABLE"
    assert result.economics_basis == "blocked"
    assert result.account_currency is None
    assert result.total_trades == 0
    assert symbol_calls == []


def test_invalid_policy_is_blocked(monkeypatch):
    result, symbol_calls = _run_engine(
        monkeypatch,
        policy=EconomicsPolicy({}),
    )

    assert result.status == "failed"
    assert result.error_code == "ECONOMICS_UNVERIFIED"
    assert result.economics_basis == "blocked"
    assert result.economics_reason == "invalid_policy"
    assert result.total_trades == 0
    assert symbol_calls == ["EURJPY"]


def test_verified_empty_data_publishes_economics(monkeypatch):
    result, symbol_calls = _run_engine(monkeypatch, bars=[])

    assert result.status == "succeeded"
    assert result.economics_basis == "verified_metadata"
    assert result.account_currency == "USD"
    assert result.symbol_info_snapshot["currency_profit"] == "JPY"
    assert symbol_calls == ["EURJPY"]


def test_unverified_empty_data_is_blocked(monkeypatch):
    result, symbol_calls = _run_engine(
        monkeypatch,
        symbol="EURUSD",
        policy=_engine_policy("EURJPY"),
        info=_symbol_info(currency_profit="USD"),
        bars=[],
    )

    assert result.status == "failed"
    assert result.error_code == "ECONOMICS_UNVERIFIED"
    assert result.economics_basis == "blocked"
    assert result.economics_reason == "symbol_not_verified"
    assert symbol_calls == ["EURUSD"]


def test_directional_values_reach_close_mtm_adverse_and_end(monkeypatch):
    bars = _engine_bars(n=54)
    for bar in bars:
        bar.update(open=100.0, high=100.0, low=100.0, close=100.0)
    bars[51].update(open=100.0, high=102.0, low=100.0, close=101.0)
    bars[52].update(open=101.0, high=101.0, low=99.5, close=100.0)
    bars[53].update(open=100.0, high=100.5, low=100.0, close=100.5)

    class _DirectionalAutomation:
        def __init__(self, *args, **kwargs):
            self.min_confluence_score = 60
            self.default_volume = 1.0
            self.calls = 0

        def generate_signal(self, *args, **kwargs):
            self.calls += 1
            stop_loss, take_profit = (95.0, 102.0) if self.calls == 1 else (90.0, 200.0)
            return SimpleNamespace(
                confluence_score=100, action="BUY", entry_price_smart=None,
                stop_loss=stop_loss, stop_loss_advanced=None,
                take_profit=take_profit, take_profit_advanced=None, volume=1.0,
            )

    policy = _engine_policy("EURUSD", directional=True)
    result, _ = _run_engine(
        monkeypatch,
        symbol="EURUSD",
        policy=policy,
        info=_symbol_info(
            point=1.0, trade_contract_size=1.0, trade_tick_size=1.0,
            trade_tick_value=5.0, trade_tick_value_profit=2.0,
            trade_tick_value_loss=7.0, volume_min=1.0, volume_step=1.0,
            currency_profit="USD", bid=100.0,
        ),
        bars=bars,
        automation=_DirectionalAutomation,
        spread_points=0.0,
    )

    assert result.status == "succeeded"
    assert [trade.exit_reason for trade in result.trades] == ["TP", "END"]
    # TP: (102 - 100) * 2 * 1 = 4; END: (100.5 - 101) * 7 * 1 = -3.5.
    assert result.trades[0].profit == pytest.approx(4.0)
    assert result.trades[1].profit == pytest.approx(-3.5)
    # Bar 52 MTM: 10004 + (100 - 101) * 7 * 1 = 9997.
    marked_equity = next(
        equity for at, equity in result.equity_curve if at == bars[52]["time"]
    )
    assert marked_equity == pytest.approx(9997.0)
    # Bar 52 adverse: 10004 - (10004 + (99.5 - 101) * 7 * 1) = 10.5.
    assert result.max_ohlc_adverse_drawdown == pytest.approx(10.5)
    assert result.total_profit == pytest.approx(0.5)
    assert result.equity_curve[-1][1] == pytest.approx(10000.5)

    trade = Trade(
        symbol="EURUSD", action="BUY", entry_time=START, entry_price=100.0,
        exit_time=None, exit_price=None, stop_loss=90.0, take_profit=200.0,
        volume=1.0,
    )
    marked = BacktestEngine(None, None, economics_policy=policy)._mark_to_market(
        trade, close=99.0, tick_size=1.0, tick_value=5.0, contract_size=1.0,
        point=1.0, tick_value_profit=2.0, tick_value_loss=7.0,
    )
    assert marked["unrealized_profit"] == pytest.approx(-7.0)


def test_history_audit_classifies_legacy_money_and_preserves_r_and_verified():
    runs = [
        {"run_id": "legacy-money", "symbol": "EURJPY", "unit": "money",
         "created_at": "2025-12-25T00:00:00"},
        {"run_id": "r-run", "symbol": "EURJPY", "unit": "R",
         "created_at": "2026-01-01T00:00:00"},
        {"run_id": "blocked", "symbol": "EURJPY", "unit": "money",
         "created_at": "2026-01-01T00:00:00", "economics_basis": "blocked"},
        {"run_id": "verified", "symbol": "EURJPY", "unit": "money",
         "created_at": "2026-01-01T00:00:00", "economics_basis": "verified_metadata",
         "symbol_info_snapshot": {"currency_profit": "JPY"}},
        {"run_id": "before-cutoff", "symbol": "EURJPY", "unit": "money",
         "created_at": "2025-12-24T23:59:59"},
        {"run_id": "usd", "symbol": "EURUSD", "unit": "money",
         "created_at": "2026-01-01T00:00:00"},
        {"run_id": "unknown-currency", "symbol": "JPN225", "unit": "money",
         "created_at": "2026-01-01T00:00:00"},
    ]

    summary = audit_runs(runs)
    audited = {run["run_id"]: run for run in summary["runs"]}

    assert summary["total_scanned"] == 7
    assert summary["total_in_scope"] == 4
    assert summary["counts"] == {
        "legacy_unverified": 1, "R": 1, "blocked": 1, "verified_metadata": 1,
    }
    assert summary["exclusions"] == {"legacy_unverified": 1, "blocked": 1}
    assert summary["limits"] == {"unknown_profit_currency": 1}
    assert audited["legacy-money"]["classification"] == "legacy_unverified"
    assert audited["legacy-money"]["excluded"] is True
    assert audited["r-run"]["unit"] == "R"
    assert audited["r-run"]["classification"] == "R"
    assert audited["r-run"]["excluded"] is False
    assert audited["blocked"]["classification"] == "blocked"
    assert audited["blocked"]["excluded"] is True
    assert audited["verified"]["classification"] == "verified_metadata"
    assert audited["verified"]["economics_basis"] == "verified_metadata"
    assert audited["verified"]["excluded"] is False
    assert all("economics_basis" not in run for run in runs[:2])


def test_r_explicit_legacy_unverified_is_excluded():
    runs = [
        {"run_id": "explicit-legacy-r", "symbol": "EURJPY", "unit": "R",
         "created_at": "2026-01-01T00:00:00",
         "economics_basis": "legacy_unverified"},
        {"run_id": "missing-basis-r", "symbol": "EURJPY", "unit": "R",
         "created_at": "2026-01-01T00:00:00"},
    ]

    summary = audit_runs(runs)
    audited = {run["run_id"]: run for run in summary["runs"]}

    assert audited["explicit-legacy-r"]["classification"] == "legacy_unverified"
    assert audited["explicit-legacy-r"]["excluded"] is True
    assert audited["missing-basis-r"]["classification"] == "R"
    assert audited["missing-basis-r"]["excluded"] is False
    assert summary["counts"] == {"legacy_unverified": 1, "R": 1}
    assert summary["exclusions"] == {"legacy_unverified": 1}


def test_history_audit_reads_json_and_sqlite_without_modifying_sources(tmp_path):
    import json
    import sqlite3

    reports = tmp_path / "data" / "backtest_reports"
    reports.mkdir(parents=True)
    json_path = reports / "verified.json"
    json_path.write_text(json.dumps({
        "id": "json-verified", "symbol": "EURJPY", "unit": "money",
        "created_at": "2026-01-02T00:00:00",
        "economics_basis": "verified_metadata",
        "symbol_info_snapshot": {"currency_profit": "JPY"},
    }), encoding="utf-8")
    sqlite_path = tmp_path / "data" / "ops.sqlite"
    connection = sqlite3.connect(sqlite_path)
    connection.execute("CREATE TABLE backtest_runs (run_id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
    connection.execute("INSERT INTO backtest_runs VALUES (?, ?)", (
        "sqlite-legacy", json.dumps({
            "run_id": "sqlite-legacy", "symbol": "EURJPY", "unit": "money",
            "created_at": "2026-01-03T00:00:00",
        }),
    ))
    connection.commit()
    connection.close()
    before = {path: path.read_bytes() for path in (json_path, sqlite_path)}

    summary = audit_available_history(tmp_path)

    assert summary["total_scanned"] == 2
    assert summary["total_in_scope"] == 2
    assert summary["counts"] == {"verified_metadata": 1, "legacy_unverified": 1}
    assert summary["exclusions"] == {"legacy_unverified": 1}
    assert {run["run_id"] for run in summary["runs"]} == {"json-verified", "sqlite-legacy"}
    assert summary["limits"] == {}
    assert before == {path: path.read_bytes() for path in (json_path, sqlite_path)}


def test_conflicting_run_ids_are_excluded_and_reported(tmp_path):
    import json
    import sqlite3

    reports = tmp_path / "data" / "backtest_reports"
    reports.mkdir(parents=True)
    json_path = reports / "runs.json"
    shared_verified = {
        "run_id": "shared-run", "symbol": "EURJPY", "unit": "money",
        "created_at": "2026-01-02T00:00:00", "status": "succeeded",
        "economics_basis": "verified_metadata",
    }
    duplicate_verified = {
        "run_id": "duplicate-run", "symbol": "EURJPY", "unit": "money",
        "created_at": "2026-01-02T00:00:00", "status": "succeeded",
        "economics_basis": "verified_metadata",
    }
    json_path.write_text(json.dumps({"runs": [
        shared_verified,
        duplicate_verified,
        {"run_id": "unit-conflict", "symbol": "EURJPY", "unit": "R",
         "created_at": "2026-01-02T00:00:00", "status": "succeeded",
         "economics_basis": "legacy_unverified"},
    ]}), encoding="utf-8")
    sqlite_path = tmp_path / "data" / "ops.sqlite"
    connection = sqlite3.connect(sqlite_path)
    connection.execute("CREATE TABLE backtest_runs (run_id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
    sqlite_records = [
        {**shared_verified, "economics_basis": "blocked"},
        duplicate_verified,
        {"run_id": "unit-conflict", "symbol": "EURJPY", "unit": "money",
         "created_at": "2026-01-02T00:00:00", "status": "succeeded",
         "economics_basis": "legacy_unverified"},
    ]
    for record in sqlite_records:
        connection.execute(
            "INSERT INTO backtest_runs VALUES (?, ?)",
            (record["run_id"], json.dumps(record)),
        )
    connection.commit()
    connection.close()
    before = {path: path.read_bytes() for path in (json_path, sqlite_path)}

    summary = audit_available_history(tmp_path)

    assert summary["total_scanned"] == 6
    assert summary["total_in_scope"] == 3
    assert [run["run_id"] for run in summary["runs"]] == ["duplicate-run"]
    assert summary["runs"][0]["duplicate_count"] == 2
    assert summary["counts"] == {"conflicting_run_id": 2, "verified_metadata": 1}
    assert summary["exclusions"] == {"conflicting_run_id": 2}
    assert summary["limits"] == {"conflicting_run_ids": 2}
    conflicts = {conflict["run_id"]: conflict for conflict in summary["conflicts"]}
    assert set(conflicts) == {"shared-run", "unit-conflict"}
    shared = conflicts["shared-run"]
    assert shared["reason"] == "classification_or_unit_mismatch"
    assert shared["excluded"] is True
    copies = {copy["source"]: copy for copy in shared["copies"]}
    assert copies["data/ops.sqlite"]["classification"] == "blocked"
    assert copies["data/ops.sqlite"]["economics_basis"] == "blocked"
    assert copies["data/ops.sqlite"]["status"] == "succeeded"
    assert copies["data/backtest_reports/runs.json"]["classification"] == "verified_metadata"
    assert copies["data/backtest_reports/runs.json"]["economics_basis"] == "verified_metadata"
    assert {copy["unit"] for copy in conflicts["unit-conflict"]["copies"]} == {"R", "money"}
    assert {copy["classification"] for copy in conflicts["unit-conflict"]["copies"]} == {
        "legacy_unverified",
    }
    assert before == {path: path.read_bytes() for path in (json_path, sqlite_path)}


def test_history_audit_missing_sources_is_a_limit_not_an_empty_universe(tmp_path):
    summary = audit_available_history(tmp_path)

    assert summary["sources"] == []
    assert summary["total_scanned"] is None
    assert summary["total_in_scope"] is None
    assert summary["runs"] == []
    assert summary["limits"] == {"no_sources": 1}


def test_history_report_is_optional_and_confined_to_forensics(tmp_path):
    summary = audit_available_history(tmp_path)
    assert not (tmp_path / "docs").exists()

    destination = write_history_report(
        summary, tmp_path, "docs/forensics/history-audit.md",
    )

    assert destination == tmp_path / "docs" / "forensics" / "history-audit.md"
    assert "no_sources" in destination.read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        write_history_report(summary, tmp_path, "outside.md")
    assert not (tmp_path / "outside.md").exists()
