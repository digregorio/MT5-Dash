"""F3: derived adhesion matrix with same-window/unit comparability."""
from __future__ import annotations

from services.backtest_matrix import build_matrix


def _run(run_id, strategy, symbol, timeframe, direction, total_r, input_hash="h1",
         unit="R", closed=10):
    return {
        "run_id": run_id, "strategy": strategy, "symbol": symbol,
        "timeframe": timeframe, "direction": direction, "unit": unit,
        "input_hash": input_hash,
        "canonical_stats": {"total_r": total_r, "closed_trades": closed},
        "ranking_key": f"{strategy}|{symbol}|{timeframe}|{direction}",
        "data_quality": {"coverage": 1.0},
        "created_at": "2026-01-01T00:00:00",
    }


def test_matrix_groups_by_strategy_symbol_timeframe_direction():
    runs = [
        _run("r1", "DST", "EURUSD", "M15", "long", 5.0),
        _run("r2", "KST", "EURUSD", "M15", "long", -2.0),
        _run("r3", "DST", "XAUUSD", "H1", "short", 3.0),
    ]
    matrix = build_matrix(runs, n_min=5)
    keys = {(c["strategy"], c["symbol"], c["timeframe"], c["direction"]) for c in matrix["cells"]}
    assert ("DST", "EURUSD", "M15", "long") in keys
    assert ("KST", "EURUSD", "M15", "long") in keys
    assert ("DST", "XAUUSD", "H1", "short") in keys


def test_best_only_highlighted_above_n_min():
    runs = [_run("r1", "DST", "EURUSD", "M15", "long", 5.0, closed=2)]
    matrix = build_matrix(runs, n_min=5)
    cell = matrix["cells"][0]
    assert cell["best"] is False
    assert "amostra" in cell["note"].lower() or cell["n"] < 5


def test_mixed_units_never_share_a_cell():
    runs = [
        _run("r1", "DST", "EURUSD", "M15", "long", 5.0, unit="R"),
        _run("r2", "KST", "EURUSD", "M15", "long", 100.0, unit="USD"),
    ]
    matrix = build_matrix(runs, n_min=1)
    units = {c["unit"] for c in matrix["cells"]}
    assert units == {"R", "USD"}
    for cell in matrix["cells"]:
        assert cell["best"] is False or cell["n"] >= 1


def test_matrix_exposes_sharpe_only_for_single_money_run_in_ok_state():
    ok = _run("r1", "DST", "EURUSD", "M15", "long", 5.0, unit="USD")
    ok["risk_stats"] = {"sharpe": 1.25, "sharpe_state": "ok"}
    degenerate = _run("r2", "KST", "EURUSD", "M15", "long", 4.0, unit="USD")
    degenerate["risk_stats"] = {"sharpe": 99.0, "sharpe_state": "degenerate_flat"}
    r_unit = _run("r3", "KST", "XAUUSD", "M15", "long", 4.0, unit="R")
    r_unit["risk_stats"] = {"sharpe": 88.0, "sharpe_state": "ok"}
    cells = build_matrix([ok, degenerate, r_unit], n_min=1)["cells"]
    assert cells[0]["sharpe"] == 1.25
    assert cells[1]["sharpe"] is None
    assert cells[2]["sharpe"] is None


def test_matrix_does_not_choose_arbitrary_sharpe_across_runs():
    first = _run("r1", "DST", "EURUSD", "M15", "long", 5.0, unit="USD")
    first["risk_stats"] = {"sharpe": 1.25, "sharpe_state": "ok"}
    second = _run("r2", "DST", "EURUSD", "M15", "long", 5.0, unit="USD")
    second["risk_stats"] = {"sharpe": 2.0, "sharpe_state": "ok"}
    cell = build_matrix([first, second], n_min=1)["cells"][0]
    assert cell["sharpe"] is None


def test_matrix_window_uses_data_snapshot_not_configuration_hash():
    first = _run("r1", "DST", "EURUSD", "M15", "long", 5.0, input_hash="rf-zero")
    first["data_snapshot"] = "same-bars"
    second = _run("r2", "KST", "EURUSD", "M15", "long", 4.0, input_hash="rf-shifted")
    second["data_snapshot"] = "same-bars"
    cells = build_matrix([first, second], n_min=1)["cells"]
    assert all(cell["mixed_window"] is False for cell in cells)