"""Helpers to build view-models for Signals tab."""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, List, Tuple

from utils.asset_classification import classify_symbol


def group_signals_by_asset_type(signals: List[Dict[str, Any]]) -> dict[str, list[Dict[str, Any]]]:
    grouped: dict[str, list[Dict[str, Any]]] = defaultdict(list)
    for s in signals or []:
        symbol = s.get('symbol', '')
        asset_type = classify_symbol(symbol)
        grouped[asset_type.label].append(s)
    return dict(grouped)


def consolidate_by_symbol(signals: List[Dict[str, Any]]) -> dict[str, list[Dict[str, Any]]]:
    grouped: dict[str, list[Dict[str, Any]]] = defaultdict(list)
    for s in signals or []:
        grouped[s.get('symbol', 'Unknown')].append(s)

    # keep stable ordering by timestamp desc (string timestamps already sortable)
    for sym, lst in grouped.items():
        lst.sort(key=lambda x: x.get('timestamp', ''), reverse=True)
    return dict(grouped)
