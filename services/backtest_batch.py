"""F4: serialized backtest batch runner with limits and partial results.

MT5's copy_rates_range is process-global and there is no single-flight, so the
batch is strictly serial. Async execution belongs to a future job manager.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, Iterable, List, Optional


def run_matrix(*, strategies: List[str], symbols: List[str], timeframes: List[str],
               runner: Callable[[str, str, str], Dict[str, Any]],
               max_combinations: int = 50,
               should_cancel: Optional[Callable[[], bool]] = None) -> Dict[str, Any]:
    """Run strategy×symbol×timeframe serially with a combination cap.

    Returns results (possibly partial when cancelled) and the count of
    combinations actually executed.
    """
    combinations = [(s, sym, tf) for s in strategies for sym in symbols for tf in timeframes]
    if len(combinations) > max_combinations:
        raise ValueError(f"batch exceeds limit of {max_combinations} combinations")

    results: List[Dict[str, Any]] = []
    executed = 0
    cancelled = False
    for strategy, symbol, timeframe in combinations:
        if should_cancel and should_cancel():
            cancelled = True
            break
        results.append(runner(strategy, symbol, timeframe))
        executed += 1

    return {"results": results, "executed": executed,
            "total": len(combinations), "cancelled": cancelled}