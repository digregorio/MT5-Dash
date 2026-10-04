"""Composition layer for Phase 4 macro and calendar data.

Fixture-first: a FRED key enables live macro series; without it the API serves
deterministic labeled fixtures. The US Economic Heatmap is composed from
approved FRED series; consensus/forecast cells stay "—" (missing is never
faked — DATA_SPEC §4) because free sources do not license market consensus.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone

import config
from core.macro_protocols import MacroRequest
from core.protocols import ProviderError
from providers.fred import SERIES_CATALOG, FredAdapter

logger = logging.getLogger(__name__)
UTC = timezone.utc

_FIXTURE_RETRIEVED_AT = datetime(2026, 9, 7, 14, 30, tzinfo=UTC)

# Series composing the US Economic Heatmap, in display order.
US_HEATMAP_SERIES = ("DGS10", "DGS2", "T10YIE", "DCOILWTICO")

# Multi-region catalogs (Phase 5 wave 3): every series was probed against the
# live FRED API before inclusion. Regions keep an honest coverage note — some
# OECD CPI sources lag months behind (the service labels the observed period;
# missing rows are never interpolated to hide a lag).
REGION_CATALOG: dict[str, dict] = {
    "US": {"label": "United States", "series": US_HEATMAP_SERIES},
    "AU": {
        "label": "Australia",
        "series": ("AUSCPIALLQINMEI", "IRLTLT01AUM156N", "IR3TIB01AUM156N", "CCUSMA02AUM618N"),
        "coverage_note": "OECD CPI source may lag; rates/exchange series stay current.",
    },
    "CN": {
        "label": "China",
        "series": ("CHNCPIALLMINMEI", "IR3TIB01CNM156N", "CCUSMA02CNM618N"),
        "coverage_note": "No FRED long-yield series for China (3M interbank instead); OECD CPI lags.",
    },
    "EU": {
        "label": "Euro area",
        "series": ("CP0000EZ19M086NEST", "IRLTLT01EZM156N", "IR3TIB01EZM156N"),
        "coverage_note": "HICP is the euro-area harmonized inflation index.",
    },
    "JP": {
        "label": "Japan",
        "series": ("JPNCPIALLMINMEI", "IRLTLT01JPM156N", "IR3TIB01JPM156N", "CCUSMA02JPM618N"),
        "coverage_note": "OECD CPI series discontinued mid-2021 on FRED; the heatmap labels the observed period honestly.",
    },
    "UK": {
        "label": "United Kingdom",
        "series": ("GBRCPIALLMINMEI", "IRLTLT01GBM156N", "IR3TIB01GBM156N"),
        "coverage_note": "OECD CPI source may lag; gilt and interbank series stay current.",
    },
    # E2: close the 404 gap for CA/NZ/CH heatmaps (same OECD MEI pattern).
    "CA": {
        "label": "Canada",
        "series": ("CACPIALLMINMEI", "IRLTLT01CAM156N", "IR3TIB01CAM156N", "CCUSMA02CAM618N"),
        "coverage_note": "OECD CPI source may lag; rates/exchange series stay current.",
    },
    "NZ": {
        "label": "New Zealand",
        "series": ("NZLCPIALLMINMEI", "IRLTLT01NZM156N", "IR3TIB01NZM156N"),
        "coverage_note": "OECD CPI source may lag; rates series stay current.",
    },
    "CH": {
        "label": "Switzerland",
        "series": ("CHECPIALLMINMEI", "IRLTLT01CHM156N", "IR3TIB01CHM156N"),
        "coverage_note": "OECD CPI source may lag; rates series stay current.",
    },
}

_FRED: FredAdapter | None = None
_FRED_CHECKED_AT: float | None = None
_FRED_RECHECK_SECONDS = 60.0


def _fred() -> FredAdapter | None:
    """Build the FRED adapter once per key state.

    An empty key is re-checked at most once a minute: this lets the process
    pick up a key added to the environment/.env without a restart (keys are
    never logged, only their presence).
    """
    global _FRED, _FRED_CHECKED_AT
    if not config.FRED_API_KEY or not config.FRED_API_KEY.strip():
        now = time.monotonic()
        if _FRED_CHECKED_AT is None or now - _FRED_CHECKED_AT >= _FRED_RECHECK_SECONDS:
            _FRED_CHECKED_AT = now
        return None
    if _FRED is None:
        try:
            _FRED = FredAdapter(api_key=config.FRED_API_KEY, retry_attempts=config.RETRY_ATTEMPTS)
        except ProviderError as exc:
            logger.warning("fred unavailable: %s", exc.code)
            return None
    return _FRED


def macro_provider_enabled() -> bool:
    return config.FRED_API_KEY is not None and bool(config.FRED_API_KEY.strip())


# --- Series -------------------------------------------------------------------

def _fixture_series(series_id: str, points: int) -> dict:
    """Deterministic, clearly-labeled fixture series (never presented as live)."""
    meta = SERIES_CATALOG[series_id]
    base = {"DGS10": 4.08, "DGS2": 3.92, "T10YIE": 2.31, "DCOILWTICO": 63.4,
            "CPIAUCSL": 322.4, "FEDFUNDS": 4.33}.get(series_id, 100.0)
    end = _FIXTURE_RETRIEVED_AT
    step_days = 30 if meta["frequency"] == "monthly" else 1
    records = []
    for index in range(points):
        timestamp = end - timedelta(days=step_days * (points - 1 - index))
        drift = 0.02 * ((index % 7) - 3)
        records.append({
            "timestamp": timestamp.isoformat(),
            "value": round(base + drift, 4),
            "unit": meta["unit"],
            "release_at": timestamp.isoformat(),
            "is_revision": False,
        })
    return {
        "series_id": series_id,
        "label": meta["label"],
        "unit": meta["unit"],
        "frequency": meta["frequency"],
        "source": f"{meta['label']} (development fixture)",
        "provider_symbol": series_id,
        "observed_at": records[-1]["timestamp"],
        "retrieved_at": _FIXTURE_RETRIEVED_AT.isoformat(),
        "timezone": "UTC",
        "status": "fixture",
        "is_stale": False,
        "is_delayed": False,
        "freshness_seconds": None,
        "quality_flags": ["fixture.do_not_infer_liveness"],
        "license_scope": "internal-development",
        "data_class": "observed",
        "records": records,
        "warnings": ["fixture.deterministic_values"],
    }


def _render_series(series_id: str, points: int, result) -> dict:
    return {
        "series_id": result.series_id,
        "label": result.label,
        "unit": result.unit,
        "frequency": result.frequency,
        "source": result.source,
        "provider_symbol": result.series_id,
        "observed_at": result.observed_at.isoformat(),
        "retrieved_at": result.retrieved_at.isoformat(),
        "timezone": "UTC",
        "status": result.status,
        "is_stale": False,
        "is_delayed": result.status == "delayed",
        "freshness_seconds": max(0, int((result.retrieved_at - result.observed_at).total_seconds())),
        "quality_flags": list(result.warnings),
        "license_scope": "public-government-data",
        "data_class": "observed",
        "records": [
            {
                "timestamp": record.timestamp.isoformat(),
                "value": record.value,
                "unit": record.unit,
                "release_at": record.release_at.isoformat() if record.release_at else None,
                "is_revision": record.is_revision,
            }
            for record in result.records[-points:]
        ],
        "warnings": list(result.warnings),
    }


def get_series(series_id: str, points: int = 90, as_of: datetime | None = None) -> dict:
    """Serve one macro series; falls back to labeled fixture on any failure."""
    points = max(10, min(points, 365))
    provider = _fred()
    if provider is not None:
        try:
            result = provider.fetch(MacroRequest(series_id=series_id, points=points, as_of=as_of))
            return _render_series(series_id, points, result)
        except ProviderError as exc:
            logger.warning("fred fetch failed series=%s code=%s", series_id, exc.code)
    if series_id not in SERIES_CATALOG:
        raise KeyError(series_id)
    return _fixture_series(series_id, points)


def get_macro_overview() -> dict:
    """Regime summary plus the approved series set (live or fixture)."""
    provider = _fred()
    if provider is not None:
        ten_year = get_series("DGS10", points=2)
        breakeven = get_series("T10YIE", points=2)
        dgs2 = get_series("DGS2", points=2)
    else:
        # Fixture mode: use the deterministic fixture series for the whole
        # overview so labels stay consistent (never mix live and fixture rows
        # in one "current regime" card).
        ten_year = _fixture_series("DGS10", 2)
        breakeven = _fixture_series("T10YIE", 2)
        dgs2 = _fixture_series("DGS2", 2)
    latest_10y = ten_year["records"][-1]["value"]
    latest_2y = dgs2["records"][-1]["value"]
    curve = round(latest_10y - latest_2y, 4)
    regime_label = "Curve steepening / rates-sensitive" if curve > 0 else "Inverted curve / tightening"
    regime_quality = ten_year["status"] if ten_year["status"] == dgs2["status"] == breakeven["status"] else "partial"
    observations = [_observation_card(get_series(series_id, points=2)) for series_id in US_HEATMAP_SERIES]
    return {
        "regime": {
            "label": regime_label,
            "normalized_value": max(-1.0, min(1.0, curve / 2)),
            "quality": regime_quality,
            "derived_from": ["DGS10", "DGS2"],
            "curve_10y_2y": curve,
        },
        "observations": observations,
    }


def _observation_card(series: dict) -> dict:
    records = series["records"]
    latest = records[-1]
    previous = records[-2] if len(records) > 1 else None
    change = round(latest["value"] - previous["value"], 4) if previous else None
    return {
        "series_id": series["series_id"],
        "label": series["label"],
        "value": latest["value"],
        "unit": latest["unit"],
        "period": latest["timestamp"][:10],
        "release_at": latest.get("release_at"),
        "revision_at": latest["timestamp"] if latest.get("is_revision") else None,
        "change": change,
        "country": "US",
        "frequency": series["frequency"],
        "source": series["source"],
        "provider_symbol": series["provider_symbol"],
        "observed_at": series["observed_at"],
        "retrieved_at": series["retrieved_at"],
        "timezone": "UTC",
        "status": series["status"],
        "is_stale": series["is_stale"],
        "is_delayed": series["is_delayed"],
        "freshness_seconds": series["freshness_seconds"],
        "quality_flags": series["quality_flags"],
        "license_scope": series["license_scope"],
        "data_class": series["data_class"],
    }


# --- Economic Heatmaps (US first, multi-region in wave 3) ----------------------

def get_regional_heatmap(region: str, window: int = 8) -> dict:
    """Matrix: one row per approved series, columns = recent periods.

    Cells carry value, normalized intensity (0..1 within the row window),
    actual (and forecast=None when consensus is unavailable — never faked).
    """
    catalog = REGION_CATALOG[region]
    window = max(3, min(window, 24))
    rows = []
    statuses: set[str] = set()
    for series_id in catalog["series"]:
        series = get_series(series_id, points=window)
        statuses.add(series["status"])
        records = series["records"][-window:]
        values = [record["value"] for record in records]
        low, high = min(values), max(values)
        span = (high - low) or 1.0
        cells = []
        for record in records:
            cells.append({
                "period": record["timestamp"][:10],
                "value": record["value"],
                "normalized": round((record["value"] - low) / span, 4),
                "actual": f'{record["value"]:g}{series["unit"] if series["unit"] == "%" else ""}',
                "forecast": None,   # free sources carry no licensed consensus
                "previous": None,
                "is_revision": record.get("is_revision", False),
                "status": series["status"],
            })
        rows.append({
            "series_id": series_id,
            "label": series["label"],
            "unit": series["unit"],
            "source": series["source"],
            "status": series["status"],
            "observed_at": series["observed_at"],
            "retrieved_at": series["retrieved_at"],
            "cells": cells,
        })
    periods = [cells["period"] for cells in rows[0]["cells"]] if rows else []
    return {
        "region": region,
        "window": f"last_{window}_observations",
        "periods": periods,
        "rows": rows,
        "coverage_note": catalog.get("coverage_note"),
        "consensus_note": "Forecast/consensus columns stay empty: no free source licenses market consensus. Missing is never faked.",
    }


def _fixture_regional_heatmap(region: str, window: int) -> dict:
    """Labeled fixture heatmap for regions without an approved series set."""
    catalog = REGION_CATALOG[region]
    end = _FIXTURE_RETRIEVED_AT
    base = {"AU": 4.1, "CN": 1.5, "EU": 3.2, "JP": 2.6, "UK": 4.8, "US": 4.08}[region]
    rows = []
    for index, series_id in enumerate(catalog["series"]):
        meta = SERIES_CATALOG[series_id]
        row_base = base + index * 0.35
        cells = []
        for point in range(window):
            timestamp = end - timedelta(days=30 * (window - 1 - point))
            value = round(row_base + 0.15 * ((point + index) % 5 - 2), 3)
            cells.append({
                "period": timestamp.date().isoformat(),
                "value": value,
                "normalized": 0.5,
                "actual": f"{value:g}",
                "forecast": None,
                "previous": None,
                "is_revision": False,
                "status": "fixture",
            })
        rows.append({
            "series_id": series_id,
            "label": meta["label"],
            "unit": meta["unit"],
            "source": f"{meta['label']} (development fixture)",
            "status": "fixture",
            "observed_at": end.isoformat(),
            "retrieved_at": end.isoformat(),
            "cells": cells,
        })
    return {
        "region": region,
        "window": f"last_{window}_observations",
        "periods": [cells["period"] for cells in rows[0]["cells"]] if rows else [],
        "rows": rows,
        "coverage_note": catalog.get("coverage_note"),
        "consensus_note": "Fixture mode: consensus stays empty. Missing is never faked.",
    }


def get_us_heatmap(window: int = 8) -> dict:
    """Back-compat US heatmap (Phase 4 entry point)."""
    return get_regional_heatmap("US", window=window)


# --- Calendar -----------------------------------------------------------------

_FIXTURE_EVENTS = (
    {"event_id": "evt-fed-2026-09-09", "title": "Federal Reserve rate decision", "country": "US", "currency": "USD", "impact": "high", "scheduled_at": "2026-09-09T18:00:00Z", "actual": None, "forecast": None, "previous": "4.25-4.50"},
    {"event_id": "evt-eia-2026-09-09", "title": "EIA crude oil inventories", "country": "US", "currency": "USD", "impact": "high", "scheduled_at": "2026-09-09T14:30:00Z", "actual": None, "forecast": "-1.2M", "previous": "-2.4M"},
    {"event_id": "evt-cpi-2026-09-10", "title": "US CPI release", "country": "US", "currency": "USD", "impact": "high", "scheduled_at": "2026-09-10T12:30:00Z", "actual": None, "forecast": "3.1%", "previous": "3.2%"},
    {"event_id": "evt-ecb-2026-09-11", "title": "ECB monetary policy account", "country": "EU", "currency": "EUR", "impact": "medium", "scheduled_at": "2026-09-11T08:30:00Z", "actual": None, "forecast": None, "previous": None},
)


def _fixture_calendar(currency: str, impact: str) -> dict:
    events = [
        {
            **event,
            "revision": None,
            "source": "development_fixture",
            "provider_symbol": None,
            "observed_at": _FIXTURE_RETRIEVED_AT.isoformat(),
            "retrieved_at": _FIXTURE_RETRIEVED_AT.isoformat(),
            "timezone": "UTC",
            "status": "fixture",
            "is_stale": False,
            "is_delayed": False,
            "freshness_seconds": None,
            "quality_flags": ["fixture.scheduled_times_estimate"],
            "license_scope": "internal-development",
            "data_class": "observed",
        }
        for event in _FIXTURE_EVENTS
    ]
    filtered = [event for event in events if (currency == "all" or event["currency"] == currency) and (impact == "all" or event["impact"] == impact)]
    return {"items": filtered, "source": "development_fixture", "window": "next_7_days"}


def _live_calendar_events() -> tuple[list[dict], list[str]]:
    """Upcoming high-impact events from live stores. Returns (events, origins)."""
    events: list[dict] = []
    origins: list[str] = []
    retrieved_at = datetime.now(tz=UTC).isoformat()
    # 1. investing.com release store: scheduled rows (no actual yet) are upcoming.
    try:
        from providers import investing_calendar as _invest

        now = datetime.now(tz=UTC)
        for key in list(getattr(_invest, "EVENT_IDS", {})):
            try:
                payload = _invest.load_releases(key)
            except Exception:
                continue
            if not isinstance(payload, dict):
                continue
            for row in payload.get("releases") or []:
                if not isinstance(row, dict) or row.get("actual") is not None:
                    continue
                when = str(row.get("occurrence_time") or "")
                try:
                    stamp = datetime.fromisoformat(when.replace("Z", "+00:00"))
                    if stamp.tzinfo is None:
                        stamp = stamp.replace(tzinfo=UTC)
                except ValueError:
                    continue
                if (stamp - now).total_seconds() < -300:
                    continue
                events.append({
                    "event_id": f"invest-{row.get('occurrence_id') or key}",
                    "title": key,
                    "country": "US",
                    "currency": "USD",
                    "impact": "high",
                    "scheduled_at": stamp.isoformat(),
                    "actual": None,
                    "forecast": row.get("forecast"),
                    "previous": row.get("previous"),
                    "source": "investing.com economic calendar (occurrences history)",
                    "observed_at": stamp.isoformat(),
                    "retrieved_at": retrieved_at,
                    "timezone": "UTC",
                    "status": "live",
                })
        if events:
            origins.append("investing.com")
    except Exception as exc:  # noqa: BLE001 - store read must never break the calendar
        logger.debug("investing calendar store unreadable: %s", exc)
    # 2. ForexFactory weekly feed (free, cached, 1h TTL + 24h grace).
    try:
        from providers.calendar import CalendarAdapter

        adapter = CalendarAdapter()
        try:
            feed = adapter.events()
        except Exception as exc:  # noqa: BLE001 - feed failure degrades, never breaks
            logger.debug("forexfactory feed unavailable: %s", exc)
            feed = []
        now = datetime.now(tz=UTC)
        for event in feed:
            try:
                when = event.when
                if when.tzinfo is None:
                    when = when.replace(tzinfo=UTC)
            except AttributeError:
                continue
            if (when - now).total_seconds() < -300:
                continue
            impact = str(getattr(event, "impact", "") or "").lower()
            if impact not in {"high"}:
                continue
            country = str(getattr(event, "country", "") or "").upper()
            currency = {"US": "USD", "EU": "EUR", "GB": "GBP", "JP": "JPY"}.get(country, country or None)
            events.append({
                "event_id": f"ff-{getattr(event, 'title', '')}-{when.isoformat()}",
                "title": getattr(event, "title", ""),
                "country": country,
                "currency": currency,
                "impact": "high",
                "scheduled_at": when.isoformat(),
                "actual": getattr(event, "actual_raw", None) or None,
                "forecast": getattr(event, "forecast_raw", None) or None,
                "previous": getattr(event, "previous_raw", None) or None,
                "source": "ForexFactory community calendar feed",
                "observed_at": when.isoformat(),
                "retrieved_at": retrieved_at,
                "timezone": "UTC",
                "status": "live",
            })
        if feed:
            origins.append("forexfactory")
    except Exception as exc:  # noqa: BLE001
        logger.debug("forexfactory adapter unavailable: %s", exc)
    # Dedupe by (title, scheduled_at), keep earliest source; sort upcoming first.
    seen: dict[tuple[str, str], dict] = {}
    for item in events:
        seen.setdefault((str(item.get("title")), str(item.get("scheduled_at"))), item)
    ordered = sorted(seen.values(), key=lambda item: str(item.get("scheduled_at") or ""))
    return ordered, origins


def get_calendar(currency: str = "all", impact: str = "all") -> dict:
    """Serve upcoming high-impact events from live stores, fixture as fallback.

    Live investing.com releases and the ForexFactory feed are tried first; the
    labeled development fixture is served only when both are empty, with
    ``status: fixture`` so the contract degrades honestly instead of serving
    stale 09/2026 events as upcoming.
    """
    live, origins = _live_calendar_events()
    filtered = [e for e in live if (currency == "all" or e.get("currency") == currency) and (impact == "all" or e.get("impact") == impact)]
    if filtered:
        return {"items": filtered, "source": "+".join(origins), "window": "upcoming", "status": "live"}
    if live:
        # Live sources answered but nothing matches this filter — not a fixture.
        return {"items": [], "source": "+".join(origins), "window": "upcoming", "status": "live"}
    fallback = _fixture_calendar(currency, impact)
    fallback["status"] = "fixture"
    return fallback
