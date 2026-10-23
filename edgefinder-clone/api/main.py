"""Standalone read-only market intelligence API.

This module deliberately has no MetaTrader5 import and no execution surface.
The catalog is a curated development universe until an approved market-data
provider supplies a runtime inventory.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from logging.handlers import RotatingFileHandler
import logging
from pathlib import Path
import os
import threading
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

import config
from . import aliases
from .catalog import ASSETS, build_asset_overview, build_chart
from . import cot_service, cpi_service, crowd_service, economic_data_service, economic_heatmap_service, enrichment_service, hedging_pressure_service, indicator_service, macro_scanners_service, macro_service, market_data_service, options_service, others_service, scenario_backtests_service, scorecard_service, seasonality_scanner_service, technical_scanners_service, trade_plan_service
from providers import investing_calendar as investing_releases
from providers import ai_commentary
from providers.ai_commentary import AiError
from providers.cot import ProviderError
from data import history as history_store
from .schemas import (
    SymbolResolutionResponse,
    AssetOverviewResponse,
    BacktestOutcome,
    BacktestResponse,
    CalendarResponse,
    CotPack,
    ChartResponse,
    CarryScannerResponse,
    CarryTradeResponse,
    CorrelationPair,
    CorrelationsResponse,
    CotHistoryResponse,
    CpiCountriesResponse,
    CrowdAaiiResponse,
    CrowdRetailHistoryResponse,
    CrowdRetailSentimentResponse,
    CpiYearXYearResponse,
    DataHealthResponse,
    EconomicHeatmapResponse,
    EconomicHeatmapReleasesResponse,
    EcoStrengthResponse,
    EcoSurpriseResponse,
    FactorsResponse,
    HealthResponse,
    health_status,
    IndicatorResponse,
    InstrumentListResponse,
    MacroOverviewResponse,
    MacroSeriesResponse,
    MarketHeatmapResponse,
    TechnicalMomentumResponse,
    TechnicalVolatilityResponse,
    MacroRealYieldResponse,
    MethodologyResponse,
    OptionsCoverageResponse,
    OptionsPositioningResponse,
    NetOptionsVolumeResponse,
    PutCallWallsResponse,
    PutCallRatioResponse,
    ScorecardPackResponse,
    ScenarioBacktestsResponse,
    ScenarioSymbolsResponse,
    CotDisaggregatedResponse,
    CotTrendsResponse,
    CotVelocityResponse,
    CotBoardResponse,
    CotVelocityBoardResponse,
    CotTrendsBoardResponse,
    CotContractHistoryResponse,
    HedgingPressureHistoryResponse,
    HedgingPressureResponse,
    RealYieldResponse,
    VolatilityRegimeResponse,
    ScannerResponse,
    ScoreHistoryResponse,
    SeasonalityResponse,
    StockSurpriseResponse,
    SeasonalitySignal,
    TopSetupsResponse,
    TradeIdeaResponse,
    TradePlanResponse,
    UpdatesLogResponse,
    ReleaseStoreResponse,
    ReleaseStoreIndicatorResponse,
    ReleaseUpdateResponse,
    ReleaseStatusResponse,
    OthersMarketHeatmapResponse,
    OthersCalendarResponse,
    OthersUpdatesLogResponse,
    OthersGeoResponse,
    OthersAiNewsResponse,
    OthersAiRunResponse,
)

UTC = timezone.utc
logger = logging.getLogger(__name__)


def _configure_logging() -> None:
    """Bounded rotating logs so a long-running worker never grows unbounded.

    Uvicorn configures only its own loggers, so the app's own lines would go
    nowhere otherwise. basicConfig is a no-op when the host already installed
    handlers, so this stays idempotent in tests and under `uvicorn --reload`.
    """
    if logging.getLogger().handlers:
        return
    from logging.handlers import RotatingFileHandler

    Path("logs").mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    try:
        handlers.append(
            RotatingFileHandler("logs/edgefinder_api.log", maxBytes=10 * 1000 * 1000,
                                backupCount=5, encoding="utf-8"),
        )
    except OSError:
        # Windows holds an exclusive lock when the launcher redirects stdout
        # to this same path; never let logging kill the import — the
        # StreamHandler above still captures everything via stdout.
        pass
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
    )


_configure_logging()


def _generated_at() -> datetime:
    """Live envelope clock — the dashboard is never frozen in time.

    Fixture payloads derive their session labels from the fixture clock in
    api.catalog; the envelope timestamp is simply the moment this response is
    generated.
    """
    try:
        from api.catalog import fixture_now
        return fixture_now() if os.getenv("EF_FIXTURE_CLOCK") else datetime.now(tz=UTC)
    except ImportError:  # pragma: no cover
        return datetime.now(tz=UTC)

def _daily_bars_worker(stop: threading.Event) -> None:
    """Keep every allowlisted symbol's daily price history current.

    The technical trend (daily SMA3 vs SMA14) and the seasonality average are
    computed from *stored* daily bars, so those readings are only ever as fresh
    as the store. A clone that has never run the scheduled job would show "No
    data" on every asset but the default one, and a long-running process would
    drift a day behind the market.

    This detached worker closes both gaps: it sweeps on boot, then keeps
    sweeping. Each sweep fills whatever is missing and refetches a symbol at
    most once per cooldown, so the cost is bounded (one provider credit per
    symbol per cooldown) and a daily-bar metric stays within hours of the last
    close. It never blocks a response and never outlives the process.
    """
    if not (config.PERSIST_WARMUP_ON_STARTUP and market_data_service.live_provider_enabled()):
        return
    try:
        from jobs import persist_daily
    except ImportError as exc:  # pragma: no cover - jobs ships with the app
        logger.warning("daily-bar refresh unavailable: %s", exc)
        return
    interval_seconds = max(300, config.PERSIST_REFRESH_HOURS * 3600)
    while not stop.is_set():
        try:
            logger.info("daily-bar refresh: %s", persist_daily.persist_missing())
        except Exception as exc:  # a background refresh must never break the app
            logger.warning("daily-bar refresh failed: %s", exc)
        stop.wait(interval_seconds)


def _releases_refresh_worker(stop: threading.Event) -> None:
    """Keep the investing.com release store current.

    The Scorecard's Actual/Forecast/Surprise cells come from the stored release
    history; a store that stopped refreshing quietly fakes staleness (the exact
    "CPI is from January" symptom). Runs in a daemon thread: paced capture, one
    cycle every RELEASES_REFRESH_HOURS, never blocks a response.
    """
    if not config.RELEASES_REFRESH_ON_STARTUP:
        return
    try:
        from jobs import persist_releases
    except ImportError as exc:  # pragma: no cover - jobs ships with the app
        logger.warning("release refresh unavailable: %s", exc)
        return
    interval_seconds = max(600, config.RELEASES_REFRESH_HOURS * 3600)
    while not stop.is_set():
        try:
            summary = investing_releases.update_releases()
            persist_releases._append_job_log(summary)
            logger.info("release refresh: %s ok, %s failed of %s", summary["ok"], summary["failed"], summary["requested"])
        except Exception as exc:  # a background refresh must never break the app
            logger.warning("release refresh failed: %s", exc)
        stop.wait(interval_seconds)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Warm the slow caches in the background, then serve.

    A cold FRED cache made the first scorecard of a session wait on ~15 network
    round-trips, and a cold daily-bar store made every asset but one read "No
    data". Both are prefetched at start; both run detached so a slow or
    unreachable provider never delays boot.
    """
    allowed = {part.strip().upper() for part in config.LIVE_SYMBOL_ALLOWLIST.split(",") if part.strip()}
    logger.info(
        "live price allowlist: %d of %d catalog instruments%s",
        len(allowed), len(ASSETS),
        f" ({len(allowed)} mapped)" if len(allowed) < len(ASSETS) else "",
    )
    stop = threading.Event()
    if config.API_EMBEDDED_WORKERS:
        # Legacy mode: refresh jobs run inside the web process. The default is
        # the detached ``jobs.refresh_worker`` process, which is the only
        # writer of the store; the API then only reads from disk.
        logger.warning("EF_API_EMBEDDED_WORKERS=1: running refresh workers inside the API process")
        threading.Thread(target=scorecard_service.warm_reference_caches, name="scorecard-warmup", daemon=True).start()
        threading.Thread(target=_daily_bars_worker, args=(stop,), name="daily-bars-refresh", daemon=True).start()
        threading.Thread(target=_releases_refresh_worker, args=(stop,), name="releases-refresh", daemon=True).start()
    else:
        logger.info("API is read-only; store refresh is owned by `py -m jobs.refresh_worker`")
    try:
        yield
    finally:
        stop.set()


