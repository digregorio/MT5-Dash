"""One instrument, many names — the project's single alias table.

Why this exists: the same market is called ``US30``, ``DOW``, ``DJI``, ``DJIA``,
``Dow Jones`` or ``YM`` depending on the platform, and ``NAS100`` is also
``NASDAQ``, ``US100``, ``NDX``, ``NQ``. A name that does not resolve looks
*exactly* like a broken data source, so data missing because of a naming
mismatch is indistinguishable from a real outage. Resolution is therefore made
explicit, testable and central instead of being improvised at each call site.

Three tables, three different jobs:

``CATALOG_ALIASES``
    Every name that means the catalog instrument **itself**. Includes the names
    the EdgeFinder reference pages use (verified against the frozen snapshots in
    ``pages/``) and the names common platforms and brokers use.

``REFERENCE_ONLY``
    Names the reference pages use for instruments this catalog does not carry.
    Recorded so a miss reads as "deliberately out of scope", never as "unknown
    name" — the distinction that makes a gap diagnosable.

``DISTINCT_INSTRUMENTS``
    Near-misses that must **never** be aliased. COMEX gold futures (``GC``) are
    not spot gold (``XAUUSD``): merging them would put the wrong price behind the
    right label. The same goes for the ETF stand-ins the price provider needs
    (``SPY`` for the S&P 500, ``USO`` for WTI) — a fund is not an index.

Usage::

    from api.aliases import resolve
    resolve("Dow Jones")   # 'US30'
    resolve("us-30")       # 'US30'
    resolve("nasdaq")      # 'NAS100'
    resolve("GC")          # None — a distinct instrument, not an alias

``normalize`` strips case, spaces and separators, then a documented short list of
broker suffixes is tried in order; a suffix is only accepted when what remains
resolves, so an unknown name can never be silently rewritten into a known one.
"""
from __future__ import annotations

from dataclasses import dataclass

