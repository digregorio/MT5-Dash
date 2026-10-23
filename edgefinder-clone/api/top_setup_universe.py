"""The Top Setups reference universe — the 54 rows the reference page prints.

The catalog (``api/catalog.py``, 66 instruments) is the app's whole universe and
its count is a public API contract. This module is the *table's* universe: the
exact rows of ``pages/Top Setups.html`` (frozen in
``fixtures/contracts/v1/top_setups_reference.json``), which differ from the
catalog in three ways — see ``docs/TOP_SETUPS_DIVERGENCE_PLAN.md`` (Fase 1):

1. **Seven currency-index rows** (EURO, JP-YEN, GB-POUND, CH-FRANC, CA-DOLLAR,
   NZ-DOLLAR, AU-DOLLAR) exist only here. They are not traded instruments but
   the *per-currency macro backbone* of the reference's own arithmetic (rule
   R1: an FX pair's macro cell is the base currency's mark minus the quote's),
   so the table needs them as first-class rows. The eighth index, US-DOLLAR,
   is the catalog's ``DXY`` under the reference's display name.
2. **Reference display names**: the page prints GOLD, SILVER, DOW, SPX500 …
   while the catalog's canonical symbols are XAUUSD, XAGUSD, US30, US500 …
   ``symbol`` stays canonical everywhere (APIs, deep links); ``display_name``
   is what the Top Setups table shows.
3. **Nineteen catalog instruments are not on this page** (UKOIL, WHEAT, CORN,
   VIX, US02Y, SOLUSD, the six equities, the four ETFs, AU200, NZX50, CH20).
   They remain in every other view; the table shows the reference's rows only.

Every row record is shaped like a catalog ``asset()`` record (plus
``display_name`` / ``reference_category``), so downstream code can treat the
two kinds identically.
"""
from __future__ import annotations

from typing import Any

from api.aliases import aliases_for
from api.catalog import ASSETS

# Canonical catalog symbol -> the name the reference table prints.
REFERENCE_DISPLAY_NAMES: dict[str, str] = {
    "XAUUSD": "GOLD",
    "XAGUSD": "SILVER",
    "BTCUSD": "BITCOIN",
    "ETHUSD": "ETHEREUM",
    "US30": "DOW",
    "US500": "SPX500",
    "NAS100": "NASDAQ",
    "GER40": "DAX",
    "JPN225": "NIKKEI",
    "US10Y": "US10T",
    "DXY": "US-DOLLAR",
}

# Display name -> the currency whose economy the row reads (its own release
# marks form that currency's backbone column — rule R1). US-DOLLAR is DXY.
CURRENCY_INDEXES: dict[str, str] = {
    "US-DOLLAR": "USD",
    "EURO": "EUR",
    "JP-YEN": "JPY",
    "GB-POUND": "GBP",
    "CH-FRANC": "CHF",
    "CA-DOLLAR": "CAD",
    "NZ-DOLLAR": "NZD",
    "AU-DOLLAR": "AUD",
}

# The seven synthetic rows (US-DOLLAR is the catalog's DXY).
_SYNTHETIC_CURRENCY_INDEXES: tuple[str, ...] = (
    "EURO", "JP-YEN", "GB-POUND", "CH-FRANC", "CA-DOLLAR", "NZ-DOLLAR", "AU-DOLLAR",
)

_REFERENCE_CATEGORY_BY_CLASS = {
    "forex": "FX",
    "commodities": "Commodity",
    "indices": "Index",
    "rates": "Rate",
    "crypto": "Crypto",
    "currency_index": "Currency Index",
}


def display_name(asset: dict[str, Any]) -> str:
    """The name this row prints on the reference table."""
    return str(asset.get("display_name") or REFERENCE_DISPLAY_NAMES.get(asset["symbol"], asset["symbol"]))


def reference_category(asset: dict[str, Any]) -> str:
    """The Category filter's bucket for this row (the reference's own grouping)."""
    symbol = str(asset["symbol"]).upper()
    if symbol == "DXY" or asset.get("asset_class") == "currency_index":
        return "Currency Index"
    return _REFERENCE_CATEGORY_BY_CLASS.get(str(asset.get("asset_class")), "Other")


def _currency_index_record(display: str) -> dict[str, Any]:
    """One synthetic currency-index row (EURO … AU-DOLLAR), catalog-shaped."""
    currency = CURRENCY_INDEXES[display]
    return {
        "id": f"instrument:{display.lower()}:development",
        "symbol": display,
        "name": f"{currency} currency index",
        "asset_class": "currency_index",
        "subclass": "currency_index",
        "sector": "currency_index",
        "instrument_type": "reference",
        "currency": currency,
        "base_currency": currency,
        "quote_currency": None,
        "provider_symbols": {"market_data": f"development:{display}"},
        "provider_symbol": None,
        "aliases": list(aliases_for(display)[1:]),
        "coverage": ["macro", "positioning"],
        "optional_modules": ["seasonality"],
    }


def top_setup_universe() -> list[dict[str, Any]]:
    """The 54 ranking rows, catalog-shaped, in a deterministic order.

    ``display_name`` / ``reference_category`` travel with each record so the
    table renders the reference's own labels without a second lookup table.
    """
    rows: list[dict[str, Any]] = []
    for asset in ASSETS:
        symbol = str(asset["symbol"]).upper()
        is_currency_index = symbol == "DXY"
        is_on_page = (
            is_currency_index
            or asset.get("asset_class") == "forex"
            or symbol in {"USOIL", "NATGAS", "COPPER", "PLATINUM", "XAUUSD", "XAGUSD",
                          "UK100", "GER40", "JPN225", "US30", "US500", "NAS100",
                          "RUSSELL", "CHINA50", "US10Y", "BTCUSD", "ETHUSD"}
        )
        if not is_on_page:
            continue
        rows.append({**asset, "display_name": REFERENCE_DISPLAY_NAMES.get(symbol, symbol)})
    for display in _SYNTHETIC_CURRENCY_INDEXES:
        record = _currency_index_record(display)
        rows.append({**record, "display_name": display})
    for row in rows:
        row.setdefault("display_name", row["symbol"])
        row["reference_category"] = reference_category(row)
    rows.sort(key=lambda row: str(row["symbol"]))
    return rows
