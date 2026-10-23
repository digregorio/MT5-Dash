"""Options intelligence layer (Phase 7 + 7b): Put-Call Ratio (5-day MA).

Fixture-first with a live upgrade path:

- **Live (Tradier):** when ``OPTIONS_API_KEY`` is configured, the daily
  put/call volume snapshot for the nearest active expiry is collected once per
  session into the durable PCR store (``data/store/pcr_history/``). The series
  builds up day by day — it is never backfilled or interpolated.
- **Fixture:** the golden fixture ``put_call_ratio.json`` replicates the
  reference dashboard curve for GOLD (prints/put-callratio.png). It is served
  whenever no live provider is enabled, and as a labeled fallback when a live
  provider is enabled but has no stored observations yet.

Missing symbols are missing: the service never invents volumes for assets
without an options market mapping (DATA_SPEC §4). Sandbox keys serve delayed
data and are labeled ``delayed`` — never ``live``.
"""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import config
from data import history as history_store
from providers.options_provider import TradierOptionsAdapter, YahooOptionsAdapter
from providers.cot import ProviderError

logger = logging.getLogger(__name__)
UTC = timezone.utc
_FIXTURE_RETRIEVED_AT = datetime(2026, 9, 7, 14, 30, tzinfo=UTC)

_FIXTURE_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "contracts" / "v1" / "put_call_ratio.json"
# Reference calibration captured from the 2026-09-16 dashboard screenshots: the
# PCR page's plotted 5-day MA and the Net Options Volume page's per-session
# spread for GOLD (= the GLD option book). Real live collection appends to both.
_REFERENCE_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "contracts" / "v1" / "options_volume_reference.json"
REFERENCE_SOURCE = "Reference dashboard calibration (prints/NEW prints, 2026-09-16)"
# The frozen Put & Call Walls capture (SPY, 21/10): the page's own wall lists
# plus the 131-strike open-interest curve its chart publishes in the
# accessibility table (decoded by scripts/extract_crowd_reference.py).
_CAPTURE_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "crowd_reference" / "walls.json"

# Symbols with an options-market mapping in the fixture. Anything else is
# reported as missing — never synthesized.
# SPX500 first: it is the instrument the reference's own PCR page selects.
OPTIONS_COVERAGE = ("SPX500", "XAUUSD", "USOIL", "SPY", "GLD")

SOURCE = "Development options fixture"
LIVE_SOURCE = "Tradier options market data"
METHOD_NOTE = (
    "PCR = put volume / call volume per session; the displayed line is the "
    "5-day simple moving average. Bearish zone above the High Put Volume "
    "threshold, bullish zone below the High Call Volume threshold. No live "
    "options provider is connected; values are labeled development fixtures."
)
LIVE_METHOD_NOTE = (
    "PCR = put volume / call volume per session; the displayed line is the "
    "5-day simple moving average. Bearish zone above the High Put Volume "
    "threshold, bullish zone below the High Call Volume threshold. Volumes "
    "come from the nearest active expiry on the Tradier chain snapshot, "
    "collected once per session into the durable store — the 5-day MA builds "
    "up as sessions accumulate and is never backfilled."
)

_ADAPTER: TradierOptionsAdapter | None = None
_ADAPTER_PROBE_OK: bool | None = None
_ADAPTER_PROBE_FAILED_AT: float | None = None
# A failed probe (Yahoo crumb handshake is flaky) must not disable collection
# for the rest of the process: retry the probe after this long instead.
_ADAPTER_PROBE_RETRY_SECONDS = 1800.0


def options_provider_enabled() -> bool:
    """True when an options key is configured and the provider answers."""
    return _adapter() is not None


def reset_options_state() -> None:
    """Test hook: forget cached adapter/probe state."""
    global _ADAPTER, _ADAPTER_PROBE_OK, _ADAPTER_PROBE_FAILED_AT
    _ADAPTER = None
    _ADAPTER_PROBE_OK = None
    _ADAPTER_PROBE_FAILED_AT = None
    _WALLS_CHAIN_CACHE.clear()


