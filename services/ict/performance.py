"""Per-symbol / per-setup performance over resolved ideas (freqtrade /performance analogue).

Pure functions over the same rows ``/api/ict/track-record`` reads (``ict_ideas``),
so numbers reconcile with the existing report by construction.
"""
from __future__ import annotations

from typing import Any, Callable

from services.ict import ideas as idea_lib
from services.ict.protections import _parse_ts


def _resolved(rows: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    outcome_key, r_key = ("outcome", "result_r") if kind == "m5" else ("limit_outcome", "limit_r")
    return [r for r in rows if r.get(outcome_key) in idea_lib.TRADE_STATES and r.get(r_key) is not None]


def _chrono(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    # Epoch-based order (same semantics as protections): correct even when the
    # store mixes naive server-time and aware ISO strings.
    return sorted(rows, key=lambda r: _parse_ts(r.get("resolved_at") or r.get("detected_at")))


def _win_streak(resolved_chrono: list[dict[str, Any]], kind: str) -> int:
    """Consecutive 'alvo' outcomes counting back from the most recent resolved idea."""
    outcome_key = "outcome" if kind == "m5" else "limit_outcome"
    streak = 0
    for row in reversed(resolved_chrono):
        if row.get(outcome_key) == "alvo":
            streak += 1
        else:
            break
    return streak


def group_stats(rows: list[dict[str, Any]], key_fn: Callable[[dict], Any], kind: str = "m5") -> list[dict[str, Any]]:
    """Group resolved ideas by ``key_fn``; per group: outcome_stats + last_outcome + win_streak.

    Sorted by expected R descending (n as tiebreak) — the dashboard's default order.
    """
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        label = key_fn(row)
        groups.setdefault(str(label) if label is not None else "unknown", []).append(row)
    outcome_key = "outcome" if kind == "m5" else "limit_outcome"
    out: list[dict[str, Any]] = []
    for label, group_rows in groups.items():
        resolved = _chrono(_resolved(group_rows, kind))
        stats = idea_lib.outcome_stats(group_rows, kind)
        if not stats["n"]:
            continue   # groups with zero resolved ideas are noise (parity with track-record's _stats_by)
        stats["label"] = label
        stats["last_outcome"] = resolved[-1].get(outcome_key) if resolved else None
        stats["win_streak"] = _win_streak(resolved, kind)
        out.append(stats)
    out.sort(key=lambda e: (-(e["exp_r"] if e["exp_r"] is not None else -99.0), -e["n"]))
    return out


def performance_report(rows: list[dict[str, Any]], kind: str = "m5") -> dict[str, list[dict[str, Any]]]:
    """The report: per symbol, per zone kind and per pool class."""
    return {
        "by_symbol": group_stats(rows, lambda r: r.get("canonical_symbol") or r.get("symbol"), kind),
        "by_zone_kind": group_stats(rows, lambda r: (r.get("features") or {}).get("zone_kind"), kind),
        "by_pool_class": group_stats(rows, lambda r: (r.get("features") or {}).get("pool_class"), kind),
    }
