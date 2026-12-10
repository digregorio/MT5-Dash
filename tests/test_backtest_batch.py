"""F4: serialized batch with limits, cancellation, partial results."""
from __future__ import annotations

import pytest

from services.backtest_batch import run_matrix


def test_serial_execution_and_results():
    calls = []
    def runner(strategy, symbol, timeframe):
        calls.append((strategy, symbol, timeframe))
        return {"run_id": f"{strategy}-{symbol}-{timeframe}"}
    out = run_matrix(strategies=["DST", "KST"], symbols=["EURUSD"], timeframes=["M15", "H1"],
                     runner=runner, max_combinations=10)
    assert out["executed"] == 4
    assert len(out["results"]) == 4
    assert out["cancelled"] is False
    assert len(calls) == 4


def test_combination_limit_rejected():
    with pytest.raises(ValueError, match="exceeds limit"):
        run_matrix(strategies=["DST"] * 10, symbols=["A"] * 10, timeframes=["M15"],
                   runner=lambda *a: {}, max_combinations=5)


def test_cancellation_returns_partial_results():
    count = {"n": 0}
    def runner(strategy, symbol, timeframe):
        count["n"] += 1
        return {"run_id": str(count["n"])}
    out = run_matrix(strategies=["DST"], symbols=["A", "B", "C"], timeframes=["M15"],
                     runner=runner, max_combinations=10,
                     should_cancel=lambda: count["n"] >= 2)
    assert out["cancelled"] is True
    assert out["executed"] == 2
    assert len(out["results"]) == 2