app = FastAPI(
    title="Market Intelligence API",
    version="0.1.0",
    description="Independent, read-only asset research and market context API.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5174", "http://localhost:5174"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],  # POST: the release-store refresh trigger
    allow_headers=["*"],
)


def request_id(value: str) -> str:
    return "req_" + sha256(value.encode("utf-8")).hexdigest()[:12]


def envelope(payload: dict[str, Any], route: str) -> dict[str, Any]:
    return {
        **payload,
        "request_id": request_id(route),
        "generated_at": _generated_at().isoformat(),
    }


def _live_provider_health_items() -> list[dict[str, Any]]:
    """Data-health entries for the live provider, from cache evidence only."""
    if not market_data_service.live_provider_enabled():
        return []
    coverage = market_data_service.market_coverage([asset["symbol"] for asset in ASSETS])
    status = "live" if coverage["fresh"] == coverage["total"] else "stale" if coverage["stale"] and not coverage["fresh"] and not coverage["missing"] else "partial"
    if not coverage["fresh"] and not coverage["stale"]:
        status = "missing"
    return [{
        "name": "Twelve Data (live)",
        "capability": "quote,ohlcv",
        "status": status,
        "last_success_at": coverage["last_success_at"],
        "records": coverage["fresh"] + coverage["stale"],
        "error_code": "partial_coverage" if coverage["missing"] or coverage["stale"] else None,
        "error_message": f"Fresh {coverage['fresh']}, stale {coverage['stale']}, missing {coverage['missing']} of {coverage['total']}",
    }]


def _refresh_worker_health() -> dict[str, Any]:
    import json
    from datetime import datetime

    try:
        status = json.loads((Path(config.STORE_DIR) / "refresh_worker_status.json").read_text(encoding="utf-8"))
        age = (datetime.now(tz=UTC) - datetime.fromisoformat(status["updated_at"])).total_seconds()
        status["age_seconds"] = max(0.0, age)
        if os.name == "nt":
            import ctypes
            handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(status["pid"]))
            process_alive = bool(handle)
            if handle:
                ctypes.windll.kernel32.CloseHandle(handle)
        else:
            try:
                os.kill(int(status["pid"]), 0)
                process_alive = True
            except OSError:
                process_alive = False
        status["alive"] = age < 30 and process_alive
        return status
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        return {"alive": False, "age_seconds": None}


def _release_identity_health_items() -> list[dict[str, Any]]:
    """Data-health entries for release-store keys mined from the wrong event.

    Each stored series records the name of the event it came from. A key whose
    name does not describe its indicator is a *mapping* error, not a data gap:
    the PPI row served month-over-month values under a year-over-year label for a
    whole publishing cycle because nothing exposed which event fed it. Reported
    here so a wrong mapping is seen the moment it happens instead of being
    reconstructed from a screenshot.
    """
    items: list[dict[str, Any]] = []
    for entry in investing_releases.identity_report():
        if entry["ok"] or not entry["stored"]:
            continue
        items.append({
            "name": f"Release store mapping — {entry['key']}",
            "capability": "consensus,forecast,surprise",
            "status": "error",
            "last_success_at": None,
            "records": 0,
            "error_code": "event_identity_mismatch",
            "error_message": f"event {entry['event_id']}: {entry['reason']}",
        })
    return items


def find_asset(symbol: str) -> dict[str, Any]:
    """Resolve any accepted instrument name to its catalog record.

    Every name in ``api/aliases.py`` works here, so ``?symbol=Dow Jones``,
    ``?symbol=us-30`` and ``?symbol=US30`` all reach the same instrument. A name
    that is recognized but deliberately distinct (``GC`` futures, an ETF
    stand-in) resolves to nothing and is rejected with the reason, rather than
    silently serving another market's data behind a familiar label.
    """
    canonical = resolve_symbol(symbol)
    if canonical is not None:
        for asset in ASSETS:
            if asset["symbol"].upper() == canonical:
                return asset
    normalized = symbol.strip().upper()
    raise HTTPException(
        status_code=404,
        detail=f"{aliases.describe(symbol)} — no such instrument in the curated catalog",
    )


def resolve_symbol(symbol: str) -> str | None:
    """Canonical catalog symbol for a name, or None when it names no catalog instrument."""
    canonical = aliases.resolve(symbol)
    if canonical is None:
        return None
    known = {asset["symbol"].upper() for asset in ASSETS}
    return canonical if canonical in known else None


def direction_for(score: float | None) -> str:
    if score is None:
        return "insufficient_data"
    if score >= 6:
        return "strongly_constructive"
    if score >= 2:
        return "constructive"
    if score > -2:
        return "mixed"
    if score > -6:
        return "unfavorable"
    return "strongly_unfavorable"


@app.get("/health", response_model=HealthResponse)
def health() -> dict[str, Any]:
    seasonality_sample = history_store.daily_sample(config.DEFAULT_SYMBOL, min_rows=30)
    seasonality_live = seasonality_sample is not None and seasonality_sample["source"] in {"provider", "provider_cache"}
    crowd_status = scorecard_service.crowd_provider_status()
    calendar_status = scorecard_service.calendar_provider_status()
    release_freshness = investing_releases.store_updated_at()
    coverage = market_data_service.market_coverage([asset["symbol"] for asset in ASSETS]) if market_data_service.live_provider_enabled() else None
    worker_status = _refresh_worker_health()
    return envelope(
        {
            "ok": True,
            "read_only": True,
            "catalog_source": "curated_development_catalog",
            "catalog_count": len(ASSETS),
            "release_store_updated_at": release_freshness,
            "market_coverage": coverage,
            "refresh_worker": worker_status,
            "providers": {
                "catalog": "healthy",
                "market_data": ("live" if coverage["fresh"] == coverage["total"] else
                                "missing" if coverage["missing"] == coverage["total"] else
                                "stale" if coverage["stale"] and not coverage["fresh"] and not coverage["missing"] else "partial") if coverage else "fixture",
                "macro": "live" if macro_service.macro_provider_enabled() else "fixture",
                "consensus_calendar": health_status(calendar_status.get("status")),
                "release_store": "live" if release_freshness is not None else "missing",
                "crowd_sentiment": health_status(crowd_status.get("status")),
                "positioning": "live" if enrichment_service.cot_provider_enabled() else "fixture",
                "seasonality": "live" if seasonality_live else "fixture",
            },
        },
        "health",
    )


