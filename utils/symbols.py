"""Symbol utilities (validation, normalization) for broker-compatible watchlists."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional


@dataclass(frozen=True)
class SymbolValidationResult:
    ok: bool
    normalized: str
    reason: str = ""


def normalize_symbol(symbol: str) -> str:
    return (symbol or "").strip().upper()


def validate_symbol(symbol: str, available_symbols: Iterable[str]) -> SymbolValidationResult:
    """Validate that a symbol exists in the broker/terminal symbol list.

    Rules:
    - symbol must be non-empty
    - must exist in available_symbols (case-insensitive)

    Returns normalized symbol (uppercased) and ok flag.
    """
    normalized = normalize_symbol(symbol)
    if not normalized:
        return SymbolValidationResult(False, normalized, "Symbol is empty")

    # Case-insensitive lookup
    available_upper = {s.upper() for s in (available_symbols or [])}
    if normalized not in available_upper:
        # Provide a helpful hint for common metal naming mismatch.
        hint = "" 
        if normalized in {"XAUUSD", "XAGUSD"}:
            hint = " (This broker may use GOLD / SILVER instead)"
        return SymbolValidationResult(False, normalized, f"Symbol '{normalized}' is not available from broker{hint}")

    return SymbolValidationResult(True, normalized, "")
