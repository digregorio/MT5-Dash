"""Asset priority for the product.

XAUUSD is the leading asset: the default deep-analysis instrument, the first
live-provider integration, and the contract fixture instrument. USOIL remains in
the catalog as a secondary asset. It is only the filter value of the supplied
reference URL — not a product priority.
"""
from __future__ import annotations

import os
from pathlib import Path

try:  # Local .env support; real environment variables always take precedence.
    from dotenv import load_dotenv

    load_dotenv(override=False)
except ImportError:  # pragma: no cover - python-dotenv is optional at runtime
    pass

DEFAULT_SYMBOL = "XAUUSD"
REFERENCE_FILTER_SYMBOL = "USOIL"  # Reference dashboard URL filter only; not a product priority.

# Live provider (Phase 3): fixtures remain the explicit fallback when no key is set.
MARKET_DATA_PROVIDER = os.getenv("MARKET_DATA_PROVIDER", "twelvedata")
MARKET_DATA_API_KEY = os.getenv("MARKET_DATA_API_KEY")
LIVE_PROVIDER_ENABLED = bool(MARKET_DATA_API_KEY)

DEFAULT_TIMEFRAME = os.getenv("DEFAULT_TIMEFRAME", "1D")


def _default_live_allowlist() -> str:
    """Every catalog symbol that has an explicit mapping for the live provider.

    The allowlist gates *which* symbols may reach the provider; it is not meant
    to keep the catalog artificially narrow. A symbol with a verified mapping
    should be usable from every page, so the default is the whole mapped set.
    Set ``LIVE_SYMBOL_ALLOWLIST`` to a narrower list to restrict it.
    """
    try:
        from api.provider_registry import mapped_symbols

        symbols = sorted(mapped_symbols(MARKET_DATA_PROVIDER))
    except ImportError:  # pragma: no cover - the registry ships with the app
        symbols = []
    return ",".join(symbols) if symbols else "XAUUSD"


_configured_allowlist = os.getenv("LIVE_SYMBOL_ALLOWLIST")

# A stale allowlist must not silently disable newly catalogued instruments. By
# default, explicit provider mappings are always included; operators who really
# need a narrow deployment can opt into the old restrictive behavior explicitly.
if os.getenv("LIVE_SYMBOL_ALLOWLIST_STRICT", "0").strip().lower() in {"1", "true", "yes"} and _configured_allowlist:
    LIVE_SYMBOL_ALLOWLIST = _configured_allowlist
else:
    _configured_symbols = {part.strip().upper() for part in (_configured_allowlist or "").split(",") if part.strip()}
    LIVE_SYMBOL_ALLOWLIST = ",".join(sorted(_configured_symbols | set(_default_live_allowlist().split(","))))

# Daily-bar persistence (Phase 5). Technical and seasonality readings are
# computed from *stored* daily bars. The detached refresh worker owns writes;
# legacy embedded mode is available only as an explicit single-process option.
PERSIST_WARMUP_ON_STARTUP = os.getenv("PERSIST_WARMUP_ON_STARTUP", "1").strip() not in {"", "0", "false", "False"}
# How often the background worker sweeps the allowlist. A daily bar appears once
# per session, so a sweep every few hours is comfortably current.
PERSIST_REFRESH_HOURS = max(1, int(os.getenv("PERSIST_REFRESH_HOURS", "8")))
# At most one provider fetch per symbol per cooldown. This is what bounds cost:
# a whole-allowlist sweep is ~39 credits, and the free tier allows 800/day.
PERSIST_REFRESH_COOLDOWN_HOURS = max(1, int(os.getenv("PERSIST_REFRESH_COOLDOWN_HOURS", "8")))
# Hard staleness: past this age a series is refetched on sight, cooldown or not.
# Long enough to survive a weekend plus a market holiday.
PERSIST_WARMUP_MAX_AGE_DAYS = int(os.getenv("PERSIST_WARMUP_MAX_AGE_DAYS", "3"))
# Daily bars requested per symbol. ~2600 trading days ≈ 10 years: the
# reference's seasonality row prints "Current month's 10yr seasonality", so the
# sample has to cover 10 occurrences of the month, not 3. The provider caps a
# single request at 5000 rows, and a deeper store only changes what the
# seasonality average and the SMA windows read.
PERSIST_DAILY_POINTS = int(os.getenv("PERSIST_DAILY_POINTS", "2600"))

# Scenario Backtests deep sample. The reference page's matrix is computed on a
# ~20-year daily window (its counts reproduce exactly on the provider's 5,000-bar
# sample), which is *deeper* than the 10-year window the scorecards, seasonality
# and SMA readings are calibrated to. It therefore keeps its own store
# (data/store/scenario_bars) instead of re-pointing the shared one: deepening the
# shared store would silently move other pages' readings.
SCENARIO_BARS_POINTS = int(os.getenv("SCENARIO_BARS_POINTS", "5000"))
SCENARIO_BARS_MAX_AGE_DAYS = int(os.getenv("SCENARIO_BARS_MAX_AGE_DAYS", "3"))
# VIX-level scenarios read the VIX index; the price provider serves only the VIXY
# futures ETF, so FRED's VIXCLS is the licensed source.
SCENARIO_VIX_SERIES = os.getenv("SCENARIO_VIX_SERIES", "VIXCLS")

