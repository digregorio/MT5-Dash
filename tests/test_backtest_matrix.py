"""F3: derived adhesion matrix with same-window/unit comparability."""
from __future__ import annotations

from services.backtest_matrix import build_matrix


def _run(run_id, strategy, symbol, timeframe, direction, total_r, input_hash="h1",
         unit="R", closed=10, economics_basis=None):
    run = {
        "run_id": run_id, "strategy": strategy, "symbol": symbol,
        "timeframe": timeframe, "direction": direction, "unit": unit,
        "input_hash": input_hash,
        "canonical_stats": {
            "total_r": total_r, "total": total_r, "closed_trades": closed,
        },
        "ranking_key": f"{strategy}|{symbol}|{timeframe}|{direction}",
        "data_quality": {"coverage": 1.0},
        "created_at": "2026-01-01T00:00:00",
    }
    if economics_basis is not None:
        run["economics_basis"] = economics_basis
    return run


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
        _run("r2", "KST", "EURUSD", "M15", "long", 100.0, unit="USD", economics_basis="verified_metadata"),
    ]
    matrix = build_matrix(runs, n_min=1)
    units = {c["unit"] for c in matrix["cells"]}
    assert units == {"R", "USD"}
    for cell in matrix["cells"]:
        assert cell["best"] is False or cell["n"] >= 1


def test_matrix_exposes_sharpe_only_for_single_money_run_in_ok_state():
    ok = _run("r1", "DST", "EURUSD", "M15", "long", 5.0, unit="USD", economics_basis="verified_metadata")
    ok["risk_stats"] = {"sharpe": 1.25, "sharpe_state": "ok"}
    degenerate = _run("r2", "KST", "EURUSD", "M15", "long", 4.0, unit="USD", economics_basis="verified_metadata")
    degenerate["risk_stats"] = {"sharpe": 99.0, "sharpe_state": "degenerate_flat"}
    r_unit = _run("r3", "KST", "XAUUSD", "M15", "long", 4.0, unit="R")
    r_unit["risk_stats"] = {"sharpe": 88.0, "sharpe_state": "ok"}
    cells = build_matrix([ok, degenerate, r_unit], n_min=1)["cells"]
    assert cells[0]["sharpe"] == 1.25
    assert cells[1]["sharpe"] is None
    assert cells[2]["sharpe"] is None


def test_matrix_does_not_choose_arbitrary_sharpe_across_runs():
    first = _run("r1", "DST", "EURUSD", "M15", "long", 5.0, unit="USD", economics_basis="verified_metadata")
    first["risk_stats"] = {"sharpe": 1.25, "sharpe_state": "ok"}
    second = _run("r2", "DST", "EURUSD", "M15", "long", 5.0, unit="USD", economics_basis="verified_metadata")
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


def test_matrix_excludes_failed_blocked_and_legacy_money_but_keeps_r_runs():
    safe_r = _run("safe-r", "SAFE_R", "EURUSD", "M15", "long", 5.0)
    failed_r = _run("failed-r", "SAFE_R", "EURUSD", "M15", "long", 100.0)
    failed_r["status"] = "failed"
    safe_money = _run(
        "safe-money", "SAFE_USD", "EURUSD", "M15", "long", 7.0,
        unit="USD", economics_basis="verified_metadata",
    )
    legacy_money = _run(
        "legacy-money", "SAFE_USD", "EURUSD", "M15", "long", 200.0, unit="USD",
    )
    error_money = _run(
        "error-money", "ERROR", "EURUSD", "M15", "long", 300.0,
        unit="USD", economics_basis="verified_metadata",
    )
    error_money["error"] = "engine failed"
    blocked_money = _run(
        "blocked-money", "BLOCKED", "EURUSD", "M15", "long", 400.0,
        unit="USD", economics_basis="blocked",
    )
    explicit_legacy = _run(
        "explicit-legacy", "LEGACY", "EURUSD", "M15", "long", 500.0,
        unit="USD", economics_basis="legacy_unverified",
    )

    matrix = build_matrix([
        safe_r, failed_r, safe_money, legacy_money, error_money, blocked_money,
        explicit_legacy,
    ], n_min=5)
    cells = {(cell["strategy"], cell["unit"]): cell for cell in matrix["cells"]}

    assert set(cells) == {("SAFE_R", "R"), ("SAFE_USD", "USD")}
    assert cells["SAFE_R", "R"]["total_r"] == 5.0
    assert cells["SAFE_R", "R"]["n"] == 10
    assert cells["SAFE_USD", "USD"]["total"] == 7.0
    assert cells["SAFE_USD", "USD"]["n"] == 10
    assert matrix["exclusions"] == {
        "failed": 1, "error": 1, "blocked": 1, "legacy_unverified": 2,
    }


def test_matrix_best_is_never_contaminated():
    safe = _run(
        "safe", "SAFE", "EURUSD", "M15", "long", 5.0,
        unit="USD", economics_basis="verified_metadata",
    )
    failed = _run(
        "failed", "FAILED", "EURUSD", "M15", "long", 100.0,
        unit="USD", economics_basis="verified_metadata",
    )
    failed["status"] = "failed"
    error = _run(
        "error", "ERROR", "EURUSD", "M15", "long", 90.0,
        unit="USD", economics_basis="verified_metadata",
    )
    error["error"] = "boom"
    blocked = _run(
        "blocked", "BLOCKED", "EURUSD", "M15", "long", 80.0,
        unit="USD", economics_basis="blocked",
    )
    legacy = _run(
        "legacy", "LEGACY", "EURUSD", "M15", "long", 70.0, unit="USD",
    )
    explicit_legacy = _run(
        "explicit-legacy", "EXPLICIT_LEGACY", "EURUSD", "M15", "long", 60.0,
        unit="USD", economics_basis="legacy_unverified",
    )

    cells = build_matrix(
        [safe, failed, error, blocked, legacy, explicit_legacy], n_min=5,
    )["cells"]

    assert [(cell["strategy"], cell["total"], cell["best"]) for cell in cells] == [
        ("SAFE", 5.0, True),
    ]