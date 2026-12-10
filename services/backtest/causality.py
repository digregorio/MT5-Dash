"""Causality gate (F2): signal at i must be identical with truncated/full history.

Runs OUTSIDE the API process (strategies import MT5 transitively). A strategy is
certified for backtest only when this gate proves causality on synthetic bars.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

import pandas as pd


def check_causality(strategy: Any, df: pd.DataFrame, *, indices: Optional[Iterable[int]] = None) -> Dict[str, Any]:
    """Compare check_entry at bar i on df[:i+1] vs full df.

    Returns ``{"causal": bool, "checked": int, "mismatches": [...], "reason": ...}``.
    A non-testable series is reported as not causal with ``reason=not_testable``.
    """
    if df is None or len(df) < 2:
        return {"causal": False, "checked": 0, "mismatches": [], "reason": "not_testable"}

    idx_list = list(indices) if indices is not None else list(range(1, len(df)))
    idx_list = [i for i in idx_list if 0 < i < len(df)]
    if not idx_list:
        return {"causal": False, "checked": 0, "mismatches": [], "reason": "not_testable"}

    # Fresh instance per evaluation so internal state cannot leak between runs.
    # The signature varies across strategies (df_entry/df_context/idx), so pass
    # the bar index by keyword to avoid positional misinterpretation.
    def _signal_at(i: int, truncated: bool):
        instance = type(strategy).__new__(type(strategy))
        instance.__dict__.update(getattr(strategy, "__dict__", {}))
        window = df.iloc[: i + 1].copy() if truncated else df.copy()
        if hasattr(instance, "prepare_data"):
            instance.prepare_data(window)
        if hasattr(instance, "check_entry"):
            try:
                return instance.check_entry(window, idx=i)
            except TypeError:
                # Some strategies accept the index positionally; retry.
                return instance.check_entry(window, i)
        return None

    mismatches: List[Dict[str, Any]] = []
    checked = 0
    for i in idx_list:
        try:
            full = _signal_at(i, truncated=False)
            trunc = _signal_at(i, truncated=True)
        except Exception as exc:  # noqa: BLE001
            mismatches.append({"index": i, "error": str(exc)})
            continue
        checked += 1
        if full != trunc:
            mismatches.append({"index": i, "full": full, "truncated": trunc})

    return {
        "causal": checked > 0 and not mismatches,
        "checked": checked,
        "mismatches": mismatches,
        "reason": "ok" if checked else "not_testable",
    }