def _adapter():
    """Probe-gated lazy adapter build (same pattern as the COT service).

    Tradier first when a key is configured (the licensed path), otherwise the
    keyless Yahoo chain, whose volumes are real but delayed. When neither
    answers, the labeled reference calibration backs the pages.
    """
    global _ADAPTER, _ADAPTER_PROBE_OK, _ADAPTER_PROBE_FAILED_AT
    if _ADAPTER is not None:
        return _ADAPTER
    if _ADAPTER_PROBE_OK is False:
        import time as _time

        if (_ADAPTER_PROBE_FAILED_AT is None
                or _time.monotonic() - _ADAPTER_PROBE_FAILED_AT < _ADAPTER_PROBE_RETRY_SECONDS):
            return None
        _ADAPTER_PROBE_OK = None  # retry window elapsed: probe again
    proxy = config.OPTIONS_PROXY_MAP.get("SPY", "SPY")
    # `OPTIONS_PROVIDER` names the live source ("tradier" keyed, "yahoo" keyless,
    # anything else = fixtures only), so a test run or an offline machine never
    # reaches the network by accident: the default stays the keyed provider and
    # falls back to the labeled calibration when no key is configured.
    provider = (config.OPTIONS_PROVIDER or "tradier").strip().lower()
    keyed = bool(config.OPTIONS_API_KEY and config.OPTIONS_API_KEY.strip())
    try:
        if provider == "tradier" and keyed:
            adapter = TradierOptionsAdapter(
                api_key=config.OPTIONS_API_KEY,
                environment=config.OPTIONS_ENV,
                retry_attempts=config.RETRY_ATTEMPTS,
            )
            adapter.health_probe(proxy)
        elif provider == "yahoo":
            adapter = YahooOptionsAdapter(max_expirations=config.OPTIONS_MAX_EXPIRATIONS)
            adapter.health_probe(proxy)
        else:
            _ADAPTER_PROBE_OK = False
            return None
        _ADAPTER = adapter
        _ADAPTER_PROBE_OK = True
        _ADAPTER_PROBE_FAILED_AT = None
        return _ADAPTER
    except ProviderError as exc:
        import time as _time

        logger.warning("options provider unavailable: %s", exc.code)
        _ADAPTER_PROBE_OK = False
        _ADAPTER_PROBE_FAILED_AT = _time.monotonic()
        return None


def _adapter_environment(adapter) -> str:
    """Environment label of an adapter (Tradier hides it behind `_environment`)."""
    if adapter is None:
        return ""
    return str(getattr(adapter, "environment", None) or getattr(adapter, "_environment", "") or "")


def _delayed_warning(adapter) -> str:
    """The delayed-data warning code of an adapter's own environment."""
    return "provider.sandbox_delayed_data" if _adapter_environment(adapter) == "sandbox" else "provider.delayed_public_quotes"


def _load_fixture() -> dict[str, Any]:
    with _FIXTURE_PATH.open(encoding="utf-8") as handle:
        return json.load(handle)


def _load_reference() -> dict[str, Any]:
    """Reference calibration captured from the 2026-09-16 dashboard prints."""
    try:
        with _REFERENCE_PATH.open(encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError):
        return {"symbols": {}, "thresholds": {}}


def _reference_calibration(symbol_upper: str) -> dict[str, Any] | None:
    """Reference thresholds + series for a symbol, or None when it has none."""
    reference = _load_reference()
    entry = (reference.get("symbols") or {}).get(symbol_upper)
    if entry is None:
        return None
    thresholds = {**(reference.get("thresholds") or {}), **(entry.get("thresholds") or {})}
    return {
        "entry": entry,
        "thresholds": thresholds,
        "high_put": float(thresholds["high_put_volume"]),
        "high_call": float(thresholds["high_call_volume"]),
    }


def _trailing_mean(values: dict[str, float], day: str, window: int = 5) -> float | None:
    """Mean of the trailing window ending on `day`; None until it is full."""
    known = sorted(date for date in values if date <= day)
    if len(known) < window:
        return None
    return round(sum(values[date] for date in known[-window:]) / window, 4)


# Provisional thresholds for a symbol the reference calibration does not cover:
# the reference's own GOLD levels. They are labeled `thresholds_basis` in the
# payload, so a provisional band is never mistaken for a captured one.
_DEFAULT_THRESHOLDS = {"high_put_volume": 0.77, "high_call_volume": 0.42}
# With a single collected session there is no 5-day average to place against
# those levels, so the book's own majority carries the zone (a 5 p.p. band around
# a flat book is neutral). It is replaced by the threshold rule as soon as five
# live sessions accumulate.
_MAJORITY_BAND_PCT = 5.0


def _majority_zone(put_volume: int | None, call_volume: int | None) -> str | None:
    if not put_volume or not call_volume:
        return None
    put_share = put_volume / (put_volume + call_volume) * 100
    if put_share >= 50 + _MAJORITY_BAND_PCT:
        return "bearish"
    if put_share <= 50 - _MAJORITY_BAND_PCT:
        return "bullish"
    return "neutral"