# Canonical symbol -> every name that means that instrument.
CATALOG_ALIASES: dict[str, tuple[str, ...]] = {
    # -- metals ---------------------------------------------------------------
    "XAUUSD": (
        "GOLD", "GOLD SPOT", "GOLDSPOT", "GOLD CASH", "GOLD/USD", "GOLDUSD",
        "XAU/USD", "XAU", "OZ GOLD", "OURO",
    ),
    "XAGUSD": (
        "SILVER", "SILVER SPOT", "SILVERSPOT", "SILVER/USD", "SILVERUSD",
        "XAG/USD", "XAG", "PRATA",
    ),
    # -- FX -------------------------------------------------------------------
    "EURUSD": ("EURO", "EUR/USD", "EURO FX", "EUR", "FIBER", "EURODOLLAR"),
    "GBPUSD": ("GB-POUND", "GBP/USD", "CABLE", "STERLING", "POUND", "GBP"),
    "USDJPY": ("JP-YEN", "USD/JPY", "JPY", "YEN", "DOLLAR-YEN", "DOLLARYEN"),
    "AUDUSD": ("AU-DOLLAR", "AUD/USD", "AUSSIE", "AUD"),
    "USDCAD": ("CA-DOLLAR", "USD/CAD", "LOONIE", "CAD"),
    "USDCHF": ("CH-FRANC", "USD/CHF", "SWISSIE", "SWISS FRANC", "CHF"),
    "NZDUSD": ("NZ-DOLLAR", "NZD/USD", "KIWI", "NZD"),
    "EURGBP": ("EUR/GBP", "EURO-STERLING", "EUROSTERLING"),
    # -- crypto ---------------------------------------------------------------
    "BTCUSD": ("BITCOIN", "BITCOIN USD", "BTC/USD", "BTC", "XBTUSD", "XBT"),
    "ETHUSD": ("ETHEREUM", "ETHEREUM USD", "ETH/USD", "ETH", "ETHER"),
    "SOLUSD": ("SOLANA", "SOL/USD", "SOL"),
    # -- equities -------------------------------------------------------------
    "AAPL": ("APPLE", "APPLE INC", "AAPL.US"),
    "MSFT": ("MICROSOFT", "MICROSOFT CORP", "MSFT.US"),
    "NVDA": ("NVIDIA", "NVIDIA CORP", "NVDA.US"),
    "TSLA": ("TESLA", "TESLA INC", "TSLA.US"),
    "AMZN": ("AMAZON", "AMAZON.COM", "AMZN.US"),
    "META": ("FACEBOOK", "FB", "META PLATFORMS", "METAPLATFORMS", "META.US"),
    # -- ETFs (each is its own instrument, and three of them also price an index)
    "SPY": ("SPDR S&P 500", "SPDR SP 500", "SP500 ETF", "SPY.US"),
    "QQQ": ("INVESCO QQQ", "QQQ TRUST", "NASDAQ 100 ETF", "QQQ.US"),
    "GLD": ("SPDR GOLD SHARES", "GOLD SHARES", "GOLD ETF", "GLD.US"),
    "TLT": ("ISHARES 20+ YEAR TREASURY", "20+ YEAR TREASURY ETF", "TLT.US"),
    # -- indices --------------------------------------------------------------
    "US30": (
        "DOW", "DOW JONES", "DOWJONES", "DJI", "DJIA", "DOW30",
        "DOW JONES INDUSTRIAL AVERAGE", "DOW JONES INDUSTRIAL AVG",
        "US30CASH", "WS30", "USA30",
    ),
    "US500": (
        "SPX500", "SPX", "SP500", "S&P 500", "S&P500", "US500CASH", "USA500",
        "GSPC", "INX", "SPX500USD",
    ),
    "NAS100": (
        "NASDAQ", "NASDAQ 100", "NASDAQ100", "NASDAQ-100", "NDX", "NDX100",
        "US100", "USTEC", "NAS100USD", "USA100",
    ),
    "GER40": ("DAX", "DAX40", "DE40", "GER30", "GERMANY40", "GER40CASH"),
    "UK100": ("FTSE", "FTSE 100", "FTSE100", "UK100CASH", "UK100GBP"),
    "JPN225": ("NIKKEI", "NIKKEI 225", "NIKKEI225", "JP225", "N225", "JAPAN225"),
    "VIX": ("VIX INDEX", "VIXINDEX", "CBOE VIX", "CBOEVIX", "VOLATILITY INDEX"),
    # -- rates ----------------------------------------------------------------
    "US10Y": ("US10T", "UST10Y", "UST10", "TNX", "10Y", "US10YYIELD", "10-YEAR YIELD"),
    "US02Y": ("UST2Y", "UST02", "2Y", "US2Y", "US02YYIELD", "2-YEAR YIELD"),
    "DXY": (
        "US-DOLLAR", "DOLLAR INDEX", "DOLLARINDEX", "USDX", "USDOLLARINDEX",
        "US DOLLAR INDEX", "DXY INDEX",
    ),
    # -- commodities ----------------------------------------------------------
    "USOIL": ("WTI", "WTI/USD", "WTIUSD", "CRUDE", "CRUDE OIL", "WEST TEXAS", "OIL"),
    "UKOIL": ("BRENT", "BRENT OIL", "BRENTOIL", "BRN/USD", "XBRUSD", "BRENT CRUDE"),
    "NATGAS": ("NATURAL GAS", "NATURALGAS", "NGAS", "NG/USD", "XNGUSD", "HENRY HUB"),
    "COPPER": ("XCU/USD", "XCUUSD", "COPPER #1", "DR COPPER"),
    "WHEAT": ("WHEAT SRW", "WHEATSRW", "WHEATUSD", "WHEAT/USD"),
    "CORN": ("CORN USD", "CORNUSD", "CORN/USD"),
    # -- reference Top Setups crosses and regional indices -------------------
    "AUDNZD": (), "AUDCAD": (), "AUDCHF": (), "AUDJPY": (),
    "EURAUD": (), "EURCAD": (), "EURCHF": (), "EURJPY": (), "EURNZD": (),
    "GBPAUD": (), "GBPCAD": (), "GBPCHF": (), "GBPJPY": (), "GBPNZD": (),
    "CADCHF": (), "CADJPY": (), "CHFJPY": (), "NZDCAD": (), "NZDCHF": (),
    "NZDJPY": (), "USDZAR": (),
    "PLATINUM": ("XPTUSD",), "RUSSELL": ("US2000", "RTY"),
    "CHINA50": ("CN50", "XIN9"), "AU200": ("ASX200",),
    "NZX50": (), "CH20": ("SMI",),
}

# Names recognized by the reference that are not instruments in the catalog.
# Keep this empty for the current snapshot: all reference Top Setups symbols are
# now first-class catalog instruments; future out-of-scope names belong here.
REFERENCE_ONLY: dict[str, str] = {}