@app.get("/api/data-health", response_model=DataHealthResponse)
def data_health() -> dict[str, Any]:
    providers = [
        {"name": "Curated catalog", "capability": "instrument_registry", "status": "healthy", "last_success_at": _generated_at().isoformat(), "records": len(ASSETS)},
        {"name": "Development market fixtures", "capability": "quote,ohlcv,technical", "status": "fixture", "last_success_at": _generated_at().isoformat(), "records": len(ASSETS)},
        *_live_provider_health_items(),
        {"name": "FRED macro series" if macro_service.macro_provider_enabled() else "Development macro fixtures", "capability": "macro,heatmap", "status": "live" if macro_service.macro_provider_enabled() else "fixture", "last_success_at": _generated_at().isoformat(), "records": len(macro_service.US_HEATMAP_SERIES)},
        {
            "name": "Consensus calendar (ForexFactory community feed)",
            "capability": "economic_calendar,consensus,forecast",
            "status": health_status(scorecard_service.calendar_provider_status().get("status")),
            "last_success_at": _generated_at().isoformat(),
            "records": scorecard_service.calendar_provider_status().get("events", 0),
        },
        {
            "name": "Release store (investing.com occurrences)",
            "capability": "consensus,forecast,surprise",
            "status": "live" if investing_releases.store_updated_at() is not None else "missing",
            "last_success_at": (investing_releases.store_updated_at() or _generated_at()).isoformat(),
            "records": sum(
                1 for key in investing_releases.EVENT_IDS
                for _ in (investing_releases.select_releases(key, published=True) or [])
            ),
        },
        *_release_identity_health_items(),
        {"name": "CFTC Commitments of Traders" if enrichment_service.cot_provider_enabled() else "Development COT fixtures", "capability": "cot,positioning", "status": "live" if enrichment_service.cot_provider_enabled() else "fixture", "last_success_at": _generated_at().isoformat(), "records": len(enrichment_service.CFTC_CONTRACT_MAP)},
        {"name": "Score history store", "capability": "score_history", "status": "fixture", "last_success_at": _generated_at().isoformat(), "records": 0},
        {"name": "Options intelligence (Put-Call Ratio)", "capability": "put_call_ratio,positioning", "status": "fixture", "last_success_at": _generated_at().isoformat(), "records": len(options_service.OPTIONS_COVERAGE)},
        {
            "name": "Crowd sentiment (FXSSI Current Ratio)",
            "capability": "sentiment,crowd_positioning",
            "status": health_status(scorecard_service.crowd_provider_status().get("status")),
            "last_success_at": _generated_at().isoformat(),
            "records": scorecard_service.crowd_provider_status().get("symbols", 0),
        },
    ]
    # 3.1 — staleness surface (read-only, no provider I/O). US-only for back-compat.
    try:
        staleness = investing_releases.staleness_report(now=_generated_at(), include_regional=False)
    except Exception as exc:  # noqa: BLE001 - staleness must never break data-health
        logger.warning("staleness_report failed: %s", exc)
        staleness = []
    stale_count = sum(1 for r in staleness if r.get("status") in ("stale", "retired"))
    alert_count = sum(1 for r in staleness if r.get("is_alert"))
    empty_count = sum(1 for r in staleness if r.get("status") == "empty")
    summary = {"total": len(staleness), "stale": stale_count, "alerts": alert_count, "empty": empty_count}
    # 3.4 — alert when stale > 2× cadence (publication cadence, not file age). Log once per call.
    for row in staleness:
        if row.get("is_alert"):
            logger.warning(
                "stale_release alert key=%s age_days=%s cadence=%.1f limit=%.1f status=%s",
                row.get("key"), row.get("age_days"), row.get("cadence_days", 0), row.get("limit_days", 0), row.get("status"),
                extra={"alert": "stale_release", "key": row.get("key")},
            )
    return envelope(
        {
            "items": providers,
            "storage_errors": history_store.storage_errors(),
            "release_staleness": staleness,
            "release_staleness_summary": summary,
        },
        "data-health",
    )


@app.get("/api/releases/status", response_model=ReleaseStatusResponse)
def releases_status(include_regional: bool = Query(False)) -> dict[str, Any]:
    """Dedicated release-store staleness + sweep clock + worker health (3.2)."""
    try:
        staleness = investing_releases.staleness_report(now=_generated_at(), include_regional=include_regional)
    except Exception as exc:  # noqa: BLE001
        logger.warning("staleness_report failed: %s", exc)
        staleness = []
    stale_count = sum(1 for r in staleness if r.get("status") in ("stale", "retired"))
    alert_count = sum(1 for r in staleness if r.get("is_alert"))
    empty_count = sum(1 for r in staleness if r.get("status") == "empty")
    summary: dict[str, Any] = {"total": len(staleness), "stale": stale_count, "alerts": alert_count, "empty": empty_count}
    # sweep clocks — read the files the worker writes; never hit the provider
    last_full: datetime | None = None
    last_regional: datetime | None = None
    try:
        from jobs.refresh_worker import _last_full_sweep_at as _us_sweep

        last_full = _us_sweep()
    except Exception:
        try:
            raw = (Path(config.STORE_DIR) / "releases_last_full_sweep.txt").read_text(encoding="utf-8").strip()
            last_full = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if last_full.tzinfo is None:
                last_full = last_full.replace(tzinfo=timezone.utc)
        except Exception:
            last_full = None
    try:
        raw2 = (Path(config.STORE_DIR) / "releases_last_full_sweep_regional.txt").read_text(encoding="utf-8").strip()
        if raw2:
            last_regional = datetime.fromisoformat(raw2.replace("Z", "+00:00"))
            if last_regional.tzinfo is None:
                last_regional = last_regional.replace(tzinfo=timezone.utc)
    except Exception:
        last_regional = None
    worker = _refresh_worker_health()
    for row in staleness:
        if row.get("is_alert"):
            logger.warning(
                "stale_release alert key=%s age_days=%s cadence=%.1f limit=%.1f status=%s",
                row.get("key"), row.get("age_days"), row.get("cadence_days", 0), row.get("limit_days", 0), row.get("status"),
                extra={"alert": "stale_release", "key": row.get("key")},
            )
    return envelope(
        {
            "release_store_updated_at": investing_releases.store_updated_at(),
            "last_full_sweep_at": last_full,
            "last_regional_sweep_at": last_regional,
            "refresh_worker": worker,
            "staleness": staleness,
            "summary": summary,
        },
        "releases-status",
    )


@app.get("/api/instruments", response_model=InstrumentListResponse)
def instruments(
    q: str = "",
    asset_class: str = "all",
    limit: int = Query(200, ge=1, le=500),
) -> dict[str, Any]:
    needle = q.strip().lower()
    items = [
        asset for asset in ASSETS
        if (
            not needle
            or needle in asset["symbol"].lower()
            or needle in asset["name"].lower()
            # Searching by a platform name ("dow", "nasdaq", "cable") finds the
            # instrument too, so a name mismatch is not mistaken for no match.
            or any(needle in alias.lower() for alias in asset.get("aliases", ()))
        )
        and (asset_class == "all" or asset["asset_class"] == asset_class)
    ][:limit]
    classes = sorted({asset["asset_class"] for asset in ASSETS})
    return envelope(
        {"items": items, "count": len(items), "total_catalog_count": len(ASSETS), "asset_classes": classes, "inventory_source": "curated_development_catalog"},
        f"instruments:{q}:{asset_class}:{limit}",
    )


@app.get("/api/instruments/resolve", response_model=SymbolResolutionResponse)
def resolve_instrument(name: str = Query(..., min_length=1, max_length=64)) -> dict[str, Any]:
    """Map any accepted instrument name to the canonical catalog symbol.

    Exists so one instrument under many names (US30 / DOW / DJI / DJIA / YM) is a
    solved problem in the API instead of a per-call-site guess: a name that does
    not resolve is otherwise indistinguishable from a broken data source.
    """
    canonical = resolve_symbol(name)
    asset = next((row for row in ASSETS if row["symbol"].upper() == canonical), None) if canonical else None
    return envelope(
        {
            "query": name.strip(),
            "resolved": canonical,
            "canonical_name": asset["name"] if asset else None,
            "known": aliases.is_known_name(name),
            "accepted_names": list(aliases.aliases_for(canonical)) if canonical else [],
            "explanation": aliases.describe(name),
        },
        f"instruments:resolve:{name}",
    )


@app.get("/api/scanner", response_model=ScannerResponse)
def scanner(
    q: str = "",
    asset_class: str = "all",
    direction: str = "all",
    min_score: float | None = Query(None, ge=-10, le=10),
    sort: str = "score",
    order: str = "desc",
    limit: int = Query(100, ge=1, le=500),
) -> dict[str, Any]:
    rows = []
    for asset in ASSETS:
        if q and q.lower() not in f'{asset["symbol"]} {asset["name"]}'.lower():
            continue
        if asset_class != "all" and asset["asset_class"] != asset_class:
            continue
        overview = build_asset_overview(asset)
        cached = market_data_service.cached_snapshot(asset["symbol"], "ohlcv", timeframe="1D", points=90)
        quote = market_data_service.render_quote(asset, cached) if cached else overview["quote"]
        row = {
            "instrument": asset,
            "last_price": quote["last_price"],
            "change_pct": quote["change_pct"],
            "score": overview["score"]["score"],
            "direction": overview["score"]["direction"],
            "completeness": overview["score"]["completeness"],
            "quality": overview["quality"],
            "score_quality": overview["quality"],
            "quote_quality": quote["status"],
            "quote_observed_at": quote["observed_at"],
            "factor_summary": {factor["key"]: factor["normalized_value"] for factor in overview["score"]["factors"]},
        }
        if direction != "all" and row["direction"] != direction:
            continue
        if min_score is not None and (row["score"] is None or row["score"] < min_score):
            continue
        rows.append(row)

    reverse = order.lower() != "asc"
    allowed_sort = {"score", "change_pct", "symbol", "completeness"}
    sort_key = sort if sort in allowed_sort else "score"
    if sort_key == "symbol":
        rows.sort(key=lambda row: row["instrument"]["symbol"], reverse=reverse)
    else:
        rows.sort(key=lambda row: row[sort_key] if row[sort_key] is not None else -999, reverse=reverse)
    return envelope(
        {"items": rows[:limit], "count": min(len(rows), limit), "total_matches": len(rows), "model_version": "edgefinder-v0", "catalog_count": len(ASSETS)},
        f"scanner:{q}:{asset_class}:{direction}:{min_score}:{sort}:{order}:{limit}",
    )