def _live_only_put_call_ratio(symbol_upper: str) -> dict:
    """Live-only PCR for a symbol with an options proxy but no calibration."""
    rows = _live_rows(symbol_upper)
    if not rows:
        raise KeyError(symbol_upper)
    values = {
        str(row["date"]): round(int(row["put_volume"]) / int(row["call_volume"]), 4)
        for row in rows if int(row.get("call_volume") or 0) > 0
    }
    series = []
    for row in rows:
        day = str(row["date"])
        if day not in values:
            continue
        ma = _trailing_mean(values, day, 5)
        series.append({
            "date": day,
            "put_volume": int(row["put_volume"]),
            "call_volume": int(row["call_volume"]),
            "pcr_raw": values[day],
            "pcr_5d_ma": ma,
            "sentiment_zone": _zone(ma, _DEFAULT_THRESHOLDS["high_put_volume"], _DEFAULT_THRESHOLDS["high_call_volume"])
            or _majority_zone(int(row["put_volume"]), int(row["call_volume"])),
        })
    if not series:
        raise KeyError(symbol_upper)
    statuses = {str(row.get("status", "live")) for row in rows}
    status = "delayed" if "delayed" in statuses else "live"
    latest = series[-1]
    adapter = _adapter()
    warnings: list[str] = []
    if status == "delayed":
        warnings.append(_delayed_warning(adapter))
    if len(rows) < 5:
        warnings.append("history_building.5d_ma_pending")
    return {
        "symbol": symbol_upper,
        "underlying_symbol": config.OPTIONS_PROXY_MAP.get(symbol_upper, symbol_upper),
        "underlying_type": "listed_options",
        "console_symbol": symbol_upper,
        "status": status,
        "retrieved_at": datetime.now(tz=UTC).isoformat(),
        "thresholds": dict(_DEFAULT_THRESHOLDS),
        "thresholds_basis": "reference default (no captured calibration for this symbol)",
        "series": series,
        "current_sentiment": latest["sentiment_zone"] or "insufficient_data",
        "latest_pcr_5d_ma": latest["pcr_5d_ma"],
        "provider": {
            "name": adapter.name if adapter is not None else None,
            "environment": _adapter_environment(adapter) or "public",
            "underlying": config.OPTIONS_PROXY_MAP.get(symbol_upper),
            "history_rows": len(rows),
        },
        "warnings": warnings,
        "source": "Option chain of the symbol's proxy (live collection)",
        "method_note": REFERENCE_METHOD_NOTE,
        "reference_window": [series[0]["date"], latest["date"]],
    }


def _reference_daily_values(symbol_upper: str, reference: dict[str, Any]) -> tuple[dict[str, float], dict[str, tuple[int, int]]]:
    """Daily PCR per session plus the volumes we really collected.

    The reference page publishes its own 5-day average, not the daily ratios, so
    its rows enter the series as the published value. Sessions collected live
    (Tradier/Yahoo chain of the symbol's proxy) carry the true daily ratio —
    put/call volume — and take precedence on their own date. The plotted line is
    then the trailing 5-session mean of that merged series, which after five live
    sessions is the platform's own measurement end to end.
    """
    values: dict[str, float] = {str(date): float(value) for date, value in reference["entry"].get("pcr_5d_ma") or []}
    volumes: dict[str, tuple[int, int]] = {}
    # Measured sessions only take precedence while a provider is actually able
    # to collect them. With no adapter (no key, fixture/offline run, test suite)
    # the durable store is earlier state left behind by another run or machine:
    # letting it overwrite the published calibration here is what made the page
    # non-reproducible (D1). The documented fallback then applies — the labeled
    # reference calibration backs the page unchanged.
    if _adapter() is None:
        return values, volumes
    for row in history_store.load_pcr_series(symbol_upper):
        call = int(row.get("call_volume") or 0)
        if call <= 0:
            continue
        put = int(row.get("put_volume") or 0)
        values[str(row["date"])] = round(put / call, 4)
        volumes[str(row["date"])] = (put, call)
    return values, volumes


def _zone(pcr: float | None, high_put: float, high_call: float) -> str | None:
    if pcr is None:
        return None
    if pcr >= high_put:
        return "bearish"
    if pcr <= high_call:
        return "bullish"
    return "neutral"


def _enrich(rows: list[dict[str, Any]], high_put: float, high_call: float) -> list[dict[str, Any]]:
    """Attach the 5-day SMA and zone; rows before the window fills stay null.

    A partial window is never averaged: the leading points carry ``None`` so
    the UI can render the gap honestly.
    """
    out: list[dict[str, Any]] = []
    for index, row in enumerate(rows):
        if index < 4:
            ma = None
        else:
            window = rows[index - 4 : index + 1]
            ma = round(sum(item["pcr_raw"] for item in window) / 5, 4)
        out.append({
            "date": row["date"],
            "put_volume": int(row["put_volume"]),
            "call_volume": int(row["call_volume"]),
            "pcr_raw": round(float(row["pcr_raw"]), 4),
            "pcr_5d_ma": ma,
            "sentiment_zone": _zone(ma, high_put, high_call),
        })
    return out


def _parse_row(row: list) -> dict[str, Any]:
    date, put_volume, call_volume, pcr_raw = row
    return {
        "date": date,
        "put_volume": int(put_volume),
        "call_volume": int(call_volume),
        "pcr_raw": round(float(pcr_raw), 4),
    }


def _expand_series(rows: list[list]) -> list[dict[str, Any]]:
    """Fixture rows may be sparse anchors; interpolate daily between them."""
    parsed = [_parse_row(row) for row in rows]
    if len(parsed) < 2:
        return parsed
    out: list[dict[str, Any]] = []
    for index, current in enumerate(parsed[:-1]):
        nxt = parsed[index + 1]
        start = datetime.strptime(current["date"], "%Y-%m-%d").date()
        end = datetime.strptime(nxt["date"], "%Y-%m-%d").date()
        span = max(1, (end - start).days)
        for offset in range(span):
            day = start + timedelta(days=offset)
            weight = offset / span
            out.append({
                "date": day.isoformat(),
                "put_volume": int(round(current["put_volume"] + (nxt["put_volume"] - current["put_volume"]) * weight)),
                "call_volume": int(round(current["call_volume"] + (nxt["call_volume"] - current["call_volume"]) * weight)),
                "pcr_raw": round(current["pcr_raw"] + (nxt["pcr_raw"] - current["pcr_raw"]) * weight, 4),
            })
    out.append(parsed[-1])
    return out


