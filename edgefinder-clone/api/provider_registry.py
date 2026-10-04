"""Canonical symbol → provider symbol mapping (PAGES_AUDIT G9).

The mapping is explicit and namespaced. A canonical symbol without a mapping for
the active provider must never fall back to a different instrument type
(DATA_SPEC.md §7 "no hidden fallback between incompatible instruments").

Two kinds of mapping exist, and the difference travels with the data:

* **direct** — the provider serves the instrument itself (``proxy_of == ""``).
* **proxy** — the provider does not serve the instrument on the active plan, so
  a *named, related* listed instrument stands in (``proxy_of`` explains which and
  how it relates). A proxy is never silent: the symbol, the relationship and —
  where the relation is inverted (bond prices vs. yields) — ``signal_inversion``
  are declared here, surfaced in the reading's ``source`` string and shown in the
  UI tooltip.

Every entry below was verified against the live provider on the current plan
(2026-09-13): a direct symbol that the plan rejects was replaced by a labeled
proxy rather than left as a symbol that can only ever fail.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SymbolMapping:
    symbol: str
    provider: str
    provider_symbol: str
    instrument_type: str
    note: str = ""
    # Non-empty when the provider instrument is a stand-in, not the instrument
    # itself. The text names the relationship; it is displayed to the user.
    proxy_of: str = ""
    # True when the proxy moves *opposite* to the instrument (bond price vs.
    # yield). Consumers of a directional reading must flip the sign.
    signal_inversion: bool = False

    @property
    def is_proxy(self) -> bool:
        return bool(self.proxy_of)

    def provenance(self) -> str:
        """One-line, user-facing description of what actually priced this reading."""
        if not self.is_proxy:
            return f"{self.provider_symbol} ({self.instrument_type})"
        suffix = " — sign inverted: the proxy moves opposite to this instrument" if self.signal_inversion else ""
        return f"proxy {self.provider_symbol} for {self.proxy_of}{suffix}"


# Twelve Data symbol mapping for the full curated catalog. XAUUSD leads the
# integration as the product's leading asset; the rest of the catalog follows so
# that every tab can show the same assets with real, persisted price history.
_TWELVEDATA_MAPPINGS: tuple[SymbolMapping, ...] = (
    # -- metals ---------------------------------------------------------------
    SymbolMapping("XAUUSD", "twelvedata", "XAU/USD", "spot",
                  "Leading asset. Gold spot against USD; instrument_type=spot, not a broker CFD."),
    SymbolMapping("XAGUSD", "twelvedata", "SLV", "etf",
                  "Silver spot is not served on the active plan (XAU/USD is, XAG/USD is not); the "
                  "silver bullion ETF stands in.",
                  proxy_of="silver spot (SLV holds physical silver bullion)"),
    # -- FX -------------------------------------------------------------------
    SymbolMapping("EURUSD", "twelvedata", "EUR/USD", "spot", "FX major."),
    SymbolMapping("GBPUSD", "twelvedata", "GBP/USD", "spot", "FX major."),
    SymbolMapping("USDJPY", "twelvedata", "USD/JPY", "spot", "FX major."),
    SymbolMapping("AUDUSD", "twelvedata", "AUD/USD", "spot", "FX major."),
    SymbolMapping("USDCAD", "twelvedata", "USD/CAD", "spot", "FX major."),
    SymbolMapping("USDCHF", "twelvedata", "USD/CHF", "spot", "FX major."),
    SymbolMapping("NZDUSD", "twelvedata", "NZD/USD", "spot", "FX major."),
    SymbolMapping("EURGBP", "twelvedata", "EUR/GBP", "spot", "FX cross."),
    # -- reference FX crosses / regional indices -----------------------------
    SymbolMapping("AUDNZD", "twelvedata", "AUD/NZD", "spot", "FX cross."),
    SymbolMapping("AUDCAD", "twelvedata", "AUD/CAD", "spot", "FX cross."),
    SymbolMapping("AUDCHF", "twelvedata", "AUD/CHF", "spot", "FX cross."),
    SymbolMapping("AUDJPY", "twelvedata", "AUD/JPY", "spot", "FX cross."),
    SymbolMapping("EURAUD", "twelvedata", "EUR/AUD", "spot", "FX cross."),
    SymbolMapping("EURCAD", "twelvedata", "EUR/CAD", "spot", "FX cross."),
    SymbolMapping("EURCHF", "twelvedata", "EUR/CHF", "spot", "FX cross."),
    SymbolMapping("EURJPY", "twelvedata", "EUR/JPY", "spot", "FX cross."),
    SymbolMapping("EURNZD", "twelvedata", "EUR/NZD", "spot", "FX cross."),
    SymbolMapping("GBPAUD", "twelvedata", "GBP/AUD", "spot", "FX cross."),
    SymbolMapping("GBPCAD", "twelvedata", "GBP/CAD", "spot", "FX cross."),
    SymbolMapping("GBPCHF", "twelvedata", "GBP/CHF", "spot", "FX cross."),
    SymbolMapping("GBPJPY", "twelvedata", "GBP/JPY", "spot", "FX cross."),
    SymbolMapping("GBPNZD", "twelvedata", "GBP/NZD", "spot", "FX cross."),
    SymbolMapping("CADCHF", "twelvedata", "CAD/CHF", "spot", "FX cross."),
    SymbolMapping("CADJPY", "twelvedata", "CAD/JPY", "spot", "FX cross."),
    SymbolMapping("CHFJPY", "twelvedata", "CHF/JPY", "spot", "FX cross."),
    SymbolMapping("NZDCAD", "twelvedata", "NZD/CAD", "spot", "FX cross."),
    SymbolMapping("NZDCHF", "twelvedata", "NZD/CHF", "spot", "FX cross."),
    SymbolMapping("NZDJPY", "twelvedata", "NZD/JPY", "spot", "FX cross."),
    SymbolMapping("USDZAR", "twelvedata", "USD/ZAR", "spot", "FX cross."),
    SymbolMapping("PLATINUM", "twelvedata", "PPLT", "etf", "Platinum spot is not served on the active plan.", proxy_of="platinum spot (PPLT tracks physical platinum)"),
    SymbolMapping("RUSSELL", "twelvedata", "IWM", "etf", "Russell 2000 is not served on the active plan.", proxy_of="Russell 2000 (IWM tracks the index)"),
    SymbolMapping("CHINA50", "twelvedata", "MCHI", "etf", "China A50 is not served on the active plan.", proxy_of="China equities (MCHI is not the A50 index)"),
    SymbolMapping("AU200", "twelvedata", "EWA", "etf", "ASX 200 is not served on the active plan.", proxy_of="Australian equities (EWA is not the ASX 200 index)"),
    SymbolMapping("NZX50", "twelvedata", "ENZL", "etf", "NZX 50 is not served on the active plan.", proxy_of="New Zealand equities (ENZL is not the NZX 50 index)"),
    SymbolMapping("CH20", "twelvedata", "EWL", "etf", "Swiss Market Index is not served on the active plan.", proxy_of="Swiss equities (EWL is not the SMI index)"),
    # -- crypto ---------------------------------------------------------------
    SymbolMapping("BTCUSD", "twelvedata", "BTC/USD", "crypto", "Bitcoin spot against USD (exchange aggregated)."),
    SymbolMapping("ETHUSD", "twelvedata", "ETH/USD", "crypto", "Ether spot against USD (exchange aggregated)."),
    SymbolMapping("SOLUSD", "twelvedata", "SOL/USD", "crypto", "Solana spot against USD (exchange aggregated)."),
    # -- equities -------------------------------------------------------------
    SymbolMapping("AAPL", "twelvedata", "AAPL", "equity", "US listed common stock."),
    SymbolMapping("MSFT", "twelvedata", "MSFT", "equity", "US listed common stock."),
    SymbolMapping("NVDA", "twelvedata", "NVDA", "equity", "US listed common stock."),
    SymbolMapping("TSLA", "twelvedata", "TSLA", "equity", "US listed common stock."),
    SymbolMapping("AMZN", "twelvedata", "AMZN", "equity", "US listed common stock."),
    SymbolMapping("META", "twelvedata", "META", "equity", "US listed common stock."),
    # -- ETFs -----------------------------------------------------------------
    SymbolMapping("SPY", "twelvedata", "SPY", "etf", "S&P 500 ETF."),
    SymbolMapping("QQQ", "twelvedata", "QQQ", "etf", "Nasdaq-100 ETF."),
    SymbolMapping("GLD", "twelvedata", "GLD", "etf", "Gold bullion ETF."),
    SymbolMapping("TLT", "twelvedata", "TLT", "etf", "20+ year Treasury ETF."),
    # -- commodities (provider gated on this plan → named ETF proxy) ----------
    SymbolMapping("USOIL", "twelvedata", "USO", "etf",
                  "WTI is not served on the active plan; the crude-oil ETF is a directional stand-in.",
                  proxy_of="WTI crude (USO tracks WTI futures; subject to roll cost)"),
    SymbolMapping("UKOIL", "twelvedata", "BNO", "etf",
                  "Brent is not served on the active plan; the Brent crude-oil ETF is a directional stand-in.",
                  proxy_of="Brent crude (BNO tracks Brent futures; subject to roll cost)"),
    SymbolMapping("NATGAS", "twelvedata", "UNG", "etf",
                  "Henry Hub gas is not served on the active plan.",
                  proxy_of="natural gas (UNG tracks front-month futures; subject to roll cost)"),
    SymbolMapping("COPPER", "twelvedata", "CPER", "etf",
                  "Copper futures are not served on the active plan.",
                  proxy_of="copper futures (CPER tracks copper futures)"),
    SymbolMapping("WHEAT", "twelvedata", "WEAT", "etf",
                  "CBOT wheat is not served on the active plan.",
                  proxy_of="wheat futures (WEAT tracks CBOT wheat)"),
    SymbolMapping("CORN", "twelvedata", "CORN", "etf",
                  "CBOT corn is not served on the active plan.",
                  proxy_of="corn futures (CORN tracks CBOT corn)"),
    # -- indices (provider gated on this plan → named ETF proxy) --------------
    SymbolMapping("US30", "twelvedata", "DIA", "etf",
                  "The Dow index is not served on the active plan.",
                  proxy_of="Dow Jones Industrial Average (DIA tracks the index)"),
    SymbolMapping("US500", "twelvedata", "SPY", "etf",
                  "The S&P 500 index is not served on the active plan.",
                  proxy_of="S&P 500 (SPY tracks the index)"),
    SymbolMapping("NAS100", "twelvedata", "QQQ", "etf",
                  "The Nasdaq-100 index is not served on the active plan.",
                  proxy_of="Nasdaq-100 (QQQ tracks the index)"),
    SymbolMapping("GER40", "twelvedata", "EWG", "etf",
                  "The DAX index is not served on the active plan.",
                  proxy_of="DAX 40 exposure (EWG is a Germany equity ETF, not the index itself)"),
    SymbolMapping("UK100", "twelvedata", "EWU", "etf",
                  "The FTSE 100 index is not served on the active plan.",
                  proxy_of="FTSE 100 exposure (EWU is a UK equity ETF, not the index itself)"),
    SymbolMapping("JPN225", "twelvedata", "EWJ", "etf",
                  "The Nikkei 225 index is not served on the active plan.",
                  proxy_of="Nikkei 225 exposure (EWJ is a Japan equity ETF, not the index itself)"),
    SymbolMapping("VIX", "twelvedata", "VIXY", "etf",
                  "The VIX index is not served on the active plan; the ETF holds VIX futures and decays.",
                  proxy_of="VIX short-term futures (VIXY tracks the futures curve, not the spot index)"),
    # -- rates (provider gated; bond-price proxy moves opposite to the yield) --
    SymbolMapping("US10Y", "twelvedata", "TLT", "etf",
                  "The 10-year yield is not served on the active plan; a long-duration bond ETF stands in.",
                  proxy_of="10-year Treasury yield (TLT price falls when the yield rises)",
                  signal_inversion=True),
    SymbolMapping("US02Y", "twelvedata", "SHY", "etf",
                  "The 2-year yield is not served on the active plan; a short-duration bond ETF stands in.",
                  proxy_of="2-year Treasury yield (SHY price falls when the yield rises)",
                  signal_inversion=True),
    SymbolMapping("DXY", "twelvedata", "UUP", "etf",
                  "The dollar index is not served on the active plan.",
                  proxy_of="US Dollar Index (UUP tracks the index)"),
)

_MAPPINGS: dict[str, SymbolMapping] = {
    (mapping.provider, mapping.symbol): mapping for mapping in _TWELVEDATA_MAPPINGS
}

# Symbols the active plan will not serve directly, kept explicit so the app can
# say *why* a proxy is being used instead of implying the index itself was priced.
PROXIED_SYMBOLS: frozenset[str] = frozenset(
    mapping.symbol for mapping in _TWELVEDATA_MAPPINGS if mapping.is_proxy
)


def mapping_for(symbol: str, provider: str) -> SymbolMapping | None:
    """Return the explicit mapping or None; callers must not improvise symbols."""
    return _MAPPINGS.get((provider, symbol.strip().upper()))


def mapped_symbols(provider: str) -> set[str]:
    return {mapping.symbol for mapping in _MAPPINGS.values() if mapping.provider == provider}


def signal_inversion_for(symbol: str, provider: str) -> bool:
    """True when the mapped provider instrument moves opposite to the symbol."""
    mapping = mapping_for(symbol, provider)
    return bool(mapping and mapping.signal_inversion)