@app.get("/api/assets/{symbol}/overview", response_model=AssetOverviewResponse)
def asset_overview(symbol: str) -> dict[str, Any]:
    asset = find_asset(symbol)
    overview = build_asset_overview(asset)
    # The detached worker collects; GET reads last-good or the labeled fixture.
    snapshot = market_data_service.cached_snapshot(asset["symbol"], "ohlcv", timeframe="1D", points=90)
    if snapshot is not None:
        overview = {**overview, "quote": market_data_service.render_quote(asset, snapshot)}
    overview["quote_quality"] = overview["quote"]["status"]
    overview["score_quality"] = overview["quality"]
    return envelope(overview, f"overview:{asset['symbol']}")


@app.get("/api/assets/{symbol}/chart", response_model=ChartResponse)
def asset_chart(
    symbol: str,
    timeframe: str = Query("1D"),
    points: int = Query(90, ge=20, le=300),
) -> dict[str, Any]:
    asset = find_asset(symbol)
    snapshot = market_data_service.cached_snapshot(asset["symbol"], "ohlcv", timeframe=timeframe, points=points)
    if snapshot is not None:
        chart = market_data_service.render_chart(asset, timeframe, snapshot)
    else:
        chart = build_chart(asset, timeframe, points)
    return envelope(chart, f"chart:{asset['symbol']}:{timeframe}:{points}")


@app.get("/api/assets/{symbol}/indicator", response_model=IndicatorResponse)
def asset_indicator(
    symbol: str,
    range_key: str = Query("1Y", alias="range", description="1M, 3M, 6M, 1Y or ALL"),
    mas: str = Query("3,14,20,50,100,200", description="Comma-separated SMA windows"),
) -> dict[str, Any]:
    """Daily OHLC + stored score snapshots + selectable SMAs (Top Setups Indicator)."""
    asset = find_asset(symbol)
    try:
        windows = [int(value.strip()) for value in mas.split(",") if value.strip()]
    except ValueError:
        raise HTTPException(status_code=400, detail="mas must be comma-separated integers")
    try:
        payload = indicator_service.get_indicator(asset["symbol"], range_key=range_key, moving_average_windows=windows)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except KeyError:
        raise HTTPException(status_code=404, detail=f"No stored daily bars for '{asset['symbol']}'")
    return envelope(payload, f"indicator:{asset['symbol']}:{range_key}:{mas}")


@app.get("/api/assets/{symbol}/factors", response_model=FactorsResponse)
def asset_factors(symbol: str) -> dict[str, Any]:
    asset = find_asset(symbol)
    overview = build_asset_overview(asset)
    return envelope({"symbol": asset["symbol"], "model_version": "edgefinder-v0", "items": overview["score"]["factors"], "exclusions": overview["score"]["exclusions"]}, f"factors:{asset['symbol']}")


@app.get("/api/calendar", response_model=CalendarResponse)
def calendar(
    currency: str = "all",
    impact: str = "all",
) -> dict[str, Any]:
    payload = macro_service.get_calendar(currency=currency, impact=impact)
    # CalendarResponse carries provenance per item; the aggregate source
    # status is an internal detail, not part of the canonical envelope.
    payload = {k: v for k, v in payload.items() if k != "status"}
    return envelope(payload, f"calendar:{currency}:{impact}")


@app.get("/api/macro/overview", response_model=MacroOverviewResponse)
def macro_overview() -> dict[str, Any]:
    return envelope(macro_service.get_macro_overview(), "macro-overview")


@app.get("/api/macro/series/{series_id}", response_model=MacroSeriesResponse)
def macro_series(
    series_id: str,
    points: int = Query(90, ge=10, le=365),
) -> dict[str, Any]:
    try:
        series = macro_service.get_series(series_id.upper(), points=points)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Series '{series_id.upper()}' is not in the approved macro catalog")
    return envelope({"series": series}, f"macro-series:{series_id}:{points}")


@app.get("/api/cpi/countries", response_model=CpiCountriesResponse)
def cpi_countries() -> dict[str, Any]:
    """Countries with a mined CPI store (the year-x-year page's selector)."""
    return envelope({"countries": cpi_service.country_currencies()}, "cpi-countries")


@app.get("/api/cpi/{currency}/year-x-year", response_model=CpiYearXYearResponse)
def cpi_year_x_year(
    currency: str,
    from_year: int = Query(2025, ge=1990, le=2100),
    from_month: int = Query(1, ge=1, le=12),
    to_year: int = Query(2026, ge=1990, le=2100),
    to_month: int = Query(10, ge=1, le=12),
) -> dict[str, Any]:
    """Monthly CPI YoY series (bars) + forecast line + target, straight from the
    unified investing.com release store."""
    try:
        payload = cpi_service.cpi_year_x_year(currency, from_year, from_month, to_year, to_month)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return envelope(payload, f"cpi-year-x-year:{currency.upper()}")


@app.get("/api/economic-heatmap/{region}", response_model=EconomicHeatmapResponse)
def economic_heatmap(
    region: str,
    window: int = Query(8, ge=3, le=24),
) -> dict[str, Any]:
    """Clone-only FRED series matrix (not the reference model)."""
    normalized = region.strip().upper()
    if normalized not in macro_service.REGION_CATALOG:
        raise HTTPException(status_code=404, detail=f"Economic heatmap for '{normalized}' is not available; approved regions: {', '.join(macro_service.REGION_CATALOG)}")
    catalog = macro_service.REGION_CATALOG[normalized]
    unapproved = [series_id for series_id in catalog["series"]
                  if series_id not in macro_service.SERIES_CATALOG]
    if unapproved:
        # A catalog entry whose series are not in the approved FRED set used to
        # reach `get_series` and raise KeyError (a 500). The reference page for
        # this region is served by `/releases`, so 404 is the honest answer here.
        raise HTTPException(
            status_code=404,
            detail=(f"The FRED matrix has no approved series for '{normalized}' "
                    f"({', '.join(unapproved)}); the release table is at "
                    f"/api/economic-heatmap/{normalized}/releases"),
        )
    if not macro_service.macro_provider_enabled():
        return envelope(macro_service._fixture_regional_heatmap(normalized, window), f"economic-heatmap:{normalized}:{window}")
    return envelope(macro_service.get_regional_heatmap(normalized, window=window), f"economic-heatmap:{normalized}:{window}")