def _collect_today(adapter, symbol_upper: str) -> dict[str, Any] | None:
    """Fetch today's put/call snapshot for the symbol's proxy (best effort)."""
    proxy = config.OPTIONS_PROXY_MAP.get(symbol_upper)
    if proxy is None:
        return None
    try:
        try:
            return adapter.daily_put_call_volume(proxy, max_expirations=config.OPTIONS_PCR_EXPIRATIONS)
        except TypeError:
            return adapter.daily_put_call_volume(proxy)
    except ProviderError as exc:
        logger.warning("pcr collect failed %s: %s", symbol_upper, exc.code)
        return None


# One frozen put/call book per symbol (``scripts/snapshot_options_books.py``
# output), the options counterpart of ``providers.sentiment.freeze_adapters``:
# the live harnesses measure against it. The worker merges the chain's intraday
# point into the store, so an unfrozen read let two harness runs an hour apart
# flip one crowd cell (D-12, D-45).
_FROZEN_BOOKS: dict[str, list[dict[str, Any]]] | None = None


def freeze_options_books(book: dict[str, Any]) -> None:
    """Make every read serve ``book``'s rows instead of the store.

    A symbol the book does not carry reads as no observation at all, so the
    crowd card falls back to the retail book exactly as a failed chain does —
    deterministically, instead of on whichever point the worker merged last.
    """
    global _FROZEN_BOOKS
    _FROZEN_BOOKS = {
        str(symbol): [dict(row) for row in (entry.get("rows") or [])]
        for symbol, entry in (book.get("books") or {}).items()
    }


def _live_rows(symbol_upper: str) -> list[dict[str, Any]]:
    """Read collected observations; refresh belongs to the detached worker."""
    if _FROZEN_BOOKS is not None:
        return [dict(row) for row in _FROZEN_BOOKS.get(symbol_upper, [])]
    adapter = _adapter()
    if adapter is None:
        return []
    return history_store.load_pcr_series(symbol_upper)


