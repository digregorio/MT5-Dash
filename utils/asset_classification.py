"""Asset classification utilities.

Used for grouping watchlist, positions, and signals by high-level asset type.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AssetType:
    key: str
    label: str


ASSET_TYPES = [
    AssetType("forex", "Forex"),
    AssetType("crypto", "Crypto"),
    AssetType("metals", "Metals"),
    AssetType("indices", "Indices"),
    AssetType("stocks", "Stocks"),
    AssetType("other", "Other"),
]


def classify_symbol(symbol: str) -> AssetType:
    s = (symbol or "").upper()

    # Metals
    if s in {"GOLD", "XAUUSD", "XAUUSD." , "XAUUSD#", "XAUUSDm", "XAGUSD", "SILVER"}:
        return AssetType("metals", "Metals")

    # Crypto (common MT5 naming: BTCUSD, BTCUSD#, BTCUSDm, BTCUSD.
    crypto_prefixes = ("BTC", "ETH", "SOL", "XRP", "ADA", "DOGE", "LTC")
    if any(s.startswith(p) for p in crypto_prefixes):
        return AssetType("crypto", "Crypto")

    # Forex heuristic: 6 letters (e.g., EURUSD) and mostly alphabetic
    if len(s) == 6 and s.isalpha():
        return AssetType("forex", "Forex")

    # Indices heuristic
    if any(k in s for k in ("US30", "NAS", "SPX", "DAX", "FTSE", "DJI")):
        return AssetType("indices", "Indices")

    # Stocks heuristic
    if "." in s and s.split(".")[-1] in {"US", "DE", "UK"}:
        return AssetType("stocks", "Stocks")

    return AssetType("other", "Other")