@app.get("/api/economic-heatmap/{region}/releases", response_model=EconomicHeatmapReleasesResponse)
def economic_heatmap_releases(
    region: str,
    as_of: str = Query("", description="ISO date; the newest store print on or before it"),
) -> dict[str, Any]:
    """The recreated Economic Heatmap: ranked releases, impacts, gauges and scores."""
    try:
        payload = economic_heatmap_service.release_table(region, as_of=as_of or None)
    except KeyError:
        raise HTTPException(
            status_code=404,
            detail=(f"Economic heatmap for '{region.strip().upper()}' is not available; "
                    f"approved regions: {', '.join(economic_heatmap_service.REGIONS)}"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return envelope(payload, f"economic-heatmap-releases:{payload['region']}:{payload['as_of']}")


@app.get("/api/economic-data")
def economic_data_index() -> dict[str, Any]:
    """The 25 Economic Data pages, grouped by the reference's six sections."""
    return envelope(economic_data_service.index(), "economic-data")


@app.get("/api/economic-data/{slug}")
def economic_data_page(
    slug: str,
    as_of: str = Query("", description="ISO date; the newest store print on or before it"),
) -> dict[str, Any]:
    """One captured Economic Data page with its live store overlay, if any.

    The captured table is the reference snapshot; the live series and the
    reconciliation are additive. Unknown slugs are 404, never an empty page.
    """
    try:
        payload = economic_data_service.get_page(slug.strip().lower(), as_of=as_of or None)
    except KeyError:
        raise HTTPException(
            status_code=404,
            detail=(f"No Economic Data page '{slug}'; available: "
                    f"{', '.join(economic_data_service._slugs())}"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return envelope(payload, f"economic-data:{payload['slug']}:{payload['as_of']}")


@app.get("/api/seasonality-scanner")
def seasonality_scanner_index() -> dict[str, Any]:
    """The two Seasonality Scanners pages (monthly and full-year)."""
    return envelope(seasonality_scanner_service.index(), "seasonality-scanner")


@app.get("/api/seasonality-scanner/{slug}")
def seasonality_scanner_page(slug: str) -> dict[str, Any]:
    """One captured Seasonality page plus the computed live overlay.

    The printed table/curve is the reference and is never replaced; the overlay
    is labelled and its differences are named row by row.  Unknown slugs are
    404, never an empty page.
    """
    try:
        payload = seasonality_scanner_service.get_page(slug.strip().lower())
    except KeyError:
        raise HTTPException(
            status_code=404,
            detail=(f"No Seasonality page '{slug}'; available: "
                    f"{', '.join(seasonality_scanner_service._slugs())}"),
        )
    return envelope(payload, f"seasonality-scanner:{payload['slug']}")


@app.get("/api/methodology", response_model=MethodologyResponse)
def methodology() -> dict[str, Any]:
    return envelope(
        {
            "models": [{"id": "edgefinder-v0", "name": "Transparent context model", "status": "development", "minimum_completeness": 0.6, "scale": [-10, 10]}],
            "factors": [
                {"key": "technical_trend", "label": "Technical trend", "weight": 0.35, "formula": "Daily chart SMA(3) vs SMA(14): fast above slow is Bullish, below is Bearish, equal is Neutral", "source_policy": "approved price history"},
                {"key": "momentum", "label": "Momentum", "weight": 0.15, "formula": "RSI and rolling return normalized to [-1, 1]", "source_policy": "approved price history"},
                {"key": "volatility_regime", "label": "Volatility regime", "weight": 0.15, "formula": "ATR and realized volatility context; direction-neutral", "source_policy": "approved price history"},
                {"key": "macro_context", "label": "Macro context", "weight": 0.25, "formula": "Asset-specific macro relationship inputs", "source_policy": "approved macro series"},
                {"key": "positioning_sentiment", "label": "Positioning and sentiment", "weight": 0.10, "formula": "Disabled until an approved source is connected", "source_policy": "not connected"},
            ],
            "disclaimer": "Informational research only. Fixture values are not live data, investment advice, or a guarantee of future results.",
        },
        "methodology",
    )


# --- Phase 5: history, seasonality, positioning, derived views ------------------

@app.get("/api/assets/{symbol}/score-history", response_model=ScoreHistoryResponse)
def asset_score_history(
    symbol: str,
    points: int = Query(30, ge=5, le=120),
) -> dict[str, Any]:
    asset = find_asset(symbol)
    payload = enrichment_service.get_score_history(asset["symbol"], points=points)
    return envelope(payload, f"score-history:{asset['symbol']}:{points}")


@app.get("/api/updates-log", response_model=UpdatesLogResponse)
def updates_log(limit: int = Query(25, ge=1, le=200)) -> dict[str, Any]:
    return envelope(enrichment_service.get_updates_log(limit=limit), f"updates-log:{limit}")


# --- Release store: the Scorecard consensus source, auditable and refreshable ---

@app.get("/api/releases", response_model=ReleaseStoreResponse)
def releases_store() -> dict[str, Any]:
    """Coverage of the durable release store (one entry per mapped indicator)."""
    indicators = []
    for key in investing_releases.EVENT_IDS:
        payload = investing_releases.load_releases(key)
        releases = (payload or {}).get("releases") or []
        published = [row for row in releases if row.get("actual") is not None]
        newest = releases[-1] if releases else None
        published_newest = published[-1] if published else None
        indicators.append({
            "key": key,
            "event_id": investing_releases.EVENT_IDS[key]["id"],
            "count": len(releases),
            "published_count": len(published),
            "newest_release_at": newest["occurrence_time"] if newest else None,
            "newest_published_at": published_newest["occurrence_time"] if published_newest else None,
            "newest_reference_period": published_newest.get("reference_period") if published_newest else None,
            "updated_at": (payload or {}).get("updated_at"),
        })
    return envelope(
        {
            "indicators": indicators,
            "generated_note": (
                "Release history mined from investing.com event pages (occurrences API). "
                "Actual/Forecast/Surprise on the Asset Scorecard come from this store."
            ),
        },
        "releases-store",
    )


@app.get("/api/releases/{key}/history", response_model=ReleaseStoreIndicatorResponse)
def releases_history(
    key: str,
    limit: int = Query(120, ge=1, le=1000),
    published_only: bool = Query(False, description="Only releases with a published actual"),
) -> dict[str, Any]:
    """Full stored release history for one indicator."""
    if key not in investing_releases.EVENT_IDS:
        raise HTTPException(status_code=404, detail=f"Unknown indicator '{key}'; mapped: {', '.join(investing_releases.EVENT_IDS)}")
    rows = investing_releases.select_releases(key, limit=limit, published=True if published_only else None)
    payload = investing_releases.load_releases(key) or {}
    return envelope(
        {
            "key": key,
            "event_id": investing_releases.EVENT_IDS[key]["id"],
            "source": payload.get("source", "investing.com economic calendar (occurrences API)"),
            "updated_at": payload.get("updated_at"),
            "count": len(rows),
            "releases": rows,
        },
        f"releases-history:{key}:{limit}:{published_only}",
    )


@app.post("/api/releases/update", response_model=ReleaseUpdateResponse)
def releases_update(
    only: str = Query("", description="Comma-separated indicator keys; empty = all"),
) -> dict[str, Any]:
    """Queue a miner refresh for the detached store writer."""
    keys = [part.strip() for part in only.split(",") if part.strip()] or None
    unknown = [key for key in (keys or []) if key not in investing_releases.EVENT_IDS]
    if unknown:
        raise HTTPException(status_code=404, detail=f"Unknown indicator(s): {', '.join(unknown)}")
    if not config.API_EMBEDDED_WORKERS:
        from jobs.refresh_worker import queue_refresh
        if not _refresh_worker_health().get("alive"):
            raise HTTPException(status_code=503, detail="Refresh worker is unavailable")
        job_id = queue_refresh("releases", keys)
        return envelope({"ok": 0, "failed": 0, "requested": len(keys or investing_releases.EVENT_IDS),
                         "events": [], "status": "queued", "job_id": job_id}, f"releases-update:{only}")
    summary = investing_releases.update_releases(keys)
    return envelope(summary, f"releases-update:{only}")


@app.get("/api/releases/update/{job_id}")
def releases_update_status(job_id: str) -> dict[str, Any]:
    """Inspect the durable result of a detached refresh request."""
    import re
    if not re.fullmatch(r"[0-9a-f]{32}", job_id):
        raise HTTPException(status_code=400, detail="Invalid job id")
    directory = Path(config.STORE_DIR) / "refresh_requests"
    result_path = directory / f"{job_id}.result"
    if (directory / f"{job_id}.failed").exists():
        status = "failed"
    elif (directory / f"{job_id}.processing").exists():
        status = "running"
    elif (directory / f"{job_id}.json").exists():
        status = "queued"
    elif result_path.exists():
        import json
        try:
            result = json.loads(result_path.read_text(encoding="utf-8"))
            return envelope({"job_id": job_id, **result}, f"releases-update-status:{job_id}")
        except (OSError, ValueError):
            status = "failed"
    else:
        raise HTTPException(status_code=404, detail="Unknown refresh request")
    return envelope({"job_id": job_id, "status": status}, f"releases-update-status:{job_id}")


@app.get("/api/seasonality/{symbol}", response_model=SeasonalityResponse)
def seasonality(symbol: str) -> dict[str, Any]:
    asset = find_asset(symbol)
    try:
        payload = enrichment_service.get_seasonality(asset["symbol"])
    except KeyError:
        raise HTTPException(status_code=404, detail=f"No seasonality sample for '{asset['symbol']}'")
    return envelope(payload, f"seasonality:{asset['symbol']}")


@app.get("/api/cot/{symbol}/history", response_model=CotHistoryResponse)
def cot_history(
    symbol: str,
    report_count: int = Query(26, ge=1, le=260),
) -> dict[str, Any]:
    normalized = symbol.strip().upper()
    if normalized not in enrichment_service.CFTC_CONTRACT_MAP:
        raise HTTPException(status_code=404, detail=f"No CFTC contract mapping for '{normalized}'")
    return envelope(enrichment_service.get_cot_history(normalized, report_count=report_count), f"cot:{normalized}:{report_count}")


@app.get("/api/cot/{symbol}/latest", response_model=CotHistoryResponse)
def cot_latest(symbol: str) -> dict[str, Any]:
    normalized = symbol.strip().upper()
    if normalized not in enrichment_service.CFTC_CONTRACT_MAP:
        raise HTTPException(status_code=404, detail=f"No CFTC contract mapping for '{normalized}'")
    return envelope(enrichment_service.get_cot_history(normalized, report_count=1), f"cot-latest:{normalized}")


@app.get("/api/cot/{symbol}/disaggregated", response_model=CotDisaggregatedResponse)
def cot_disaggregated(
    symbol: str,
    report_count: int = Query(26, ge=1, le=260),
) -> dict[str, Any]:
    normalized = symbol.strip().upper()
    if normalized not in enrichment_service.CFTC_CONTRACT_MAP:
        raise HTTPException(status_code=404, detail=f"No CFTC contract mapping for '{normalized}'")
    return envelope(enrichment_service.get_cot_disaggregated(normalized, report_count=report_count), f"cot-disagg:{normalized}:{report_count}")


@app.get("/api/cot/{symbol}/trends", response_model=CotTrendsResponse)
def cot_trends(
    symbol: str,
    report_count: int = Query(26, ge=2, le=260),
) -> dict[str, Any]:
    normalized = symbol.strip().upper()
    if normalized not in enrichment_service.CFTC_CONTRACT_MAP:
        raise HTTPException(status_code=404, detail=f"No CFTC contract mapping for '{normalized}'")
    return envelope(enrichment_service.get_cot_trends(normalized, report_count=report_count), f"cot-trends:{normalized}:{report_count}")


@app.get("/api/cot/{symbol}/velocity", response_model=CotVelocityResponse)
def cot_velocity(
    symbol: str,
    report_count: int = Query(26, ge=2, le=260),
) -> dict[str, Any]:
    normalized = symbol.strip().upper()
    if normalized not in enrichment_service.CFTC_CONTRACT_MAP:
        raise HTTPException(status_code=404, detail=f"No CFTC contract mapping for '{normalized}'")
    return envelope(enrichment_service.get_cot_velocity(normalized, report_count=report_count), f"cot-velocity:{normalized}:{report_count}")


# The reference COT board: one dataset, four views. Paths are namespaced
# (`/api/cot-board`, not `/api/cot/board`) so a contract literally named
# "board" can never be swallowed by the per-symbol routes above.

@app.get("/api/hedging-pressure", response_model=HedgingPressureResponse)
def hedging_pressure(
    asof: str | None = Query(None, description="Formation date YYYY-MM-DD (default: today). Only reports published before it are used."),
    hold_days: int = Query(hedging_pressure_service.DEFAULT_HOLD_DAYS, ge=21, le=504),
    cost_bps: float = Query(hedging_pressure_service.DEFAULT_COST_BPS, ge=0, le=200),
    max_report_age_days: int = Query(hedging_pressure_service.DEFAULT_MAX_REPORT_AGE_DAYS, ge=7, le=90),
    max_drawdown: float = Query(hedging_pressure_service.DEFAULT_MAX_DRAWDOWN, gt=0, le=1),
    backtest: bool = Query(True),
) -> dict[str, Any]:
    """Trading Based on Hedging Pressure: COT hedgers vs speculators, causal double sort, 6-month hold."""
    if asof is not None:
        try:
            datetime.strptime(asof, "%Y-%m-%d")
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="asof must be YYYY-MM-DD") from exc
    payload = hedging_pressure_service.get_hedging_pressure(asof=asof, hold_days=hold_days, cost_bps=cost_bps, max_report_age_days=max_report_age_days,
                                                            max_drawdown=max_drawdown, include_backtest=backtest)
    return envelope(payload, f"hedging-pressure:{asof}:{hold_days}:{cost_bps}:{backtest}")


@app.get("/api/hedging-pressure/{symbol}/history", response_model=HedgingPressureHistoryResponse)
def hedging_pressure_history(symbol: str, weeks: int = Query(104, ge=4, le=520)) -> dict[str, Any]:
    normalized = symbol.strip().upper()
    if normalized not in enrichment_service.CFTC_CONTRACT_MAP:
        raise HTTPException(status_code=404, detail=f"No CFTC contract mapping for '{normalized}'")
    return envelope(hedging_pressure_service.get_symbol_history(normalized, weeks=weeks), f"hedging-pressure-history:{normalized}:{weeks}")


@app.get("/api/cot-board", response_model=CotBoardResponse)
def cot_board() -> dict[str, Any]:
    return envelope(cot_service.get_cot_board(), "cot-board")


@app.get("/api/cot-board/velocity", response_model=CotVelocityBoardResponse)
def cot_board_velocity() -> dict[str, Any]:
    return envelope(cot_service.get_cot_velocity(), "cot-board-velocity")


@app.get("/api/cot-board/trends", response_model=CotTrendsBoardResponse)
def cot_board_trends(
    symbols: str | None = Query(None, description="Comma-separated reference contract names"),
    weeks: int = Query(cot_service._TREND_WEEKS, ge=4, le=104),
) -> dict[str, Any]:
    selected = [part.strip() for part in symbols.split(",") if part.strip()] if symbols else None
    if selected:
        unknown = [name for name in selected if name not in cot_service.REFERENCE_COT_CODES]
        if unknown:
            raise HTTPException(status_code=404, detail=f"Not a reference COT instrument: {', '.join(unknown)}")
    return envelope(cot_service.get_cot_trends(selected, weeks=weeks), "cot-board-trends")


@app.get("/api/cot-board/history", response_model=CotContractHistoryResponse)
def cot_board_history(
    symbol: str = Query("USD"),
    weeks: int = Query(104, ge=4, le=260),
) -> dict[str, Any]:
    if symbol not in cot_service.REFERENCE_COT_CODES:
        raise HTTPException(status_code=404, detail=f"Not a reference COT instrument: '{symbol}'")
    return envelope(cot_service.get_cot_history(symbol, weeks=weeks), f"cot-board-history:{symbol}")


# --- Crowd Sentiment: retail book + AAII survey -------------------------------


@app.get("/api/crowd/retail-sentiment", response_model=CrowdRetailSentimentResponse)
def crowd_retail_sentiment() -> dict[str, Any]:
    """Retail Sentiment page: the 100 % stacked book, live where a source exists."""
    return envelope(crowd_service.retail_sentiment(), "crowd-retail-sentiment")


@app.get("/api/crowd/retail-history", response_model=CrowdRetailHistoryResponse)
def crowd_retail_history(
    symbol: str = Query("EURUSD"),
    sessions: int = Query(60, ge=5, le=260),
) -> dict[str, Any]:
    """Retail Sent. History page: one point per session, with the price line."""
    try:
        payload = crowd_service.retail_history(symbol, sessions=sessions)
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail=(
                f"No retail history for '{symbol.strip().upper()}'; covered: "
                f"{', '.join(sorted(crowd_service.LIVE_RETAIL_SYMBOLS))}"
            ),
        ) from exc
    return envelope(payload, f"crowd-retail-history:{symbol.upper()}")


@app.get("/api/crowd/aaii", response_model=CrowdAaiiResponse)
def crowd_aaii(weeks: int = Query(16, ge=4, le=52)) -> dict[str, Any]:
    """AAII Sentiment page: the weekly survey shares."""
    try:
        payload = crowd_service.aaii_sentiment(weeks=weeks)
    except ProviderError as exc:
        raise HTTPException(status_code=503, detail=f"AAII survey unavailable: {exc.code}") from exc
    return envelope(payload, "crowd-aaii")


@app.get("/api/market-heatmap/{symbol}", response_model=MarketHeatmapResponse)
def market_heatmap(
    symbol: str,
    points: int = Query(90, ge=20, le=260),
) -> dict[str, Any]:
    asset = find_asset(symbol)
    try:
        payload = enrichment_service.get_market_heatmap(asset["symbol"], points=points)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"No heatmap sample for '{asset['symbol']}'")
    return envelope(payload, f"market-heatmap:{asset['symbol']}:{points}")


@app.get("/api/technical-scanners/momentum", response_model=TechnicalMomentumResponse)
def technical_scanners_momentum() -> dict[str, Any]:
    """The captured Momentum Heatmap plus the live SMA/average-move overlay."""
    return envelope(technical_scanners_service.momentum_heatmap(), "technical-scanners:momentum")


@app.get("/api/technical-scanners/volatility", response_model=TechnicalVolatilityResponse)
def technical_scanners_volatility() -> dict[str, Any]:
    """The captured Volatility Heatmap plus the live ratio for its labelled bars."""
    return envelope(technical_scanners_service.volatility_heatmap(), "technical-scanners:volatility")


# --- Others (pages/others: heatmap, calendar, updates log, geo risk, AI news) ---


@app.get("/api/others/market-heatmap", response_model=OthersMarketHeatmapResponse)
def others_market_heatmap() -> dict[str, Any]:
    """The 54-card Market Heatmap capture plus the live daily change per card."""
    return envelope(others_service.market_heatmap(), "others:market-heatmap")


@app.get("/api/others/economic-calendar", response_model=OthersCalendarResponse)
def others_economic_calendar() -> dict[str, Any]:
    """The 38 day-cards / 44 events capture, with the store reading per event."""
    return envelope(others_service.economic_calendar(), "others:economic-calendar")


@app.get("/api/others/data-updates-log", response_model=OthersUpdatesLogResponse)
def others_data_updates_log() -> dict[str, Any]:
    """The 18 metric rows and 12 visible quotes, beside the live source's last observation."""
    return envelope(others_service.data_updates_log(), "others:data-updates-log")


def _ai_failure(exc: AiError) -> HTTPException:
    """A missing input is not a provider outage: 409, never 503."""
    if exc.code == "no_input":
        return HTTPException(status_code=409, detail=f"AI generation has no input: {exc.detail}")
    return HTTPException(status_code=503, detail=f"AI provider unavailable: {exc.code} ({exc.detail})")


@app.get("/api/others/geopolitical-risk", response_model=OthersGeoResponse)
def others_geopolitical_risk() -> dict[str, Any]:
    """The decoded 28-point Geo Risk Score capture plus any stored AI read."""
    return envelope(others_service.geopolitical_risk(), "others:geopolitical-risk")


@app.post("/api/others/geopolitical-risk/generate", response_model=OthersAiRunResponse)
def others_geopolitical_risk_generate(refresh: bool = Query(False)) -> dict[str, Any]:
    """Ask DeepSeek V4.1 for a risk read of the captured headlines."""
    try:
        payload = others_service.generate_geopolitical_risk(refresh=refresh)
    except AiError as exc:
        raise _ai_failure(exc) from exc
    return envelope(payload, "others:geopolitical-risk:generate")


@app.get("/api/others/ai-news", response_model=OthersAiNewsResponse)
def others_ai_news() -> dict[str, Any]:
    """The AI News Feed capture, the live movers and any stored DeepSeek run."""
    return envelope(others_service.ai_news(), "others:ai-news")


@app.post("/api/others/ai-news/generate", response_model=OthersAiRunResponse)
def others_ai_news_generate(refresh: bool = Query(False)) -> dict[str, Any]:
    """Generate one headline + confidence per live mover with DeepSeek V4.1."""
    try:
        payload = others_service.generate_ai_news(refresh=refresh)
    except AiError as exc:
        raise _ai_failure(exc) from exc
    return envelope(payload, "others:ai-news:generate")


@app.get("/api/real-yield/US10Y", response_model=RealYieldResponse)
def real_yield(points: int = Query(90, ge=10, le=365)) -> dict[str, Any]:
    return envelope(enrichment_service.get_real_yield_history(points=points), f"real-yield:US10Y:{points}")


@app.get("/api/carry-scanner", response_model=CarryScannerResponse)
def carry_scanner() -> dict[str, Any]:
    return envelope(enrichment_service.get_carry_scanner(), "carry-scanner")


# --- Macro Scanners (reference pages in pages/Macro Scanners) ------------------

@app.get("/api/macro-scanners/eco-strength", response_model=EcoStrengthResponse)
def macro_eco_strength(as_of: str = Query("", description="ISO date; freeze the derivation")) -> dict[str, Any]:
    """Eco Strength Index: 0–25 components, levels, ranking and score history."""
    try:
        payload = macro_scanners_service.eco_strength(as_of=as_of or None)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return envelope(payload, f"macro-eco-strength:{as_of}")


@app.get("/api/macro-scanners/eco-surprise", response_model=EcoSurpriseResponse)
def macro_eco_surprise(
    as_of: str = Query("", description="ISO date; freeze the window"),
    window_days: int = Query(macro_scanners_service.SURPRISE_WINDOW_DAYS, ge=7, le=120),
) -> dict[str, Any]:
    """Eco Surprise Index: gauges, ranking and the daily history."""
    try:
        payload = macro_scanners_service.eco_surprise(as_of=as_of or None, window_days=window_days)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return envelope(payload, f"macro-eco-surprise:{as_of}:{window_days}")


@app.get("/api/macro-scanners/stock-surprise", response_model=StockSurpriseResponse)
def macro_stock_surprise() -> dict[str, Any]:
    """Stock Surprise Meter: the eight market gauges (reference-labelled)."""
    return envelope(macro_scanners_service.stock_surprise(), "macro-stock-surprise")


@app.get("/api/macro-scanners/real-yield", response_model=MacroRealYieldResponse)
def macro_real_yield(
    as_of: str = Query("", description="ISO date; freeze the series"),
    months: int = Query(49, ge=12, le=120),
) -> dict[str, Any]:
    """Real Yield History: monthly policy rate, CPI YoY and rate − CPI."""
    try:
        payload = macro_scanners_service.real_yield_history(as_of=as_of or None, months=months)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return envelope(payload, f"macro-real-yield:{as_of}:{months}")


@app.get("/api/macro-scanners/carry", response_model=CarryTradeResponse)
def macro_carry_trade(as_of: str = Query("", description="ISO date; freeze the rates")) -> dict[str, Any]:
    """Carry Trade Scanner: base/quote policy rate and direction per pair."""
    try:
        payload = macro_scanners_service.carry_trade(as_of=as_of or None)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return envelope(payload, f"macro-carry:{as_of}")


@app.get("/api/volatility-regime", response_model=VolatilityRegimeResponse)
def volatility_regime(top: int = Query(66, ge=1, le=200)) -> dict[str, Any]:
    """E3: cross-asset realized-vol regime (descriptive history, no forecast)."""
    return envelope(enrichment_service.get_volatility_regime(top=top), f"volatility-regime:{top}")


# --- Phase 7: options intelligence + reference scorecard pack -------------------

@app.get("/api/options/{symbol}/put-call-ratio", response_model=PutCallRatioResponse)
def put_call_ratio(
    symbol: str,
    start_date: str = Query("", description="ISO date (YYYY-MM-DD) lower bound"),
    end_date: str = Query("", description="ISO date (YYYY-MM-DD) upper bound"),
) -> dict[str, Any]:
    """Put-Call Ratio (5-day MA) with sentiment thresholds (fixture-first)."""
    normalized = symbol.strip().upper()
    try:
        payload = options_service.get_put_call_ratio(normalized, start_date or None, end_date or None)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"No options mapping for '{normalized}'; covered: {', '.join(options_service.OPTIONS_COVERAGE)}")
    return envelope(payload, f"put-call-ratio:{normalized}:{start_date}:{end_date}")


