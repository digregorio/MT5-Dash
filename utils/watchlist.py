"""Watchlist utilities (validation/cleanup)."""

from __future__ import annotations

from typing import List, Tuple

from utils.symbols import validate_symbol


def validate_watchlist(watchlist: List[str], available_symbols: List[str]) -> Tuple[List[str], List[str]]:
    """Return (valid_symbols, invalid_symbols) from an existing watchlist."""
    valid = []
    invalid = []

    for sym in watchlist or []:
        res = validate_symbol(sym, available_symbols)
        if res.ok:
            valid.append(res.normalized)
        else:
            invalid.append(res.normalized)

    # preserve unique while keeping order
    seen = set()
    valid_unique = []
    for s in valid:
        if s not in seen:
            valid_unique.append(s)
            seen.add(s)

    return valid_unique, invalid