# Every instrument name read out of the frozen reference snapshots in pages/
# (the Top Setups scanner lists 54; AU200 / NZX50 / CH20 appear in the heatmap
# and index pages). Recorded here so the coverage check is hermetic and does not
# depend on the git-ignored pages/ directory at test time.
REFERENCE_PAGE_NAMES: tuple[str, ...] = (
    # pinned to catalog instruments
    "GOLD", "SILVER", "USOIL", "NATGAS", "COPPER",
    "EURO", "GB-POUND", "JP-YEN", "AU-DOLLAR", "CA-DOLLAR", "CH-FRANC",
    "NZ-DOLLAR", "US-DOLLAR", "EURUSD", "GBPUSD", "USDJPY", "AUDUSD",
    "USDCAD", "USDCHF", "NZDUSD", "EURGBP",
    "DOW", "NASDAQ", "SPX500", "NIKKEI", "DAX", "UK100", "US10T",
    "BITCOIN", "ETHEREUM",
    # known, deliberately out of the curated catalog
    "AUDNZD", "AUDCAD", "AUDCHF", "AUDJPY", "EURAUD", "EURCAD", "EURCHF",
    "EURJPY", "EURNZD", "GBPAUD", "GBPCAD", "GBPCHF", "GBPJPY", "GBPNZD",
    "CADCHF", "CADJPY", "CHFJPY", "NZDCAD", "NZDCHF", "NZDJPY", "USDZAR",
    "PLATINUM", "RUSSELL", "CHINA50", "AU200", "NZX50", "CH20",
)

# Tickers that sit close enough to a catalog instrument to be confused with it,
# and must never be aliased. Each entry says why.
DISTINCT_INSTRUMENTS: dict[str, str] = {
    "GC": "COMEX gold futures — a dated contract with a basis; not XAUUSD spot",
    "SI": "COMEX silver futures — not XAGUSD spot",
    "HG": "COMEX copper futures — not the copper spot pricing",
    "PL": "NYMEX platinum futures — not the platinum spot the reference lists",
    "CL": "NYMEX WTI futures — not the WTI spot pricing behind USOIL",
    "BZ": "ICE Brent futures — not the Brent spot pricing behind UKOIL",
    "BRN": "ICE Brent futures (broker ticker) — not UKOIL spot",
    "NG": "NYMEX Henry Hub futures — not the natural-gas spot behind NATGAS",
    "ZW": "CBOT wheat futures — not the wheat spot pricing behind WHEAT",
    "ZC": "CBOT corn futures — not the corn spot pricing behind CORN",
    "ZS": "CBOT soybean futures — no catalog instrument",
    "ES": "CME E-mini S&P 500 futures — not the US500 index",
    "NQ": "CME E-mini Nasdaq-100 futures — not the NAS100 index",
    "YM": "CBOT E-mini Dow futures — not the US30 index",
    "RTY": "CME E-mini Russell 2000 futures — not the reference's RUSSELL index",
    "DX": "ICE US Dollar Index futures — not the DXY index",
    "6E": "CME Euro FX futures — not EURUSD spot",
    "6B": "CME British pound futures — not GBPUSD spot",
    "6J": "CME Japanese yen futures — not USDJPY spot",
    "6A": "CME Australian dollar futures — not AUDUSD spot",
    "6C": "CME Canadian dollar futures — not USDCAD spot",
    "6S": "CME Swiss franc futures — not USDCHF spot",
    "6N": "CME New Zealand dollar futures — not NZDUSD spot",
    # ETFs. Each is a listed fund: a distinct instrument, and the one the price
    # provider serves as the stand-in for a market it will not quote directly
    # (see api/provider_registry.py). Where the fund is also a catalog symbol
    # (SPY, QQQ, GLD, TLT, CORN) the catalog symbol wins and the fund is priced
    # as itself; the rest are stand-ins only and are not tradable here.
    "USO": "crude-oil ETF — the stand-in for USOIL pricing, not WTI itself",
    "BNO": "Brent crude-oil ETF — the stand-in for UKOIL pricing, not Brent itself",
    "UNG": "natural-gas ETF — the stand-in for NATGAS pricing, not gas itself",
    "CPER": "copper ETF — the stand-in for COPPER pricing, not copper itself",
    "WEAT": "wheat ETF — the stand-in for WHEAT pricing, not wheat itself",
    "SLV": "silver bullion ETF — the stand-in for XAGUSD pricing, not spot silver",
    "DIA": "Dow Jones ETF — the stand-in for US30 pricing, not the index",
    "EWG": "Germany equity ETF — an approximate stand-in for GER40, not the DAX",
    "EWU": "United Kingdom equity ETF — an approximate stand-in for UK100, not the FTSE",
    "EWJ": "Japan equity ETF — an approximate stand-in for JPN225, not the Nikkei",
    "UUP": "US dollar index ETF — the stand-in for DXY pricing, not the index",
    "VIXY": "VIX short-term futures ETF — the stand-in for VIX pricing; it decays",
    "XPTUSD": "platinum spot — the reference's PLATINUM, not in the catalog",
    # Not an instrument at all, but a name that appears next to instruments.
    "1D": "the reference's one-day change column, not an instrument",
}