def get_put_call_ratio(
    symbol: str,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict:
    """Serve the PCR series with the 5-day SMA and sentiment zones.

    Live store first (Tradier, once configured); the labeled golden fixture
    backs fixture mode and the empty-store case. Unknown symbols raise
    KeyError (endpoint → 404).
    """
    symbol_upper = symbol.strip().upper()
    if _reference_calibration(symbol_upper) is not None:
        return _reference_put_call_ratio(symbol_upper, start_date, end_date)
    fixture = _load_fixture()
    entry = fixture["symbols"].get(symbol_upper)
    if entry is None:
        if symbol_upper in config.OPTIONS_PROXY_MAP:
            payload = _live_only_put_call_ratio(symbol_upper)
            series = payload["series"]
            if start_date:
                series = [point for point in series if point["date"] >= start_date]
            if end_date:
                series = [point for point in series if point["date"] <= end_date]
            if not series:
                raise KeyError(symbol_upper)
            payload = {**payload, "series": series}
            return payload
        raise KeyError(symbol_upper)

    defaults = fixture["defaults"]
    thresholds = entry.get("thresholds", defaults["thresholds"])
    high_put = float(thresholds["high_put_volume"])
    high_call = float(thresholds["high_call_volume"])

    warnings: list[str] = []
    live_rows = _live_rows(symbol_upper)
    adapter = _adapter()
    if live_rows:
        series_rows = [
            {
                "date": row["date"],
                "put_volume": int(row["put_volume"]),
                "call_volume": int(row["call_volume"]),
                "pcr_raw": round(row["put_volume"] / row["call_volume"], 4) if row.get("call_volume") else 0.0,
            }
            for row in live_rows
        ]
        statuses = {str(row.get("status", "live")) for row in live_rows}
        status = "live" if statuses == {"live"} else ("delayed" if "delayed" in statuses else "live")
        source = LIVE_SOURCE
        method_note = LIVE_METHOD_NOTE
        if status == "delayed":
            warnings.append("provider.sandbox_delayed_data")
        if len(series_rows) < 5:
            warnings.append("history_building.5d_ma_pending")
    else:
        if adapter is not None:
            warnings.append("live_provider_no_observations.showing_labeled_fixture")
        series_rows = _expand_series(entry["series"])
        status = "fixture"
        source = SOURCE
        method_note = METHOD_NOTE

    series = _enrich(series_rows, high_put, high_call)
    if start_date:
        series = [point for point in series if point["date"] >= start_date]
    if end_date:
        series = [point for point in series if point["date"] <= end_date]
    if not series:
        raise KeyError(symbol_upper)

    latest = series[-1]
    ma = latest["pcr_5d_ma"]
    sentiment = ma if isinstance(ma, float) else None
    current = latest["sentiment_zone"] or "insufficient_data"
    provider_info = None
    if adapter is not None:
        provider_info = {
            "name": adapter.name,
            "environment": _adapter_environment(adapter) or "public",
            "underlying": config.OPTIONS_PROXY_MAP.get(symbol_upper, entry["underlying_symbol"]),
            "history_rows": len(live_rows),
        }
    return {
        "symbol": symbol_upper,
        "underlying_symbol": entry["underlying_symbol"],
        "underlying_type": entry["underlying_type"],
        "status": status,
        "retrieved_at": datetime.now(tz=UTC).isoformat() if live_rows else _FIXTURE_RETRIEVED_AT.isoformat(),
        "thresholds": {"high_put_volume": high_put, "high_call_volume": high_call},
        "series": series,
        "current_sentiment": current,
        "latest_pcr_5d_ma": sentiment,
        "provider": provider_info,
        "warnings": warnings,
        "source": source,
        "method_note": method_note,
    }


REFERENCE_METHOD_NOTE = (
    "PCR = put volume / call volume; the displayed line is its 5-day simple "
    "moving average, exactly the curve the reference page plots. The history is "
    "the reference calibration captured on 2026-09-16; every session collected "
    "live appends real chain volumes for the symbol's proxy and overrides the "
    "calibration on its own date, so the window fills with measured data day by "
    "day. Bearish zone at or above the High Put threshold, bullish at or below "
    "the High Call threshold."
)


def _reference_put_call_ratio(
    symbol_upper: str,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict:
    """PCR page built on the reference calibration plus the live store."""
    reference = _reference_calibration(symbol_upper)
    assert reference is not None
    high_put, high_call = reference["high_put"], reference["high_call"]
    warnings: list[str] = []
    live_rows = _live_rows(symbol_upper)
    values, volumes = _reference_daily_values(symbol_upper, reference)
    # The reference's own rows ARE the 5-day average (that is what its page plots),
    # so they are served as published — re-averaging them would flatten the curve
    # twice. Only the sessions collected live are averaged here, over the merged
    # series, until five of them make the window fully measured.
    published = {str(date) for date, _ in reference["entry"].get("pcr_5d_ma") or []}
    series = []
    for day in sorted(values):
        put_volume, call_volume = volumes.get(day, (None, None))
        ma = round(values[day], 4) if day in published else _trailing_mean(values, day, 5)
        series.append({
            "date": day,
            "put_volume": put_volume,
            "call_volume": call_volume,
            "pcr_raw": round(values[day], 4) if (put_volume is not None) else None,
            "pcr_5d_ma": ma,
            "sentiment_zone": _zone(ma, high_put, high_call),
        })
    statuses = {str(row.get("status", "live")) for row in live_rows}
    adapter_now = _adapter()
    if live_rows:
        status = "delayed" if "delayed" in statuses else "live"
        if status == "delayed":
            warnings.append(_delayed_warning(adapter_now))
        if len(live_rows) < 5:
            warnings.append("history_building.5d_ma_pending")
        source = "Option chain of the symbol's proxy (live collection) + reference calibration"
    else:
        status = "fixture"
        # Only worth flagging when a provider IS configured but produced nothing;
        # with no provider at all the calibration is the configured source.
        if adapter_now is not None:
            warnings.append("live_provider_no_observations.showing_labeled_fixture")
        source = REFERENCE_SOURCE
    if start_date:
        series = [point for point in series if point["date"] >= start_date]
    if end_date:
        series = [point for point in series if point["date"] <= end_date]
    if not series:
        raise KeyError(symbol_upper)
    latest = series[-1]
    ma = latest["pcr_5d_ma"]
    entry = reference["entry"]
    adapter = _adapter()
    provider_info = None
    if adapter is not None:
        provider_info = {
            "name": adapter.name,
            "environment": _adapter_environment(adapter) or "public",
            "underlying": config.OPTIONS_PROXY_MAP.get(symbol_upper),
            "history_rows": len(live_rows),
            "expirations": (live_rows[-1].get("expirations") if live_rows else None),
        }
    return {
        "symbol": symbol_upper,
        "underlying_symbol": entry.get("underlying_symbol", "GLD"),
        "underlying_type": entry.get("underlying_type", "etf_options"),
        "console_symbol": entry.get("console_symbol"),
        "status": status,
        "retrieved_at": datetime.now(tz=UTC).isoformat() if live_rows else _FIXTURE_RETRIEVED_AT.isoformat(),
        "thresholds": {"high_put_volume": high_put, "high_call_volume": high_call},
        "series": series,
        "current_sentiment": latest["sentiment_zone"] or "insufficient_data",
        "latest_pcr_5d_ma": ma,
        "provider": provider_info,
        "warnings": warnings,
        "source": source,
        "method_note": REFERENCE_METHOD_NOTE,
        "reference_window": [series[0]["date"], series[-1]["date"]],
    }


# --- Net options volume (prints/NEW prints/NetOptionsVolume.png) ----------------

NET_VOLUME_NOTE = "Note: Put-Call volume updates around 4-5 AM EST daily"
NET_VOLUME_METHOD = (
    "Net options volume is (call − put) / (call + put) of one session's chain "
    "volume for the symbol's option proxy: positive (blue) means call volume "
    "dominates, negative (red) means put volume does. The history is the "
    "reference calibration captured on 2026-09-16; live sessions append measured "
    "volumes."
)


def get_net_options_volume(symbol: str) -> dict:
    """Net options volume page (call − put volume spread) for the reference layout."""
    symbol_upper = symbol.strip().upper()
    reference = _reference_calibration(symbol_upper)
    if reference is None:
        # No captured calibration: the live sessions are the whole series.
        live_only = _live_rows(symbol_upper)
        if not live_only:
            raise KeyError(symbol_upper)
        series = []
        for row in live_only:
            call = int(row.get("call_volume") or 0)
            put = int(row.get("put_volume") or 0)
            if call + put <= 0:
                continue
            value = round((call - put) / (call + put), 4)
            series.append({
                "date": str(row["date"]),
                "net_volume_spread": value,
                "zone": "bullish" if value > 0 else "bearish" if value < 0 else "neutral",
                "put_volume": put,
                "call_volume": call,
            })
        if not series:
            raise KeyError(symbol_upper)
        latest = series[-1]
        statuses = {str(row.get("status", "live")) for row in live_only}
        return {
            "symbol": symbol_upper,
            "console_symbol": symbol_upper,
            "underlying_symbol": config.OPTIONS_PROXY_MAP.get(symbol_upper, symbol_upper),
            "underlying_type": "listed_options",
            "status": "delayed" if "delayed" in statuses else "live",
            "retrieved_at": datetime.now(tz=UTC).isoformat(),
            "series": series,
            "latest": latest,
            "latest_net_volume_spread": latest["net_volume_spread"],
            "live_sessions": len(series),
            "note": NET_VOLUME_NOTE,
            "source": "Option chain of the symbol's proxy (live collection)",
            "method_note": NET_VOLUME_METHOD,
        }
    entry = reference["entry"]
    rows: dict[str, float] = {str(date): float(value) for date, value in entry.get("net_spread") or []}
    volumes: dict[str, tuple[int, int]] = {}
    live_rows = _live_rows(symbol_upper)
    if not rows and not live_rows:
        # A calibration can carry the PCR curve alone (SPX500 was captured from
        # the Put-Call Ratio page, which does not print the net-volume spread):
        # there is nothing to plot yet, so say so instead of serving 0.0.
        raise KeyError(symbol_upper)
    for row in live_rows:
        call = int(row.get("call_volume") or 0)
        put = int(row.get("put_volume") or 0)
        if call + put <= 0:
            continue
        rows[str(row["date"])] = round((call - put) / (call + put), 4)
        volumes[str(row["date"])] = (put, call)
    series = []
    for day in sorted(rows):
        value = rows[day]
        put_volume, call_volume = volumes.get(day, (None, None))
        series.append({
            "date": day,
            "net_volume_spread": round(value, 4),
            "zone": "bullish" if value > 0 else "bearish" if value < 0 else "neutral",
            "put_volume": put_volume,
            "call_volume": call_volume,
        })
    if not series:
        raise KeyError(symbol_upper)
    statuses = {str(row.get("status", "live")) for row in live_rows}
    status = ("delayed" if "delayed" in statuses else "live") if live_rows else "fixture"
    latest = series[-1]
    return {
        "symbol": symbol_upper,
        "console_symbol": entry.get("console_symbol"),
        "underlying_symbol": entry.get("underlying_symbol", "GLD"),
        "underlying_type": entry.get("underlying_type", "etf_options"),
        "status": status,
        "retrieved_at": datetime.now(tz=UTC).isoformat() if live_rows else _FIXTURE_RETRIEVED_AT.isoformat(),
        "series": series,
        "latest": latest,
        "latest_net_volume_spread": latest["net_volume_spread"],
        "live_sessions": len(live_rows),
        "note": NET_VOLUME_NOTE,
        "source": (
            "Option chain of the symbol's proxy (live collection) + reference calibration"
            if live_rows else REFERENCE_SOURCE
        ),
        "method_note": NET_VOLUME_METHOD,
    }


# --- Net options positioning (prints/NetOptions.png) ---------------------------

def get_options_positioning(symbol: str) -> dict:
    """Net options positioning card backing the NetOptions reference view."""
    symbol_upper = symbol.strip().upper()
    fixture = _load_fixture()
    entry = fixture["symbols"].get(symbol_upper)
    if entry is None:
        raise KeyError(symbol_upper)
    thresholds = entry.get("thresholds", fixture["defaults"]["thresholds"])
    high_put = float(thresholds["high_put_volume"])
    high_call = float(thresholds["high_call_volume"])

    live_rows = _live_rows(symbol_upper)
    if live_rows:
        window = live_rows[-5:]
        call_volume = sum(int(row["call_volume"]) for row in window)
        put_volume = sum(int(row["put_volume"]) for row in window)
        total = call_volume + put_volume
        ma = round(sum(row["put_volume"] / row["call_volume"] for row in window) / len(window), 4) if len(window) >= 5 and call_volume else None
        statuses = {str(row.get("status", "live")) for row in window}
        status = "live" if statuses == {"live"} else ("delayed" if "delayed" in statuses else "live")
        source = LIVE_SOURCE
        note = "Derived from the provider PCR store (5-session window); not a vendor positioning report."
    else:
        series = _expand_series(entry["series"])
        window = series[-5:]
        call_volume = sum(row["call_volume"] for row in window)
        put_volume = sum(row["put_volume"] for row in window)
        total = call_volume + put_volume
        ma = round(sum(row["pcr_raw"] for row in window) / len(window), 4)
        status = "fixture"
        source = SOURCE
        note = "Derived from the labeled PCR fixture volumes (5-session window); not a vendor positioning report."

    positioning = {
        "underlying_symbol": config.OPTIONS_PROXY_MAP.get(symbol_upper, entry["underlying_symbol"]),
        "window": f"last_{len(window)}_sessions",
        "put_volume": put_volume,
        "call_volume": call_volume,
        "put_share_pct": round(put_volume / total * 100, 2) if total else None,
        "call_share_pct": round(call_volume / total * 100, 2) if total else None,
        "net_pcr": round(put_volume / call_volume, 4) if call_volume else None,
        "pcr_5d_ma": ma,
        "sentiment_zone": _zone(ma, high_put, high_call),
        "thresholds": {"high_put_volume": high_put, "high_call_volume": high_call},
        "latest_date": window[-1]["date"],
        "derivation_note": note,
    }
    return {
        "symbol": symbol_upper,
        "status": status,
        "retrieved_at": datetime.now(tz=UTC).isoformat() if live_rows else _FIXTURE_RETRIEVED_AT.isoformat(),
        "source": source,
        "positioning": positioning,
        "method_note": LIVE_METHOD_NOTE if live_rows else METHOD_NOTE,
    }


# --- Put & Call Walls (per-strike open interest) --------------------------------
#
# The reference's "Crowd Sentiment" group lists Put & Call Walls beside the two
# volume pages. No print of it was captured, so the page is built from the chain
# itself and says so: a wall is a strike where open contracts pile up, which is
# where option writers carry exposure.

WALLS_WINDOW_PCT = 0.15
WALLS_LEVELS = 3
# Reading open interest costs one chain request per expiration. The book moves
# once a session, so a short in-process cache keeps the page from re-reading the
# whole chain on every view (and from hammering a keyless provider).
WALLS_CHAIN_CACHE_SECONDS = 600
_WALLS_CHAIN_CACHE: dict[str, tuple[float, dict]] = {}
WALLS_METHOD = (
    "Open interest is summed per strike over the nearest listed expirations of "
    "the symbol's option proxy. The put wall is the heaviest put open interest at "
    "or below spot, the call wall the heaviest call open interest at or above it; "
    "the level lists rank the strikes on each side. Only strikes within ±15% of "
    "spot are plotted — the wings are too thin to read. The reference page is "
    "captured (SPY, 21/10 16:09: 14 call walls, 10 put walls and its 131-strike "
    "open-interest curve, fixtures/crowd_reference/walls.json) and served "
    "verbatim in `capture`: the capture is evidence, never a calibration — every "
    "live number here is the chain's own, and only the top levels per side are "
    "listed (PARITY_REGISTER D-09)."
)


def _captured_book(symbol_upper: str) -> dict[str, Any] | None:
    """The frozen reference capture of the symbol's walls page, or None.

    Served verbatim beside the live book. The printed lists are the top 14
    calls at/above and the top 10 puts at/below spot — the capture pins spot to
    the 760-770 range (750's calls and 770's puts are the first left out) — and
    the curve is the chart's own accessibility table in strike order, puts
    stored as positive open interest. Evidence, never a calibration.
    """
    try:
        captured = json.loads(_CAPTURE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if captured.get("symbol") != symbol_upper:
        return None
    return {
        "source_page": captured["source_page"],
        "snapshot": captured["snapshot"],
        "symbol": captured["symbol"],
        "call_walls": captured["call_wall"],
        "put_walls": captured["put_wall"],
        "curve": captured["curve"],
        "note": (
            "Frozen capture of the reference page (fixtures/crowd_reference/walls.json): "
            "14 call walls, 10 put walls and the full 131-strike open-interest curve its "
            "chart publishes in the accessibility table. Served verbatim beside the live "
            "book and never mixed into it (PARITY_REGISTER D-09)."
        ),
    }


def _wall_levels(rows: list[dict[str, Any]], spot: float | None, side: str) -> list[dict[str, Any]]:
    """Rank the heaviest strikes of one side, relative to spot."""
    key = f"{side}_oi"
    if spot is None:
        pool = list(rows)
    else:
        pool = [row for row in rows if row["strike"] <= spot] if side == "put" else [row for row in rows if row["strike"] >= spot]
    ranked = sorted(pool, key=lambda row: row[key], reverse=True)
    levels = []
    for row in ranked[:WALLS_LEVELS]:
        if row[key] <= 0:
            continue
        levels.append({
            "strike": row["strike"],
            "open_interest": row[key],
            "volume": row[f"{side}_volume"],
            "distance_pct": None if not spot else round((row["strike"] - spot) / spot * 100, 2),
        })
    return levels


def get_put_call_walls(symbol: str) -> dict:
    """Put & call walls: per-strike open interest around spot for the proxy chain.

    Reads the outstanding book (open interest), not traded volume. Without a
    usable provider the page reports ``disabled``/``error`` with the reason and
    an empty book — a wall is never estimated from the volume calibration the
    other two pages carry.
    """
    symbol_upper = symbol.strip().upper()
    proxy = config.OPTIONS_PROXY_MAP.get(symbol_upper)
    if not proxy:
        raise KeyError(symbol_upper)
    reference = _reference_calibration(symbol_upper)
    console = ((reference or {}).get("entry") or {}).get("console_symbol") or symbol_upper
    payload: dict[str, Any] = {
        "symbol": symbol_upper,
        "console_symbol": console,
        "underlying_symbol": proxy,
        "underlying_type": "listed_options",
        "status": "disabled",
        "retrieved_at": datetime.now(tz=UTC).isoformat(),
        "status_note": "No options provider is configured, so the open-interest book behind this page cannot be read. Nothing is estimated.",
        "spot": None,
        "spot_source": "",
        "window_pct": WALLS_WINDOW_PCT,
        "expirations": 0,
        "strikes": [],
        "put_wall": None,
        "call_wall": None,
        "put_levels": [],
        "call_levels": [],
        "total_put_oi": 0,
        "total_call_oi": 0,
        "put_call_oi_ratio": None,
        "capture": _captured_book(symbol_upper),
        "source": "Option chain of the symbol's proxy (open interest, live collection)",
        "method_note": WALLS_METHOD,
        "warnings": [],
    }
    adapter = _adapter()
    if adapter is None:
        return payload
    try:
        cached = _WALLS_CHAIN_CACHE.get(proxy)
        if cached and time.monotonic() - cached[0] < WALLS_CHAIN_CACHE_SECONDS:
            chain = cached[1]
        else:
            chain = adapter.strike_open_interest(proxy, max_expirations=config.OPTIONS_WALL_EXPIRATIONS)
            _WALLS_CHAIN_CACHE[proxy] = (time.monotonic(), chain)
    except ProviderError as exc:
        payload["status"] = "error"
        payload["status_note"] = f"The {proxy} option chain could not be read ({getattr(exc, 'code', 'error')}). Nothing is estimated."
        payload["warnings"] = [_delayed_warning(adapter)] if _adapter_environment(adapter) else []
        return payload
    spot = chain.get("spot")
    rows = [row for row in chain.get("strikes") or [] if row.get("call_oi") or row.get("put_oi")]
    if not rows:
        payload["status"] = "error"
        payload["status_note"] = f"The {proxy} chain reported no open interest. Nothing is estimated."
        return payload
    if spot:
        window = [row for row in rows if abs(row["strike"] - spot) <= spot * WALLS_WINDOW_PCT]
        if len(window) >= 4:
            rows = window
    put_levels = _wall_levels(rows, spot, "put")
    call_levels = _wall_levels(rows, spot, "call")
    total_put = sum(row["put_oi"] for row in rows)
    total_call = sum(row["call_oi"] for row in rows)
    status = str(chain.get("status") or "live")
    payload.update({
        "status": "delayed" if status == "delayed" else status,
        "status_note": None,
        "spot": spot,
        "spot_source": f"{proxy} quote carried by the chain response" if spot else "the chain response carried no underlying quote",
        "expirations": int(chain.get("expirations") or 0),
        "strikes": rows,
        "put_wall": put_levels[0] if put_levels else None,
        "call_wall": call_levels[0] if call_levels else None,
        "put_levels": put_levels,
        "call_levels": call_levels,
        "total_put_oi": total_put,
        "total_call_oi": total_call,
        "put_call_oi_ratio": round(total_put / total_call, 4) if total_call else None,
    })
    if _adapter_environment(adapter) in ("public", "sandbox"):
        payload["warnings"] = [_delayed_warning(adapter)]
    return payload


def get_options_coverage() -> dict:
    """Coverage matrix used by /api/data-health and the UI legend."""
    return {
        "covered_symbols": list(OPTIONS_COVERAGE),
        "status": "live" if options_provider_enabled() else "fixture",
        "note": (
            "Options intelligence runs on Tradier market data."
            if options_provider_enabled()
            else "Options intelligence runs on labeled development fixtures; no licensed options feed is connected."
        ),
    }
