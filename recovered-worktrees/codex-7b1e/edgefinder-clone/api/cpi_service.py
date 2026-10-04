"""CPI Year-x-Year page (prints/NEW prints/CPI_yearxyear*.png).

One monthly CPI YoY series per country, rendered as blue bars (published),
a red forecast line and a dashed target line. The eight reference countries
map onto the unified investing.com release store mined by the regional
pipeline (USD reads the US Scorecard store; every other country its
``<REGION> CPI YoY`` key).

Monthly alignment, reverse-engineered from the prints against the store:
- A release prints its bar at the **release month** (US CPI published
  2026-09-11 for August -> the Sep 2026 bar reads 3.4, exactly as the print).
- Months between releases **carry the previous reading forward** (the NZ
  quarterly prints render as monthly step bars: Jan-Mar 2.2, Apr-Jun 2.5 ...).
- The forecast line covers every month of the range: the next scheduled
  release's consensus where known (from the store's latest forecast),
  otherwise the last known forecast carried forward — that is why the line
  keeps going past the last bar (Oct 2026).
"""
from __future__ import annotations

from datetime import date
from typing import Any

from providers import investing_calendar

# currency -> (store key, target inflation rate). The target is the central
# bank's published goal; all eight reference countries print 2%.
_CPI_COUNTRIES: dict[str, dict[str, Any]] = {
    "USD": {"store_key": "CPI YoY", "target": 2.0, "region": "US", "name": "United States"},
    "NZD": {"store_key": "NZ CPI YoY", "target": 2.0, "region": "NZ", "name": "New Zealand"},
    "JPY": {"store_key": "JP CPI YoY", "target": 2.0, "region": "JP", "name": "Japan"},
    "GBP": {"store_key": "UK CPI YoY", "target": 2.0, "region": "UK", "name": "United Kingdom"},
    "EUR": {"store_key": "EU CPI YoY", "target": 2.0, "region": "EU", "name": "Euro Area"},
    "CHF": {"store_key": "CH CPI YoY", "target": 2.0, "region": "CH", "name": "Switzerland"},
    "CAD": {"store_key": "CA CPI YoY", "target": 2.0, "region": "CA", "name": "Canada"},
    "AUD": {"store_key": "AU CPI YoY", "target": 2.0, "region": "AU", "name": "Australia"},
}

_MONTH_ADD_CACHE: dict[tuple[int, int, int], tuple[int, int]] = {}


def _add_months(year: int, month: int, offset: int) -> tuple[int, int]:
    cached = _MONTH_ADD_CACHE.get((year, month, offset))
    if cached:
        return cached
    total = (year * 12 + (month - 1)) + offset
    result = (total // 12, total % 12 + 1)
    _MONTH_ADD_CACHE[(year, month, offset)] = result
    return result


def _month_label(year: int, month: int) -> str:
    return date(year, month, 1).strftime("%b %Y")


def country_currencies() -> list[dict[str, Any]]:
    """Selector rows: every country with a mined CPI store, print order."""
    return [
        {"currency": currency, "name": spec["name"], "target": spec["target"]}
        for currency, spec in _CPI_COUNTRIES.items()
    ]


def cpi_year_x_year(currency: str, from_year: int = 2025, from_month: int = 1,
                    to_year: int = 2026, to_month: int = 10) -> dict[str, Any]:
    """Monthly CPI YoY series for one country, print-shaped.

    Every returned month carries ``cpi`` (published reading, carried forward
    between releases), ``cpi_forecast`` (next-release consensus, carried
    forward past the last published release) and ``released`` so the page can
    draw bars only where the store has a publication.
    """
    normalized = (currency or "").strip().upper()
    spec = _CPI_COUNTRIES.get(normalized)
    if spec is None:
        raise KeyError(f"{normalized} has no CPI series mapped (available: {', '.join(_CPI_COUNTRIES)})")

    payload = investing_calendar.load_releases(spec["store_key"])
    if payload is None:
        # The release store is optional in fixture/CI environments. Keep the
        # route honest about provenance while serving the contract's empty
        # monthly shape; values remain null rather than fabricated.
        series = []
        year, month = from_year, from_month
        while (year, month) <= (to_year, to_month):
            series.append({
                "month": f"{year:04d}-{month:02d}",
                "label": _month_label(year, month),
                "cpi": None,
                "cpi_forecast": None,
                "target_inflation_rate": spec["target"],
                "released": False,
                "release_date": None,
                "reference_period": None,
            })
            year, month = _add_months(year, month, 1)
        # A missing release store has no defensible numeric last value. The
        # route remains usable and explicitly labeled missing; callers must
        # not infer a fabricated CPI reading from the empty series.
        return {
            "currency": normalized,
            "name": spec["name"],
            "target_inflation_rate": spec["target"],
            "series": series,
            "status": "missing",
            "source": f"investing.com release store ({spec['store_key']}) is unavailable",
            "range": {"from": f"{from_year:04d}-{from_month:02d}", "to": f"{to_year:04d}-{to_month:02d}"},
        }
    releases = (payload or {}).get("releases") or []
    published: dict[tuple[int, int], dict[str, Any]] = {}
    forecasts: dict[tuple[int, int], float | None] = {}
    last_forecast: float | None = None
    last_published_value: float | None = None
    for release in releases:
        stamp = str(release.get("date") or "")[:10]
        if len(stamp) < 7:
            continue
        year, month = int(stamp[:4]), int(stamp[5:7])
        if release.get("actual") is not None:
            published[(year, month)] = {
                "value": release["actual"],
                "date": stamp,
                "period": release.get("reference_period"),
                "forecast": release.get("forecast"),
            }
            last_published_value = release["actual"]
            if release.get("forecast") is not None:
                last_forecast = release["forecast"]
        elif release.get("forecast") is not None:
            forecasts[(year, month)] = release["forecast"]
            last_forecast = release["forecast"]

    if not published:
        return {
            "currency": normalized,
            "name": spec["name"],
            "target_inflation_rate": spec["target"],
            "series": [],
            "status": "missing",
            "source": f"investing.com release store ({spec['store_key']}) is empty",
        }

    series: list[dict[str, Any]] = []
    year, month = from_year, from_month
    while (year, month) <= (to_year, to_month):
        hit = published.get((year, month))
        if hit is not None:
            last_published_value = hit["value"]
            last_forecast = hit.get("forecast") if hit.get("forecast") is not None else last_forecast
        scheduled = forecasts.get((year, month))
        if scheduled is not None:
            last_forecast = scheduled
        series.append({
            "month": f"{year:04d}-{month:02d}",
            "label": _month_label(year, month),
            "cpi": last_published_value,
            "cpi_forecast": last_forecast,
            "target_inflation_rate": spec["target"],
            "released": hit is not None,
            "release_date": hit["date"] if hit else None,
            "reference_period": hit["period"] if hit else None,
        })
        year, month = _add_months(year, month, 1)

    latest = max(published.values(), key=lambda item: item["date"])
    return {
        "currency": normalized,
        "name": spec["name"],
        "target_inflation_rate": spec["target"],
        "series": series,
        "status": "live",
        "source": f"investing.com release store ({spec['store_key']})",
        "last_release_date": latest["date"],
        "last_release_value": latest["value"],
        "range": {"from": f"{from_year:04d}-{from_month:02d}", "to": f"{to_year:04d}-{to_month:02d}"},
    }
