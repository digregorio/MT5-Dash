"""F0' canonical contract: classification, metrics, status/error, purity."""
from __future__ import annotations

import sys

import pytest

from services import backtest_contract as bc


def test_module_does_not_import_mt5():
    assert "MetaTrader5" not in sys.modules or "MetaTrader5" not in (
        getattr(bc, "__dict__", {}).get("__builtins__", {}) or {}
    )
    import subprocess
    code = (
        "import sys; import services.backtest_contract; "
        "assert 'MetaTrader5' not in sys.modules, 'MT5 leaked into contract'; "
        "print('pure')"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "pure"


def test_normalize_timeframe():
    assert bc.normalize_timeframe("m15") == "M15"
    assert bc.normalize_timeframe(" H1 ") == "H1"
    assert bc.normalize_timeframe(15) == "M15"
    assert bc.normalize_timeframe(60) == "H1"
    assert bc.normalize_timeframe(240) == "H4"
    assert bc.normalize_timeframe(1440) == "D1"
    assert bc.normalize_timeframe(5) == "M5"
    assert bc.normalize_timeframe(30) == "M30"
    assert bc.normalize_timeframe("") == ""


def _r(values, **extra):
    out = []
    for i, value in enumerate(values):
        trade = {"symbol": "EURUSD", "direction": "long", "entry_time": f"t{i}",
                 "exit_time": f"t{i+1}", "exit_price": 1.1, "r_multiple": value,
                 "status": "closed", "exit_reason": "signal"}
        trade.update(extra)
        out.append(trade)
    return out


@pytest.mark.parametrize("values,expected", [
    ([10, -5, 0], {"wins": 1, "losses": 1, "breakeven": 1, "closed_trades": 3,
                   "win_rate": 0.5, "profit_factor": 2.0, "pf_state": "ok"}),
    ([10, 20], {"wins": 2, "losses": 0, "breakeven": 0, "closed_trades": 2,
                "win_rate": 1.0, "profit_factor": None, "pf_state": "no_losses"}),
    ([0, 0], {"wins": 0, "losses": 0, "breakeven": 2, "closed_trades": 2,
              "win_rate": None, "profit_factor": None, "pf_state": "all_breakeven"}),
    ([], {"wins": 0, "losses": 0, "breakeven": 0, "closed_trades": 0,
          "win_rate": None, "profit_factor": None, "pf_state": "no_trades"}),
    ([0], {"wins": 0, "losses": 0, "breakeven": 1, "closed_trades": 1,
           "win_rate": None, "profit_factor": None, "pf_state": "all_breakeven"}),
])
def test_truth_table(values, expected):
    stats = bc.classify_trades(_r(values), unit="R")
    for key, value in expected.items():
        assert stats[key] == value, key
    assert stats["unit"] == "R"


def test_unrated_without_stop_is_outside_wl_and_be():
    trades = _r([10]) + [{"symbol": "EURUSD", "direction": "long", "status": "closed",
                          "entry_time": "a", "exit_time": "b", "r_multiple": 0.0,
                          "r_reason": "no_stop"}]
    stats = bc.classify_trades(trades, unit="R")
    assert stats["unrated"] == 1
    assert stats["wins"] == 1 and stats["losses"] == 0 and stats["breakeven"] == 0
    assert stats["closed_trades"] == 1
    assert stats["win_rate"] == 1.0


def test_forced_end_and_open_are_published_but_outside_stats():
    trades = _r([10, -5]) + [
        {"symbol": "EURUSD", "direction": "long", "status": "closed",
         "exit_reason": "END", "r_multiple": 3.0},
        {"symbol": "EURUSD", "direction": "long", "status": "open",
         "r_multiple": None, "exit_price": None},
    ]
    stats = bc.classify_trades(trades, unit="R")
    assert stats["forced_end"] == 1
    assert stats["open_trades"] == 1
    assert stats["closed_trades"] == 2
    assert stats["wins"] == 1 and stats["losses"] == 1
    assert stats["total_r"] == 5.0


def test_currency_unit_uses_profit_field():
    trades = [{"symbol": "EURUSD", "status": "closed", "profit": 10.0},
              {"symbol": "EURUSD", "status": "closed", "profit": -2.5}]
    stats = bc.classify_trades(trades, unit="USD")
    assert stats["unit"] == "USD"
    assert stats["total"] == 7.5
    assert stats["wins"] == 1 and stats["losses"] == 1
    assert stats["win_rate"] == 0.5
    assert stats["profit_factor"] == 4.0


def test_failed_and_empty_run_statuses():
    failed = bc.failed_run("DATA_UNAVAILABLE", "no bars", symbol="EURUSD")
    assert failed["status"] == "failed"
    assert failed["error"] == {"code": "DATA_UNAVAILABLE", "message": "no bars"}
    assert failed["canonical_stats"]["closed_trades"] == 0
    empty = bc.empty_run(symbol="EURUSD")
    assert empty["status"] == "succeeded"
    assert empty["error"] is None
    assert empty["canonical_stats"]["closed_trades"] == 0


def test_ranking_key_and_adhesion_key():
    assert bc.ranking_key(strategy="DST", symbol="EURUSD", timeframe="m15", direction="long") == "DST|EURUSD|M15|long"
    assert bc.adhesion_key(symbol="EURUSD", timeframe="H1", direction="short") == "EURUSD|H1|short"