# Macro release persistence (investing.com miner). The release store answers
# the Scorecard's Actual/Forecast/Surprise cells from full publication history,
# so a store that stopped refreshing quietly fakes staleness. Refresh cadence
# is a pace choice: releases land a few times a week per indicator, and each
# refresh is a paced headless-Chrome capture (see providers/investing_calendar).
RELEASES_REFRESH_ON_STARTUP = os.getenv("RELEASES_REFRESH_ON_STARTUP", "1").strip() not in {"", "0", "false", "False"}
RELEASES_REFRESH_HOURS = max(1, int(os.getenv("RELEASES_REFRESH_HOURS", "6")))
# Release refresh — liveness guarantees (Phase Definitiva).
# PURSUIT_WINDOW: ±h ao redor do release agendado (como antes).
# POST_DUE_RETRY: persegue linhas vencidas com actual=None por N horas.
# STALENESS_DAYS: se updated_at > N dias, entra no sweep (captura órfãos como PCE sem linha futura).
# FULL_SWEEP_HOURS: garante sweep completo de todos os US a cada N horas (resolve deadlock).
RELEASES_PURSUIT_WINDOW_HOURS = max(1, int(os.getenv("RELEASES_PURSUIT_WINDOW_HOURS", "6")))
RELEASES_POST_DUE_RETRY_HOURS = max(1, int(os.getenv("RELEASES_POST_DUE_RETRY_HOURS", "72")))
RELEASES_STALENESS_DAYS = max(1, int(os.getenv("RELEASES_STALENESS_DAYS", "4")))
RELEASES_FULL_SWEEP_HOURS = max(1, int(os.getenv("RELEASES_FULL_SWEEP_HOURS", "24")))
# Regional full sweep — separate from US daily. Regional = ~68 keys, so weekly
# (168h) is the default to avoid 7× load and 403 risk. Uses its own sweep file
# data/store/releases_last_full_sweep_regional.txt and same batch caps (4/8s).
RELEASES_REGIONAL_FULL_SWEEP_HOURS = max(1, int(os.getenv("RELEASES_REGIONAL_FULL_SWEEP_HOURS", "168")))

# Process model. The store's scheduled writer is ``py -m jobs.refresh_worker``;
# HTTP reads cached snapshots and queues release refresh requests for that worker.
# ``EF_API_EMBEDDED_WORKERS=1`` restores the legacy in-process threads for
# single-process deployments; it is off by default.
API_EMBEDDED_WORKERS = os.getenv("EF_API_EMBEDDED_WORKERS", "0").strip().lower() in {"1", "true", "yes"}
# Where the versioned JSON contracts consumed by sibling systems are written.
# Defaults to ``../shared-contracts`` (next to this clone) so the MetaTrader
# Dash can read them without importing any EdgeFinder code.
SHARED_CONTRACTS_DIR = os.getenv("SHARED_CONTRACTS_DIR", str((Path(__file__).resolve().parent.parent / "shared-contracts")))
CONTRACTS_REFRESH_MINUTES = max(1, int(os.getenv("CONTRACTS_REFRESH_MINUTES", "15")))

# Macro provider (Phase 4): FRED series; empty key keeps labeled fixtures.
FRED_API_KEY = os.getenv("FRED_API_KEY")

# Options provider (Phase 7b): Tradier market data for daily put/call volumes.
# Empty key keeps the labeled options fixtures. Sandbox serves delayed data and
# is labeled accordingly (status stays honest, never ``live``).
OPTIONS_PROVIDER = os.getenv("OPTIONS_PROVIDER", "tradier")
OPTIONS_API_KEY = os.getenv("OPTIONS_API_KEY")
OPTIONS_ENV = os.getenv("OPTIONS_ENV", "live")  # live | sandbox
# Canonical symbol -> options-market proxy (ETF/future with listed options).
# The reference's own "Symbol: GOLD" is the GLD option book (the user's note:
# "quando estamos falando em options de GOLD estamos falando em GLD"), so every
# entry below names the most liquid listed proxy of the instrument. Symbols
# without a listed proxy (FX majors have no consolidated option book) are absent
# on purpose: their crowd card falls back to the retail book instead of being
# backed by another instrument's options.
OPTIONS_PROXY_MAP = {
    # The reference's PCR and Net Options Volume pages default to SPX500 and
    # plot the index chain itself, so the proxy is ^SPX (not an ETF: SPY's book
    # carries its own flows and its PCR sits at a different level).
    "SPX500": "^SPX",
    "XAUUSD": "GLD",   # gold spot proxy via the most liquid gold ETF options
    "GLD": "GLD",
    "XAGUSD": "SLV",
    "PLATINUM": "PPLT",
    "COPPER": "CPER",
    "USOIL": "USO",    # WTI crude proxy
    "NATGAS": "UNG",
    "WHEAT": "WEAT",
    "CORN": "CORN",
    "US30": "DIA",
    "US500": "SPY",
    "RUSSELL": "IWM",
    "NAS100": "QQQ",
    "GER40": "EWG",
    "UK100": "EWU",
    "JPN225": "EWJ",
    "AU200": "EWA",
    "CH20": "EWL",
    "CHINA50": "FXI",
    "VIX": "VXX",
    "BTCUSD": "IBIT",
    "SPY": "SPY",
    "QQQ": "QQQ",
    "TLT": "TLT",
    "AAPL": "AAPL",
    "MSFT": "MSFT",
    "NVDA": "NVDA",
    "TSLA": "TSLA",
    "AMZN": "AMZN",
    "META": "META",
}
# Yahoo's keyless chain handshake is one request per expiration; the furthest
# listings trade almost nothing, so the collector reads the nearest few.
OPTIONS_MAX_EXPIRATIONS = int(os.getenv("OPTIONS_MAX_EXPIRATIONS", "4"))
# Tradier volume collection: aggregate the nearest N expirations for PCR volume.
# Both adapters use the same nearest-N scope for comparable observations.
OPTIONS_PCR_EXPIRATIONS = int(os.getenv("OPTIONS_PCR_EXPIRATIONS", "1"))
# Put & Call Walls read open interest, which sits in the nearest listed
# expirations; four covers the monthlies where the book actually is.
OPTIONS_WALL_EXPIRATIONS = int(os.getenv("OPTIONS_WALL_EXPIRATIONS", "4"))