# Broker/platform suffixes stripped only when the remainder resolves. Ordered
# longest-first so "NASDAQMINI" is not reduced to "NASDAQMI".
_SUFFIXES: tuple[str, ...] = (
    "PERPETUAL", "FUTURES", "MICRO", "MINI", "CASH", "SPOT", "INDEX", "PRO",
    "ECN", "RAW", "PERP", "IDX", "FUT", "CFD", "USD", "M",
)

_SEPARATORS = str.maketrans({character: "" for character in " /\\-._,:;#'*()[]{}"})
_CACHE: dict[str, str | None] | None = None


def normalize(raw: str) -> str:
    """Fold a name to its comparable form: upper case, no separators or spaces."""
    return str(raw).translate(_SEPARATORS).strip().upper()


def aliases_for(symbol: str) -> tuple[str, ...]:
    """Every name recorded for a canonical symbol, canonical name first."""
    canonical = str(symbol).strip().upper()
    return (canonical, *CATALOG_ALIASES.get(canonical, ()))


def alias_index() -> dict[str, str]:
    """Normalized alias → canonical symbol, including each canonical name."""
    if _CACHE is not None:
        return _CACHE
    index: dict[str, str] = {}
    for canonical, aliases in CATALOG_ALIASES.items():
        for name in (canonical, *aliases):
            index[normalize(name)] = canonical
    return index


def alias_collisions() -> dict[str, list[str]]:
    """Aliases claimed by more than one canonical symbol.

    Two symbols sharing a name is always a bug: one of them would silently
    receive the other's price. Returns ``{normalized_name: [symbols]}`` and is
    empty for a healthy table. Tests assert this is empty; the API logs it at
    start so a bad edit cannot slip through unnoticed.
    """
    claims: dict[str, list[str]] = {}
    for canonical, aliases in CATALOG_ALIASES.items():
        for name in (canonical, *aliases):
            claims.setdefault(normalize(name), []).append(canonical)
    return {name: sorted(set(symbols)) for name, symbols in claims.items() if len(set(symbols)) > 1}


def resolve(raw: str) -> str | None:
    """Canonical symbol for any known name, or None.

    Returns None for an unknown name *and* for a :data:`DISTINCT_INSTRUMENTS`
    ticker: a distinct instrument must fail loudly rather than be served another
    market's data.
    """
    if raw is None:
        return None
    index = alias_index()
    name = normalize(raw)
    if not name:
        return None
    found = index.get(name)
    if found is not None:
        return found
    if name in {normalize(key) for key in DISTINCT_INSTRUMENTS}:
        return None
    for suffix in _SUFFIXES:
        if name.endswith(suffix) and len(name) > len(suffix):
            found = index.get(name[: -len(suffix)])
            if found is not None:
                return found
    return None


def is_known_name(raw: str) -> bool:
    """True when the name is recognized at all — catalog, reference-only or distinct.

    Recognition is broader than resolution: a distinct instrument is *known* and
    intentionally resolves to nothing, which is what lets an error message say
    "GC is COMEX gold futures, not spot gold" instead of "unknown symbol".
    """
    if resolve(raw) is not None:
        return True
    name = normalize(raw)
    if not name:
        return False
    if name in {normalize(key) for key in REFERENCE_ONLY}:
        return True
    return name in {normalize(key) for key in DISTINCT_INSTRUMENTS}


def describe(raw: str) -> str:
    """One-line explanation of a name, for error messages and tooltips."""
    canonical = resolve(raw)
    if canonical is not None:
        return f"'{raw}' is another name for {canonical}"
    name = normalize(raw)
    for lookup in (REFERENCE_ONLY, DISTINCT_INSTRUMENTS):
        for key, note in lookup.items():
            if normalize(key) == name:
                return f"'{raw}' is not a catalog instrument: {note}"
    return f"'{raw}' is not a known instrument name"


