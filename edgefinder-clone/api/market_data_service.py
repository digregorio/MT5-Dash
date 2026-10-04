"""Composition layer: live provider + last-good cache behind the API contract.

Flow per request (ARCHITECTURE.md §6):
1. If the provider is disabled, symbol not allowlisted, or the fetch fails,
   return None and let the caller serve the deterministic fixture.
2. On success, persist last-good and append the raw ingest log.
3. Stale last-good payloads are served with status="stale", never as current.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import config
from api.provider_registry import mapping_for
from core.protocols import ProviderError, ProviderRecord, ProviderRequest, utcnow
from data import store
from providers.twelvedata import TwelveDataAdapter

logger = logging.getLogger(__name__)

# DATA_SPEC.md freshness policy: bars go stale after ~6× their timeframe.
_STALE_MULTIPLIER = 6
_TIMEFRAME_SECONDS = {"15M": 900, "1H": 3600, "4H": 14400, "1D": 86400}

_PROVIDER_NAME = "twelvedata"
_PROVIDER: TwelveDataAdapter | None = None


def _provider() -> TwelveDataAdapter | None:
    global _PROVIDER
    if not config.LIVE_PROVIDER_ENABLED:
        return None
    if _PROVIDER is None:
        try:
            _PROVIDER = TwelveDataAdapter(
                api_key=config.MARKET_DATA_API_KEY or "",
                retry_attempts=config.RETRY_ATTEMPTS,
                backoff_seconds=config.RETRY_BACKOFF_SECONDS,
            )
        except ProviderError as exc:
            logger.warning("live provider unavailable: %s", exc.code)
            return None
    return _PROVIDER


def _allowlist() -> set[str]:
    return {part.strip().upper() for part in config.LIVE_SYMBOL_ALLOWLIST.split(",") if part.strip()}


def live_provider_enabled() -> bool:
    return bool(config.LIVE_PROVIDER_ENABLED)


def is_live_symbol(symbol: str) -> bool:
    """A symbol is live only when enabled, allowlisted, and explicitly mapped."""
    normalized = symbol.strip().upper()
    return (
        bool(config.LIVE_PROVIDER_ENABLED)
        and normalized in _allowlist()
        and mapping_for(normalized, _PROVIDER_NAME) is not None
    )


def last_good_health(symbol: str, capability: str) -> tuple[str, str | None, str | None, str | None] | None:
    """Summarize last-good cache state for data-health without serving payload.

    Returns (status, error_code, error_message, retry_at) or None when the cache
    is empty. retry_at is ISO when the last attempt failed (backoff estimate).
    """
    payload = store.load_last_good(symbol, capability)
    if not payload:
        return None
    error = payload.get("last_error")
    stale = _is_stale({"observed_at": datetime.fromisoformat(payload["observed_at"]), "retrieved_at": datetime.fromisoformat(payload["retrieved_at"])})
    if error:
        # Last attempt failed after a success: provider is degraded, not missing.
        retry_at = (datetime.fromisoformat(error["at"]) + timedelta(seconds=_stale_threshold_seconds("1D"))).isoformat()
        return ("stale" if stale else "partial", error["code"], f"Last attempt failed with {error['code']}; serving last good", retry_at)
    return ("stale" if stale else "live", None, None, None)


def market_coverage(symbols: list[str]) -> dict[str, Any]:
    """Summarize cached daily quotes, never confusing configured keys with data."""
    counts: dict[str, Any] = {"fresh": 0, "stale": 0, "missing": 0, "total": len(symbols), "last_success_at": None,
                              "symbols": {}}
    for symbol in symbols:
        cached = cached_snapshot(symbol, "ohlcv", timeframe="1D", points=1)
        if cached is None:
            counts["missing"] += 1
            counts["symbols"][symbol] = {"status": "missing", "observed_at": None, "retrieved_at": None}
            continue
        state = "stale" if _is_stale(cached) else "fresh"
        counts[state] += 1
        counts["symbols"][symbol] = {"status": state, "observed_at": cached["observed_at"],
                                      "retrieved_at": cached["retrieved_at"]}
        retrieved = cached["retrieved_at"]
        if counts["last_success_at"] is None or retrieved > counts["last_success_at"]:
            counts["last_success_at"] = retrieved
    return counts


def fetch_live_snapshot(symbol: str, capability: str, timeframe: str = "1D", points: int = 90,
                          blocking: bool = False) -> dict[str, Any] | None:
    """Return a normalized snapshot dict, or None to fall back to fixtures.

    E1-final: request path never sleeps inside the limiter (blocking=False);
    background jobs pass blocking=True to pace the free tier.
    """
    provider = _provider()
    normalized = symbol.strip().upper()
    if provider is None or not is_live_symbol(normalized):
        return None
    request = ProviderRequest(symbol=normalized, capability=capability, timeframe=timeframe, points=points)
    try:
        try:
            result = provider.fetch(request, blocking=blocking)
        except TypeError:
            result = provider.fetch(request)
    except ProviderError as exc:
        logger.warning("live fetch failed symbol=%s capability=%s code=%s", normalized, capability, exc.code)
        store.record_last_good_error(normalized, capability, exc.code)
        return None
    store.save_last_good(normalized, capability, result, timeframe=timeframe)
    store.append_raw_ingest_log(provider.name, normalized, capability, result)
    return {
        "symbol": normalized,
        "capability": capability,
        "timeframe": timeframe,
        "source": result.source,
        "provider_symbol": result.provider_symbol,
        "observed_at": result.observed_at,
        "retrieved_at": result.retrieved_at,
        "warnings": list(result.warnings),
        "records": list(result.records),
    }


def intraday_capability(timeframe: str) -> str:
    """Store slot for one intraday timeframe (e.g. ``ohlcv_4h``).

    The provider only offers the ``ohlcv`` capability, but the last-good store is
    keyed by symbol+capability alone: saving a 4H series in the daily slot would
    hand every daily consumer 4H bars under the wrong label. The intraday series
    therefore gets its own slot and its own timeframe tag.
    """
    return f"ohlcv_{timeframe.strip().lower()}"


def fetch_intraday_snapshot(symbol: str, timeframe: str = "4H", points: int = 60,
                              blocking: bool = False) -> dict[str, Any] | None:
    """Live intraday bars, persisted in their own slot (see ``intraday_capability``)."""
    provider = _provider()
    normalized = symbol.strip().upper()
    if provider is None or not is_live_symbol(normalized):
        return None
    request = ProviderRequest(symbol=normalized, capability="ohlcv", timeframe=timeframe, points=points)
    try:
        try:
            result = provider.fetch(request, blocking=blocking)
        except TypeError:
            result = provider.fetch(request)
    except ProviderError as exc:
        logger.warning("live intraday fetch failed symbol=%s timeframe=%s code=%s", normalized, timeframe, exc.code)
        store.record_last_good_error(normalized, intraday_capability(timeframe), exc.code)
        return None
    store.save_last_good(normalized, intraday_capability(timeframe), result, timeframe=timeframe)
    return {
        "symbol": normalized,
        "capability": intraday_capability(timeframe),
        "timeframe": timeframe.upper(),
        "source": result.source,
        "provider_symbol": result.provider_symbol,
        "observed_at": result.observed_at,
        "retrieved_at": result.retrieved_at,
        "warnings": list(result.warnings),
        "records": list(result.records),
    }


def cached_intraday_snapshot(symbol: str, timeframe: str = "4H", points: int = 60) -> dict[str, Any] | None:
    """Stored intraday bars for this timeframe, without touching the provider."""
    return cached_snapshot(symbol, intraday_capability(timeframe), timeframe=timeframe, points=points)


def cached_snapshot(symbol: str, capability: str, timeframe: str = "1D", points: int = 90) -> dict[str, Any] | None:
    """The stored last-good snapshot, without touching the provider.

    ``fetch_live_snapshot`` can block for up to a minute inside the request: the
    Twelve Data adapter paces the free tier client-side (7 calls/min) and
    *sleeps* until a slot frees. Views that only need a current quote — the
    scorecard header, for one — read last-good first and never queue behind the
    limiter. Returns None when nothing has been stored yet.
    """
    payload = store.load_last_good(symbol.strip().upper(), capability)
    if not payload or not payload.get("records"):
        return None
    # A cached series may only be served for the timeframe it was recorded at.
    if not store.last_good_matches_timeframe(payload, timeframe):
        return None
    try:
        records = [
            ProviderRecord(
                timestamp=datetime.fromisoformat(record["timestamp"]),
                open=record["open"], high=record["high"], low=record["low"],
                close=record["close"], volume=record.get("volume"),
            )
            for record in payload["records"][-points:]
        ]
        return {
            "symbol": payload.get("symbol") or symbol.strip().upper(),
            "capability": capability,
            "timeframe": timeframe,
            "source": payload.get("source"),
            "provider_symbol": payload.get("provider_symbol"),
            "observed_at": datetime.fromisoformat(payload["observed_at"]),
            "retrieved_at": datetime.fromisoformat(payload["retrieved_at"]),
            "warnings": list(payload.get("warnings") or []),
            "records": records,
        }
    except (KeyError, TypeError, ValueError):  # A malformed cache entry must not break the view.
        logger.warning("discarding unreadable last-good cache symbol=%s capability=%s", symbol, capability)
        return None


def _freshness_seconds(snapshot: dict[str, Any]) -> int:
    observed: datetime = snapshot["observed_at"]
    retrieved: datetime = snapshot["retrieved_at"]
    return max(0, int((retrieved - observed).total_seconds()))


def _stale_threshold_seconds(timeframe: str) -> int:
    override = config.STALE_AFTER_SECONDS
    if override and override > 0:
        return int(override)
    return _STALE_MULTIPLIER * _TIMEFRAME_SECONDS.get(timeframe.upper(), 86400)


def _is_stale(snapshot: dict[str, Any]) -> bool:
    """Stale = age of the observation vs the DATA_SPEC 6×timeframe policy."""
    observed: datetime = snapshot["observed_at"]
    if observed.tzinfo is None:  # Defensive: canonical payloads are tz-aware.
        observed = observed.replace(tzinfo=timezone.utc)
    timeframe = snapshot.get("timeframe", "1D")
    age_seconds = (utcnow() - observed).total_seconds()
    return age_seconds > _stale_threshold_seconds(timeframe)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _ema(values: list[float], period: int) -> float | None:
    if len(values) < period:
        return None
    alpha = 2 / (period + 1)
    ema = sum(values[:period]) / period
    for value in values[period:]:
        ema = alpha * value + (1 - alpha) * ema
    return round(ema, 5)


def render_quote(asset_record: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, Any]:
    """Build a Quote-schema payload from a live snapshot of daily bars."""
    records = snapshot["records"]
    last = records[-1]
    previous = records[-2] if len(records) > 1 else None
    change = last.close - previous.close if previous else 0.0
    change_pct = round(change / previous.close * 100, 4) if previous and previous.close else 0.0
    stale = _is_stale(snapshot)
    day_bars = [record for record in records if record.timestamp.date() == last.timestamp.date()]
    return {
        "instrument_id": asset_record["id"],
        "last_price": round(last.close, 5),
        "change": round(change, 5),
        "change_pct": change_pct,
        "day_open": round(day_bars[0].open, 5) if day_bars else round(last.open, 5),
        "day_high": round(max(record.high for record in day_bars), 5) if day_bars else round(last.high, 5),
        "day_low": round(min(record.low for record in day_bars), 5) if day_bars else round(last.low, 5),
        "previous_close": round(previous.close, 5) if previous else None,
        "currency": asset_record["currency"],
        "market_state": "provider_last_close",
        "source": snapshot["source"],
        "provider_symbol": snapshot["provider_symbol"],
        "observed_at": _iso(snapshot["observed_at"]),
        "retrieved_at": _iso(snapshot["retrieved_at"]),
        "timezone": "UTC",
        "status": "stale" if stale else "live",
        "freshness_seconds": _freshness_seconds(snapshot),
        "is_delayed": False,
        "is_stale": stale,
        "quality_flags": list(snapshot["warnings"]),
        "license_scope": "internal-display",
        "data_class": "observed",
    }


def render_chart(asset_record: dict[str, Any], timeframe: str, snapshot: dict[str, Any]) -> dict[str, Any]:
    """Build a ChartResponse-compatible payload from a live snapshot."""
    stale = _is_stale(snapshot)
    bars = [
        {
            "instrument_id": asset_record["id"],
            "source": snapshot["source"],
            "provider_symbol": snapshot["provider_symbol"],
            "observed_at": record.timestamp.isoformat(),
            "retrieved_at": _iso(snapshot["retrieved_at"]),
            "timezone": "UTC",
            "status": "stale" if stale else "live",
            "is_stale": stale,
            "is_delayed": False,
            "quality_flags": list(snapshot["warnings"]),
            "license_scope": "internal-display",
            "data_class": "observed",
            "timestamp": record.timestamp.isoformat(),
            "timeframe": timeframe.upper(),
            "open": round(record.open, 5),
            "high": round(record.high, 5),
            "low": round(record.low, 5),
            "close": round(record.close, 5),
            "volume": record.volume,
        }
        for record in snapshot["records"]
    ]
    closes = [record.close for record in snapshot["records"]]
    return {
        "symbol": asset_record["symbol"],
        "timeframe": timeframe.upper(),
        "bars": bars,
        "source": snapshot["source"],
        "status": "stale" if stale else "live",
        "overlays": {"ema20": _ema(closes, 20), "ema50": _ema(closes, 50), "ema200": _ema(closes, 200)},
    }