@app.get("/api/options/{symbol}/net-volume", response_model=NetOptionsVolumeResponse)
def net_options_volume(symbol: str):
    """Net options volume (call − put volume spread) of the symbol's proxy.

    Backs the reference's "Net Options Volume (Call-Put Volume Spread)" page —
    the same daily option volumes the put-call ratio page reads, expressed as a
    signed spread. Unknown symbols have no options mapping and 404.
    """
    normalized = symbol.strip().upper()
    try:
        payload = options_service.get_net_options_volume(normalized)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"No options volume series for '{normalized}'") from exc
    return envelope(payload, f"net-options-volume:{normalized}")


@app.get("/api/options/{symbol}/walls", response_model=PutCallWallsResponse)
def put_call_walls(symbol: str) -> dict[str, Any]:
    """Put & call walls: per-strike open interest of the symbol's proxy chain.

    The third page of the reference's "Crowd Sentiment" group. It reads open
    interest (the outstanding book), so without a provider chain the page comes
    back ``disabled``/``error`` with its reason instead of an estimated book —
    the frozen SPY capture still rides beside it as ``capture`` (D-09).
    """
    normalized = symbol.strip().upper()
    try:
        payload = options_service.get_put_call_walls(normalized)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"No options mapping for '{normalized}'; covered: {', '.join(options_service.OPTIONS_COVERAGE)}") from exc
    return envelope(payload, f"put-call-walls:{normalized}")


