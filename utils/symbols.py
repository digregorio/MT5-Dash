"""Symbol utilities (validation, normalization) for broker-compatible watchlists."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional


@dataclass(frozen=True)
class SymbolValidationResult:
    ok: bool
    normalized: str  # The exact symbol name as it appears in broker
    reason: str = ""


def normalize_symbol(symbol: str) -> str:
    """Normalize symbol: strip whitespace only.
    
    NOTE: We DO NOT uppercase because MT5 symbol names are case-sensitive!
    For example: HK50Cash, US500Cash, BTCUsd are valid broker names.
    """
    return (symbol or "").strip()


def validate_symbol(symbol: str, available_symbols: Iterable[str]) -> SymbolValidationResult:
    """Validate that a symbol exists in the broker/terminal symbol list.

    Rules:
    - symbol must be non-empty
    - must exist in available_symbols (case-insensitive matching, but return exact broker name)

    Returns the EXACT broker symbol name (preserving case) and ok flag.
    """
    input_sym = (symbol or "").strip()
    if not input_sym:
        return SymbolValidationResult(False, input_sym, "Symbol is empty")

    # Build case-insensitive lookup: upper -> exact_name
    available_map = {s.upper(): s for s in (available_symbols or [])}
    
    # Look up by uppercase
    input_upper = input_sym.upper()
    if input_upper not in available_map:
        # Provide a helpful hint for common metal naming mismatch.
        hint = "" 
        if input_upper in {"XAUUSD", "XAGUSD"}:
            hint = " (This broker may use GOLD / SILVER instead)"
        return SymbolValidationResult(False, input_sym, f"Symbol '{input_sym}' is not available from broker{hint}")

    # Return the EXACT broker name (preserves case like HK50Cash)
    exact_name = available_map[input_upper]
    return SymbolValidationResult(True, exact_name, "")