# AI commentary (pages/others): the AI News Feed and the Geopolitical Risk
# Tracker are generative pages.  DeepSeek V4.1 is served through Vyce AI's
# OpenAI-compatible endpoint; an empty key keeps the captured run and labels it
# fixture, so the pages work offline and no test ever reaches the network.
VYCEAI_BASE_URL = os.getenv("VYCEAI_BASE_URL", "https://vyceai.com/v1")
VYCEAI_API_KEY = os.getenv("VYCEAI_API_KEY")
VYCEAI_MODEL = os.getenv("VYCEAI_MODEL", "deepseek-v4.1")

# Cache/store tuning (Phase 3). STALE_AFTER_SECONDS=0 applies the DATA_SPEC
# freshness policy: a bar goes stale after ~6x its timeframe age.
CACHE_DIR = os.getenv("CACHE_DIR", "data/cache")
STORE_DIR = os.getenv("STORE_DIR", "data/store")
STALE_AFTER_SECONDS = int(os.getenv("STALE_AFTER_SECONDS", "0"))
RETRY_ATTEMPTS = int(os.getenv("RETRY_ATTEMPTS", "2"))
RETRY_BACKOFF_SECONDS = float(os.getenv("RETRY_BACKOFF_SECONDS", "0.5"))

# Intraday bar feed (Phase 8): SMC/ICT structure analysis needs M15/H1/H4.
# The feed is a separate allowance from the daily sweep; off by default so
# no new credit exposure appears unless the operator enables it.
INTRA_DAY_ENABLED = os.getenv("INTRA_DAY_ENABLED", "0").strip().lower() in {"1", "true", "yes"}
INTRA_DAY_PROVIDER = os.getenv("INTRA_DAY_PROVIDER", "twelvedata")  # twelvedata | alphavantage
# Symbols allowed to draw the intraday allowance (independent of LIVE_SYMBOL_ALLOWLIST).
INTRA_DAY_SYMBOLS = [s.strip().upper() for s in os.getenv("INTRA_DAY_SYMBOLS",
                 "XAUUSD,EURUSD,GBPUSD,NAS100,USOIL").split(",") if s.strip()]
# Timeframes the feed records for every symbol (coarsest first -> deepest last,
# so each save keeps the deepest stored series and never overwrites a deeper one).
INTRA_DAY_TIMEFRAMES = os.getenv("INTRA_DAY_TIMEFRAMES", "15M,1H,4H").split(",")
# Points kept per timeframe slot: 15M/1H are cheap and used for fine structure;
# 4H is the structural direction canvas for SMC/ICT.
INTRA_DAY_POINTS = {
    pair.split(":")[0].strip().upper(): int(pair.split(":")[1])
    for pair in os.getenv("INTRA_DAY_POINTS", "15M:500,1H:200,4H:60").split(",")
    if ":" in pair
}
# Intraday series go stale after N x their duration; 4H needs a longer window
# than 15M to remain usable for direction.
INTRA_DAY_STALE_MULT = {"15M": 6, "1H": 8, "4H": 10}
# Reuse the daily sweep cadence for the intraday sweep; the sweep itself is
# bounded to INTRA_DAY_SYMBOLS, so it is cheap.
INTRA_DAY_REFRESH_HOURS = max(1, int(os.getenv("INTRA_DAY_REFRESH_HOURS", "8")))
# Offline mode for engine testing / no-key deployments: deterministic synthetic
# bars instead of the live provider, labeled "fixture" so downstream can tell.
EF_SMC_MODE = os.getenv("EF_SMC_MODE", "").strip().lower()  # empty | fixture