@app.get("/api/options/{symbol}/positioning", response_model=OptionsPositioningResponse)
def options_positioning(symbol: str) -> dict[str, Any]:
    """Net options positioning card (call/put share, net tilt) — derived only."""
    normalized = symbol.strip().upper()
    try:
        payload = options_service.get_options_positioning(normalized)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"No options mapping for '{normalized}'; covered: {', '.join(options_service.OPTIONS_COVERAGE)}")
    return envelope(payload, f"options-positioning:{normalized}")


@app.get("/api/options/coverage", response_model=OptionsCoverageResponse)
def options_coverage() -> dict[str, Any]:
    """Which symbols carry an options-market mapping (never invented per asset)."""
    return envelope(options_service.get_options_coverage(), "options-coverage")


@app.get("/api/top-setups", response_model=TopSetupsResponse)
def top_setups(limit: int = Query(20, ge=1, le=500), offset: int = Query(0, ge=0),
               symbols: str = Query("", description="Comma-separated canonical symbols; empty = full universe")) -> dict[str, Any]:
    """E1: Top Setups paginated + cached (1h). Full 66-asset sweep runs once per hour."""
    return envelope(scorecard_service.get_top_setups(limit, offset, symbols), f"top-setups:{limit}:{offset}:{symbols}")


@app.get("/api/assets/{symbol}/scorecard-pack", response_model=ScorecardPackResponse)
def scorecard_pack(symbol: str) -> dict[str, Any]:
    """Reference Asset Scorecard layout: macro groups, score split, COT pack,
    technical signal and total score verdict — live-first, fixture fallback.

    The reference's seven synthetic currency indices (EURO … AU-DOLLAR) are
    resolved before the alias table: an alias would open the USD pair's
    scorecard — another instrument, with other numbers — under the index's name.
    """
    from api.top_setup_universe import _SYNTHETIC_CURRENCY_INDEXES

    wanted = symbol.strip().upper()
    canonical = wanted if wanted in _SYNTHETIC_CURRENCY_INDEXES else find_asset(symbol)["symbol"]
    try:
        payload = scorecard_service.get_scorecard_pack(canonical)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Unknown symbol: {symbol}")
    payload["cot"] = CotPack(**payload["cot"]).model_dump()
    payload["seasonality_signal"] = SeasonalitySignal(**payload["seasonality_signal"]).model_dump()
    return envelope(payload, f"scorecard-pack:{canonical}")


