"""F3: derived adhesion matrix from the indexed backtest runs (ADR-4).

Pure derivation on read — no persisted aggregate. Cells only compare runs of
the same window/snapshot and same unit. "Best" requires n >= N_min.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, Iterable, List, Optional


def _exclusion_reason(run: Dict[str, Any]) -> Optional[str]:
    if run.get("status") == "failed":
        return "failed"
    if run.get("error"):
        return "error"
    economics_basis = run.get("economics_basis")
    if economics_basis == "blocked":
        return "blocked"
    unit = str(run.get("unit") or "R")
    if economics_basis == "legacy_unverified" or (unit != "R" and not economics_basis):
        return "legacy_unverified"
    return None


def build_matrix(runs: Iterable[Dict[str, Any]], *, n_min: int = 10) -> Dict[str, Any]:
    """Build cells keyed by (strategy, symbol, timeframe, direction).

    Each cell aggregates runs of that key, reports n, unit, window and quality,
    and flags ``best`` only when the sample is large enough.
    """
    groups: Dict[tuple, List[Dict[str, Any]]] = defaultdict(list)
    exclusions: Dict[str, int] = defaultdict(int)
    for run in runs:
        reason = _exclusion_reason(run)
        if reason is not None:
            exclusions[reason] += 1
            continue
        key = (
            str(run.get("strategy") or ""),
            str(run.get("symbol") or ""),
            str(run.get("timeframe") or ""),
            str(run.get("direction") or ""),
        )
        groups[key].append(run)

    cells: List[Dict[str, Any]] = []
    for (strategy, symbol, timeframe, direction), items in groups.items():
        units = {str(r.get("unit") or "R") for r in items}
        # Never mix R and money in one cell (criterion 16).
        for unit in units:
            subset = [r for r in items if str(r.get("unit") or "R") == unit]
            stats_key = "total_r" if unit == "R" else "total"
            total = sum(float((r.get("canonical_stats") or {}).get(stats_key) or 0.0) for r in subset)
            n = sum(int((r.get("canonical_stats") or {}).get("closed_trades") or 0) for r in subset)
            snapshots = {r.get("data_snapshot") or r.get("input_hash") for r in subset}
            risk_stats = subset[0].get("risk_stats") or {}
            sharpe = None
            # A cell cannot choose an arbitrary run's Sharpe. Only a single
            # money-denominated run has an unambiguous S6 value to expose.
            if len(subset) == 1 and unit != "R" and risk_stats.get("sharpe_state") == "ok":
                sharpe = risk_stats.get("sharpe")
            cell = {
                "strategy": strategy, "symbol": symbol, "timeframe": timeframe,
                "direction": direction, "unit": unit, "n": n,
                "total_r": total if unit == "R" else None,
                "total": total,
                # Only compare runs of the same window/snapshot (§5.8).
                "input_hash": next(iter(snapshots)) if len(snapshots) == 1 else None,
                "mixed_window": len(snapshots) > 1,
                "quality": (subset[0].get("data_quality") or {}).get("coverage"),
                # Only S6 ``ok`` may surface in ranking/matrix.
                "sharpe": sharpe,
                "best": False,
                "note": "" if n >= n_min else "amostra insuficiente",
            }
            cells.append(cell)

    # Highlight best per (symbol, timeframe, direction, unit) with enough n.
    by_group: Dict[tuple, List[Dict[str, Any]]] = defaultdict(list)
    for cell in cells:
        by_group[(cell["symbol"], cell["timeframe"], cell["direction"], cell["unit"])].append(cell)
    for group in by_group.values():
        # Only same-window cells with enough trades may be highlighted.
        eligible = [c for c in group if c["n"] >= n_min and not c["mixed_window"]]
        if eligible:
            best = max(eligible, key=lambda c: c["total"])
            best["best"] = True

    return {"cells": cells, "n_min": n_min, "exclusions": dict(exclusions)}