def render_markdown() -> str:
    """The alias table as documentation, generated so it cannot drift."""
    lines = [
        "# Instrument names and aliases",
        "",
        "Generated from `api/aliases.py` — the single source of truth. Do not edit",
        "by hand; edit the module and run:",
        "",
        "```bash",
        "py -m api.aliases > docs/SYMBOL_ALIASES.md",
        "```",
        "",
        "**Why this exists.** The same market is called `US30`, `DOW`, `DJI`, `DJIA`,",
        "`Dow Jones` or `YM` depending on who you ask. A name that fails to resolve",
        "looks exactly like a broken data source, so a naming mismatch used to be",
        "indistinguishable from a real outage. Resolution now happens in one place,",
        "`api/aliases.resolve()`, and every name below is accepted by the API.",
        "",
        "## Catalog instruments",
        "",
        f"{len(CATALOG_ALIASES)} of the {len(CATALOG_ALIASES)} curated instruments, each with",
        "every name that means it. The canonical symbol is the one the API returns",
        "and the one the store is keyed by.",
        "",
        "| canonical | other names accepted |",
        "|---|---|",
    ]
    for canonical in sorted(CATALOG_ALIASES):
        aliases = ", ".join(f"`{name}`" for name in CATALOG_ALIASES[canonical])
        lines.append(f"| **{canonical}** | {aliases} |")
    lines += [
        "",
        "Matching ignores case, spaces and separators, so `US 30`, `us-30` and",
        "`US30` are the same name. A short list of broker suffixes (`CASH`, `SPOT`,",
        "`PRO`, `MINI`, `MICRO`, `INDEX`, `M`, …) is stripped **only when what",
        "remains resolves**, so an unknown name can never be rewritten into a known",
        "one. `XAUUSDm`, `US30.cash` and `NAS100.pro` therefore resolve; `ZQXm` does",
        "not.",
        "",
        "## Reference names deliberately out of the catalog",
        "",
        "The EdgeFinder pages scan a wider universe. This section is empty because every",
        "instrument in the current reference Top Setups snapshot is now a first-class",
        "catalog entry.",
        "",
        "| reference name | what it is |",
        "|---|---|",
    ]
    for name in sorted(REFERENCE_ONLY):
        lines.append(f"| `{name}` | {REFERENCE_ONLY[name]} |")
    lines += [
        "",
        "## Distinct instruments — never aliased",
        "",
        "These tickers sit close enough to a catalog instrument to be confused with",
        "it. They resolve to **nothing** on purpose: serving the wrong market behind",
        "a familiar label is worse than reporting no data.",
        "",
        "| ticker | why it is not an alias |",
        "|---|---|",
    ]
    for name in sorted(DISTINCT_INSTRUMENTS):
        lines.append(f"| `{name}` | {DISTINCT_INSTRUMENTS[name]} |")
    lines += [
        "",
        "## Where the names came from",
        "",
        "* the reference page names were read out of the frozen Looker snapshots in",
        "  `pages/` (the Top Setups scanner lists 54 instruments; the Asset Scorecard",
        "  filter value is what pins `GOLD` → `XAUUSD`);",
        "* the platform names are the common broker/terminal tickers for the same",
        "  markets;",
        "* the provider symbols live in `api/provider_registry.py`, which is also",
        "  where a stand-in instrument is declared when the provider will not quote",
        "  the market directly.",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    import sys

    # Emit LF on every platform: the generated doc is committed, and a
    # platform-dependent line ending would make the diff noisy.
    #
    # Encoding is pinned too. The document is UTF-8 and contains characters
    # outside cp1252 (the "\u2192" in the alias arrows), and on Windows stdout
    # defaults to the ANSI code page whenever output is redirected — so without
    # this the generator died with UnicodeEncodeError as soon as its output was
    # piped, which is exactly how the doc-sync test calls it.
    sys.stdout.reconfigure(newline="\n", encoding="utf-8")

    collisions = alias_collisions()
    if collisions:
        print(
            "ALIAS COLLISIONS — one name cannot mean two instruments:",
            file=sys.stderr,
        )
        for name, symbols in sorted(collisions.items()):
            print(f"  {name}: {', '.join(symbols)}", file=sys.stderr)
        return 1
    print(render_markdown())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