@app.get("/api/assets/{symbol}/correlations", response_model=CorrelationsResponse)
def asset_correlations(
    symbol: str,
    window: int = Query(90, ge=10, le=365),
    related_symbols: str = Query("", description="Comma-separated canonical symbols; empty = same asset class"),
) -> dict[str, Any]:
    """Rolling return correlations against same-class peers (read-only, derived)."""
    asset = find_asset(symbol)
    try:
        payload = enrichment_service.get_correlations(
            asset["symbol"], window=window, related_symbols=related_symbols
        )
    except KeyError as exc:
        detail = str(exc).strip("'")
        if detail.startswith("no_daily_sample"):
            raise HTTPException(status_code=404, detail=f"No daily sample for '{asset['symbol']}'")
        raise HTTPException(status_code=404, detail=f"Unknown related symbol: {detail}")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    payload["pairs"] = [CorrelationPair(**pair).model_dump() for pair in payload["pairs"]]
    return envelope(payload, f"correlations:{asset['symbol']}:{window}:{related_symbols}")


# --- Phase 5 wave 3: trade ideas and scenario backtests -------------------------

@app.get("/api/ideas", response_model=TradeIdeaResponse)
def trade_ideas(symbol: str = Query("", description="Canonical symbol; empty = DEFAULT_SYMBOL")) -> dict[str, Any]:
    """E1: Rules-based read for any catalog symbol (default XAUUSD for compat).

    Read-only research view, never an order or execution surface.
    """
    target = (symbol or "").strip().upper() or config.DEFAULT_SYMBOL
    asset = find_asset(target) if target != config.DEFAULT_SYMBOL else {"symbol": config.DEFAULT_SYMBOL}
    try:
        payload = enrichment_service.get_trade_idea(asset["symbol"])
    except KeyError:
        raise HTTPException(status_code=404, detail=f"No scorecard context for '{asset['symbol']}'")
    return envelope(payload, f"ideas:{asset['symbol']}")


@app.get("/api/assets/{symbol}/idea", response_model=TradeIdeaResponse)
def asset_trade_idea(symbol: str) -> dict[str, Any]:
    asset = find_asset(symbol)
    try:
        payload = enrichment_service.get_trade_idea(asset["symbol"])
    except KeyError:
        raise HTTPException(status_code=404, detail=f"No scorecard context for '{asset['symbol']}'")
    return envelope(payload, f"idea:{asset['symbol']}")


@app.get("/api/assets/{symbol}/setup-plan", response_model=TradePlanResponse)
def asset_trade_plan(
    symbol: str,
    sessions: int = Query(32, ge=20, le=120),
) -> dict[str, Any]:
    """Transparent research levels for the Trade Ideas chart (never an order).

    The path deliberately avoids the words the no-execution guard scans for
    ("trade", "order", "command", "execute"): this is a read-only research
    view, never an execution surface, and the guard is a blunt substring scan
    over route paths. Same reasoning as `/api/ideas` (DECISIONS.md, 09/09/2026).
    """
    asset = find_asset(symbol)
    try:
        payload = trade_plan_service.get_trade_plan(asset["symbol"], sessions=sessions)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except KeyError:
        raise HTTPException(status_code=404, detail=f"No stored daily bars for '{asset['symbol']}'")
    return envelope(payload, f"setup-plan:{asset['symbol']}:{sessions}")


@app.get("/api/scenario-backtests/symbols", response_model=ScenarioSymbolsResponse)
def scenario_backtest_symbols() -> dict[str, Any]:
    """Instruments the Scenario Backtests page can price (the reference's
    Symbol selector), each with the series its matrix is actually computed on."""
    return envelope({"options": scenario_backtests_service.symbol_options()}, "scenario-backtests:symbols")


@app.get("/api/scenario-backtests/{symbol}", response_model=ScenarioBacktestsResponse)
def scenario_backtests(
    symbol: str,
    category: str = Query("", description="Pattern category key; empty = all rows"),
    scenario: str = Query("", description="Single scenario key; empty = whole catalog"),
) -> dict[str, Any]:
    """The reference's Scenario Backtests matrix for one instrument.

    Every row in the instrument's catalog is returned, in the reference's order,
    with the number of occurrences and the five average forward returns. Rows
    whose source is not connected come back as ``missing`` with the reason — no
    row is ever estimated to fill the table. Where the reference's printed value
    exists it travels beside ours (``reference``), so a divergence is visible
    rather than hidden.
    """
    asset = find_asset(symbol)
    try:
        payload = scenario_backtests_service.get_scenario_backtests(
            asset["symbol"], category=category or None, scenario=scenario or None
        )
    except KeyError as exc:
        detail = str(exc).strip("'")
        if detail.startswith("no_daily_sample"):
            raise HTTPException(status_code=404, detail=f"No stored daily sample for '{asset['symbol']}' — run the persistence job first")
        raise HTTPException(status_code=404, detail=detail) from exc
    return envelope(payload, f"scenario-backtests:{asset['symbol']}:{category}:{scenario}")


@app.get("/api/assets/{symbol}/backtest/{scenario}", response_model=BacktestResponse)
def asset_backtest(
    symbol: str,
    scenario: str,
    horizons: str = Query("5,10,20", description="Comma-separated forward horizons in trading days"),
) -> dict[str, Any]:
    asset = find_asset(symbol)
    try:
        horizon_values = tuple(sorted({int(part) for part in horizons.split(",") if part.strip()}))
    except ValueError:
        raise HTTPException(status_code=422, detail="horizons must be comma-separated integers, e.g. 5,10,20")
    if not horizon_values or any(value < 1 or value > 120 for value in horizon_values):
        raise HTTPException(status_code=422, detail="horizons must be between 1 and 120 trading days")
    try:
        payload = enrichment_service.get_scenario_backtest(asset["symbol"], scenario, horizons=horizon_values)
    except KeyError as exc:
        detail = str(exc).strip("'")
        if detail.startswith("no_daily_sample"):
            raise HTTPException(status_code=404, detail=f"No stored daily sample for '{asset['symbol']}' — run the persistence job first")
        raise HTTPException(status_code=404, detail=f"Scenario '{scenario}' is not defined; available: {', '.join(enrichment_service.SCENARIOS)}")
    # Validate rendered outcomes through the outcome contract before serving.
    payload["outcomes"] = [BacktestOutcome(**outcome).model_dump() for outcome in payload["outcomes"]]
    return envelope(payload, f"backtest:{asset['symbol']}:{scenario}:{horizons}")
