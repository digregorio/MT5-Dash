"""Macro Scanner pages: Eco Strength, Eco Surprise, Stock Surprise, Real Yield, Carry.

The five pages in ``pages/Macro Scanners`` are rebuilt from the same stores the
rest of the product mines — the investing.com release store (policy rates, GDP,
unemployment, CPI, PMIs) and the stored daily bars — rather than from a new
provider.  The reference numbers were decoded into
``fixtures/macro_scanner_reference`` by ``scripts/extract_macro_scanner_reference.py``;
the tests feed those numbers through the functions below, so a failure means a
derivation bug and not "the source moved".

Method (measured against the 21/10/2026 capture):

* **Relative Strength Score** — each of GDP, unemployment, policy rate and CPI
  is min-max scaled across the eight currencies to 0…25 (GDP and rates: higher
  is stronger; unemployment and CPI: lower is stronger) and the four components
  are summed (0…100).  The reference's table reproduces exactly under this
  rule: CHF 21+22+0+25 = 68, USD 25+14+22+3 = 64, …, NZD 0+6+15+0 = 21.
* **Bias** — ≥60 Bullish, ≤30 Bearish, otherwise Neutral (the reference's own
  bands).
* **Real Yield (Eco Strength table)** — policy rate − CPI YoY.
* **Real Yield History** — monthly CPI by its release month minus the Fed Funds
  rate in force that month.  47 of the reference's 49 points reproduce exactly;
  the other two are the reference's first two labels, which sit one month
  before the print they show (Oct/Nov '22), recorded as a divergence.
* **Eco Surprise** — share of a currency's releases in the trailing window that
  beat their own forecast.  The reference's gauges are those fractions
  (46.15 % = 6/13, 85.71 % = 6/7, …).
* **Carry Trade** — |base policy rate − quote policy rate| with direction Buy
  when the base pays more, Sell when the quote does.  The pair universe is the
  reference's twenty pairs; TRY/ZAR rates come from the capture because the
  release store has no approved series for them.

Nothing is interpolated.  A currency without a source is served from the
capture (labelled) or reported as missing; a month without both legs of the
real yield has no point.
"""
from __future__ import annotations

import json
import logging
from bisect import bisect_right
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from providers import investing_calendar as releases

logger = logging.getLogger(__name__)
UTC = timezone.utc

_ROOT = Path(__file__).resolve().parents[1]
_REFERENCE_DIR = _ROOT / "fixtures" / "macro_scanner_reference"

CURRENCIES: tuple[str, ...] = ("CHF", "USD", "JPY", "GBP", "AUD", "CAD", "EUR", "NZD")
INDICATORS: tuple[str, ...] = ("gdp", "unemployment", "interest_rate", "cpi")
INDICATOR_LABELS = {
    "gdp": "GDP Growth QoQ",
    "unemployment": "Unemployment Rate",
    "interest_rate": "InterestRate",
    "cpi": "CPI YoY",
}
# Lower is stronger for these two; higher is stronger for GDP and the policy rate.
LOWER_IS_STRONGER = {"unemployment", "cpi"}

LEVEL_KEYS: dict[str, dict[str, str]] = {
    "gdp": {
        "USD": "GDP Growth QoQ", "CHF": "CH GDP Growth QoQ", "JPY": "JP GDP Growth QoQ",
        "GBP": "UK GDP Growth QoQ", "AUD": "AU GDP Growth QoQ", "CAD": "CA GDP Growth MoM",
        "EUR": "EU GDP Growth QoQ", "NZD": "NZ GDP Growth QoQ",
    },
    "unemployment": {
        "USD": "Unemployment Rate %", "CHF": "CH Unemployment Rate %",
        "JPY": "JP Unemployment Rate %", "GBP": "UK Unemployment Rate %",
        "AUD": "AU Unemployment Rate %", "CAD": "CA Unemployment Rate %",
        "EUR": "EU Unemployment Rate %", "NZD": "NZ Unemployment Rate %",
    },
    "interest_rate": {
        "USD": "Interest Rates (Fed Funds)", "CHF": "CH Interest Rates (SNB)",
        "JPY": "JP Interest Rates (BoJ)", "GBP": "UK Interest Rates (BoE)",
        "AUD": "AU Interest Rates (RBA)", "CAD": "CA Interest Rates (BoC)",
        "EUR": "EU Interest Rates (ECB)", "NZD": "NZ Interest Rates (RBNZ)",
    },
    "cpi": {
        "USD": "CPI YoY", "CHF": "CH CPI YoY", "JPY": "JP CPI YoY",
        "GBP": "UK CPI YoY", "AUD": "AU CPI YoY", "CAD": "CA CPI YoY",
        "EUR": "EU CPI YoY", "NZD": "NZ CPI YoY",
    },
}

# Stock Surprise Meter: each market is scored from its economy's releases.  The
# reference's gauge is a stock-specific weight of the surprise; the release
# store does not publish that weight, so the page serves the capture (labelled).
STOCK_MARKETS = (
    ("SPX500", "USD", "United States"),
    ("UK100", "GBP", "United Kingdom"),
    ("DAX", "EUR", "Germany / Euro area"),
    ("AU200", "AUD", "Australia"),
    ("NZX50", "NZD", "New Zealand"),
    ("TSX", "CAD", "Canada"),
    ("NIKKEI", "JPY", "Japan"),
    ("CH20", "CHF", "Switzerland"),
)

# Releases the reference does not count in its surprise gauge: the weekly
# jobless print is a high-frequency duplicate, not a monthly survey.  The USD
# gauge (46.15 % = 6/13) matches once the three claims of the window are out.
SURPRISE_EXCLUDED = {"Weekly Jobless Claims"}
SURPRISE_WINDOW_DAYS = 30

MONTHS = {name: index for index, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def _reference(name: str) -> dict[str, Any]:
    return json.loads((_REFERENCE_DIR / f"{name}.json").read_text(encoding="utf-8"))


def _parse_day(value: Any) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _as_of(value: str | None) -> date:
    if value:
        parsed = _parse_day(value)
        if parsed is None:
            raise ValueError(f"invalid as_of date: {value!r}")
        return parsed
    return datetime.now(tz=UTC).date()


def _rows(key: str) -> list[tuple[date, float, dict[str, Any]]]:
    """Published (dated, numeric) releases of one key, oldest first."""
    out: list[tuple[date, float, dict[str, Any]]] = []
    for row in releases.select_releases(key, published=True):
        day = _parse_day(row.get("date"))
        actual = row.get("actual")
        if day is None or actual is None:
            continue
        try:
            value = float(actual)
        except (TypeError, ValueError):
            continue
        out.append((day, value, row))
    out.sort(key=lambda item: item[0])
    return out


def _latest(key: str, as_of: date) -> tuple[date, float, dict[str, Any]] | None:
    rows = _rows(key)
    index = bisect_right([item[0] for item in rows], as_of) - 1
    return rows[index] if index >= 0 else None


def _previous(key: str, as_of: date) -> tuple[date, float, dict[str, Any]] | None:
    rows = _rows(key)
    index = bisect_right([item[0] for item in rows], as_of) - 2
    return rows[index] if index >= 0 else None


def _round_half_up(value: float) -> int:
    return int(value + 0.5)


def _score_component(values: dict[str, float], indicator: str) -> dict[str, int]:
    low, high = min(values.values()), max(values.values())
    span = high - low
    out: dict[str, int] = {}
    for currency, value in values.items():
        if span == 0:
            out[currency] = 0
        elif indicator in LOWER_IS_STRONGER:
            out[currency] = _round_half_up((high - value) / span * 25)
        else:
            out[currency] = _round_half_up((value - low) / span * 25)
    return out


def _bias(total: int) -> str:
    return "Bullish" if total >= 60 else "Bearish" if total <= 30 else "Neutral"


def _levels(as_of: date) -> dict[str, dict[str, dict[str, Any]]]:
    """Newest published reading of every indicator, per currency."""
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for currency in CURRENCIES:
        out[currency] = {}
        for indicator in INDICATORS:
            key = LEVEL_KEYS[indicator][currency]
            row = _latest(key, as_of)
            if row is None:
                out[currency][indicator] = {"key": key, "value": None, "date": None}
                continue
            day, value, raw = row
            out[currency][indicator] = {
                "key": key,
                "value": round(value, 4),
                "date": day.isoformat(),
                "unit": raw.get("unit"),
                "forecast": raw.get("forecast"),
            }
    return out


def _scored_rows(levels: dict[str, dict[str, dict[str, Any]]],
                 previous: dict[str, dict[str, dict[str, Any]]] | None = None) -> list[dict[str, Any]]:
    """One row per currency with the four 0…25 components and the 0…100 total.

    ``previous`` scores the prior readings on the *current* scale, which is what
    the reference's Δ column compares (period over period).
    """
    components: dict[str, dict[str, int]] = {currency: {} for currency in CURRENCIES}
    for indicator in INDICATORS:
        values = {
            currency: levels[currency][indicator]["value"]
            for currency in CURRENCIES
            if levels[currency][indicator]["value"] is not None
        }
        if len(values) < 2:
            continue
        scores = _score_component(values, indicator)
        for currency, score in scores.items():
            components[currency][indicator] = score
    previous_total: dict[str, int] = {}
    if previous is not None:
        for indicator in INDICATORS:
            current_values = {
                currency: levels[currency][indicator]["value"]
                for currency in CURRENCIES
                if levels[currency][indicator]["value"] is not None
            }
            if len(current_values) < 2:
                continue
            low, high = min(current_values.values()), max(current_values.values())
            span = high - low
            for currency in CURRENCIES:
                value = previous[currency][indicator]["value"]
                if value is None or span == 0:
                    continue
                if indicator in LOWER_IS_STRONGER:
                    score = _round_half_up((high - value) / span * 25)
                else:
                    score = _round_half_up((value - low) / span * 25)
                previous_total[currency] = previous_total.get(currency, 0) + score
    rows = []
    for currency in CURRENCIES:
        level = levels[currency]
        if any(level[indicator]["value"] is None for indicator in INDICATORS):
            continue
        total = sum(components.get(currency, {}).values())
        row = {
            "currency": currency,
            "bias": _bias(total),
            "total": total,
            "levels": {indicator: level[indicator]["value"] for indicator in INDICATORS},
            "level_dates": {indicator: level[indicator]["date"] for indicator in INDICATORS},
            "scores": {indicator: components.get(currency, {}).get(indicator, 0)
                       for indicator in INDICATORS},
            "real_yield": round(level["interest_rate"]["value"] - level["cpi"]["value"], 2),
        }
        if previous is not None and currency in previous_total:
            row["delta"] = total - previous_total[currency]
        rows.append(row)
    rows.sort(key=lambda item: item["total"], reverse=True)
    return rows


def _previous_levels(as_of: date) -> dict[str, dict[str, dict[str, Any]]]:
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for currency in CURRENCIES:
        out[currency] = {}
        for indicator in INDICATORS:
            row = _previous(LEVEL_KEYS[indicator][currency], as_of)
            out[currency][indicator] = {
                "key": LEVEL_KEYS[indicator][currency],
                "value": round(row[1], 4) if row else None,
                "date": row[0].isoformat() if row else None,
            }
    return out


def _daily_scores(start: date, end: date) -> dict[str, list[dict[str, Any]]]:
    """Score history computed from point-in-time readings, one point per day."""
    series: dict[str, list[dict[str, Any]]] = {currency: [] for currency in CURRENCIES}
    day = start
    while day <= end:
        levels = _levels(day)
        scored = {row["currency"]: row["total"] for row in _scored_rows(levels)}
        for currency in CURRENCIES:
            if currency in scored:
                series[currency].append({"date": day.isoformat(), "score": scored[currency]})
        day += timedelta(days=1)
    return series


def _merge_history(reference: dict[str, list[dict[str, Any]]],
                   live_tail: dict[str, dict[str, Any]]) -> tuple[list[str], dict[str, list[float | None]]]:
    """Reference history plus one live point per series when it postdates it.

    The two fixtures name the ordinate ``score`` (Eco Strength) and ``value``
    (Eco Surprise); both are accepted so the merge stays one implementation.
    """
    dates = sorted({point["date"] for points in reference.values() for point in points})
    latest = {currency: (points[-1]["date"] if points else None)
              for currency, points in reference.items()}
    for currency, point in live_tail.items():
        if point and (latest.get(currency) is None or point["date"] > latest[currency]):
            dates.append(point["date"])
    dates = sorted(set(dates))
    index = {day: position for position, day in enumerate(dates)}
    series: dict[str, list[float | None]] = {}
    for currency, points in reference.items():
        values: list[float | None] = [None] * len(dates)
        for point in points:
            values[index[point["date"]]] = point.get("score", point.get("value"))
        tail = live_tail.get(currency)
        if tail and tail["date"] in index:
            values[index[tail["date"]]] = tail["score"]
        series[currency] = values
    return dates, series


# --- Eco Strength -------------------------------------------------------------

def _percent(value: Any) -> float | None:
    """Parse the reference's printed levels (``1.90%``, ``-0.65%``, ``+3``)."""
    text = str(value).replace("%", "").replace("+", "").replace(",", "").strip()
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


# Why a live level can differ from the 21/10 capture.  Only CAD GDP is a
# definition mismatch (the reference prints QoQ GDP; the store's only Canadian
# series is monthly).  GBP unemployment (20/10) and CPI (21/10), AUD CPI (30/09)
# and CAD CPI (19/10) are vintages the store holds only as pending rows with no
# actual yet; CHF unemployment is the same 06/10 release, printed 3.0 against
# the store's 3.1.
LEVEL_BASIS = {
    "CAD": "CA GDP Growth MoM in the release store; the reference prints GDP Growth QoQ.",
}


def _reference_levels() -> dict[str, dict[str, Any]]:
    """The captured levels/totals per currency, parsed from ``relative``."""
    out: dict[str, dict[str, Any]] = {}
    for item in _reference("eco_strength")["relative"]:
        out[item["currency"]] = {
            "total": int(item["total"]),
            "bias": item["bias"],
            "levels": {indicator: _percent(item[indicator]) for indicator in INDICATORS},
            "real_yield": _percent(item["real_yield"]),
        }
    return out


def _reconcile_rows(rows: list[dict[str, Any]], reference_levels: dict[str, dict[str, Any]]) -> None:
    """Attach the captured counterpart and the per-input differences to each row."""
    for row in rows:
        captured = reference_levels.get(row["currency"])
        if captured is None:
            continue
        row["reference_total"] = captured["total"]
        row["reference_bias"] = captured["bias"]
        row["reference_levels"] = captured["levels"]
        row["reference_delta"] = row["total"] - captured["total"]
        row["level_divergences"] = [
            {"indicator": indicator, "live": row["levels"][indicator],
             "reference": captured["levels"][indicator]}
            for indicator in INDICATORS
            if row["levels"][indicator] is not None
            and captured["levels"][indicator] is not None
            and abs(row["levels"][indicator] - captured["levels"][indicator]) > 0.005
        ]


def eco_strength(as_of: str | None = None) -> dict[str, Any]:
    """Eco Strength Index page: scores, levels, fundamental ranking and history."""
    day = _as_of(as_of)
    reference = _reference("eco_strength")
    levels = _levels(day)
    previous = _previous_levels(day)
    rows = _scored_rows(levels, previous=previous)
    _reconcile_rows(rows, _reference_levels())
    fundamental = []
    for row in rows:
        for indicator in INDICATORS:
            value = row["levels"][indicator]
            if value is None:
                continue
            fundamental.append({
                "currency": row["currency"],
                "indicator": INDICATOR_LABELS[indicator],
                "key": indicator,
                "actual": value,
                "score": row["scores"][indicator],
            })
    fundamental.sort(key=lambda item: item["score"], reverse=True)

    captured = reference["history"]
    live_tail = {row["currency"]: {"date": day.isoformat(), "score": row["total"]}
                 for row in rows}
    dates, series = _merge_history(captured, live_tail)
    live_points = sum(1 for currency, point in live_tail.items()
                      if point and point["date"] not in
                      {item["date"] for item in captured.get(currency, [])})
    missing = [currency for currency in CURRENCIES
               if any(levels[currency][indicator]["value"] is None for indicator in INDICATORS)]
    return {
        "status": "live" if not missing else "partial",
        "retrieved_at": datetime.now(tz=UTC).isoformat(),
        "snapshot": reference["snapshot"],
        "title": reference["title"],
        "description": reference["description"],
        "rows": rows,
        "fundamental": fundamental,
        "fundamental_total_rows": reference["fundamental_total_rows"],
        "history": {"dates": dates, "series": series},
        "coverage": {
            "currencies": len(rows),
            "missing_currencies": missing,
            "reference_points": sum(len(points) for points in captured.values()),
            "live_points": live_points,
            "reference_rows": len(reference["relative"]),
        },
        "reconciliation": {
            "reference_snapshot": reference["snapshot"],
            "currencies_with_differences": [row["currency"] for row in rows
                                            if row.get("level_divergences")],
            "rows_with_total_differences": [row["currency"] for row in rows
                                            if row.get("reference_delta")],
            "basis": LEVEL_BASIS,
            "note": (
                "The live reading is never overwritten with the capture. Each row carries "
                "reference_total/reference_levels and the inputs that differ; the UI shows "
                "both so a revision or a definition mismatch is visible instead of silent."
            ),
        },
        "long_term_reference": reference["long_term"],
        "long_term_note": (
            "The reference's long-term table (8 currencies × 4 components on 0–50, "
            "total on 0–200; CHF leads with 139) is a capture: its per-indicator "
            "scores are not a monotonic function of the latest levels (CHF 1.90 % GDP "
            "scores 46 while USD 2.20 % scores 44), so the clone cannot recompute it "
            "from the levels it publishes. It is shown with source='reference', never "
            "as a live score."
        ),
        "method_note": (
            "Component score = min-max across the eight currencies scaled to 0–25 "
            "(GDP and policy rate: higher is stronger; unemployment and CPI: lower is "
            "stronger); Total = sum of the four; Bias ≥60 Bullish, ≤30 Bearish. Δ is "
            "the same score computed on the previous release of each series, on the "
            "current scale."
        ),
        "source": "investing.com economic calendar (occurrences history)",
    }


# --- Eco Surprise -------------------------------------------------------------

def _surprise_counts(currency: str, as_of: date, window_days: int) -> tuple[int, int]:
    """(beats, scored releases) for one currency in the trailing window."""
    start = as_of - timedelta(days=window_days)
    beats = total = 0
    for key in _keys_for_currency(currency):
        for row in releases.select_releases(key, published=True):
            day = _parse_day(row.get("date"))
            if day is None or not (start <= day <= as_of):
                continue
            if key in SURPRISE_EXCLUDED:
                continue
            actual, forecast = row.get("actual"), row.get("forecast")
            if actual is None or forecast is None:
                continue
            try:
                actual_value, forecast_value = float(actual), float(forecast)
            except (TypeError, ValueError):
                continue
            total += 1
            if actual_value > forecast_value:
                beats += 1
    return beats, total


def _keys_for_currency(currency: str) -> list[str]:
    keys = []
    for indicator in INDICATORS:
        key = LEVEL_KEYS[indicator].get(currency)
        if key:
            keys.append(key)
    # The surprise page counts the whole release calendar of the country, not
    # only the four levels; add every store key carrying this currency prefix.
    prefixes = {"USD": "", "CHF": "CH ", "JPY": "JP ", "GBP": "UK ",
                "AUD": "AU ", "CAD": "CA ", "EUR": "EU ", "NZD": "NZ "}
    prefix = prefixes[currency]
    for path in releases.RELEASES_DIR.glob("*.json"):
        name = path.stem
        if prefix:
            if name.startswith(prefix) and name not in keys:
                keys.append(name)
        elif not any(name.startswith(other) for other in
                     ("AU ", "CA ", "CH ", "CN ", "EU ", "JP ", "NZ ", "UK ")):
            if name not in keys:
                keys.append(name)
    return keys


def _surprise_gauges(as_of: date, window_days: int) -> list[dict[str, Any]]:
    reference = _reference("eco_surprise")
    captured = {item["label"]: item for item in reference["gauges"]}
    gauges = []
    for currency in ("USD", "GBP", "EUR", "AUD", "NZD", "CAD", "JPY", "CHF"):
        beats, total = _surprise_counts(currency, as_of, window_days)
        if total:
            gauges.append({
                "label": currency,
                "value": round(beats / total * 100, 2),
                "printed": round(beats / total * 100),
                "source": "release store",
                "beats": beats,
                "releases": total,
            })
        else:
            item = captured[currency]
            gauges.append({
                "label": currency,
                "value": item["value"],
                "printed": item["printed"],
                "source": "reference",
                "beats": None,
                "releases": None,
            })
    for label in ("ZAR", "GER", "CHY"):
        item = captured[label]
        gauges.append({
            "label": label,
            "value": item["value"],
            "printed": item["printed"],
            "source": "reference",
            "beats": None,
            "releases": None,
        })
    return gauges


def eco_surprise(as_of: str | None = None, window_days: int = SURPRISE_WINDOW_DAYS) -> dict[str, Any]:
    """Eco Surprise Index: the eight major gauges plus the reference's others."""
    day = _as_of(as_of)
    window_days = max(7, min(window_days, 120))
    reference = _reference("eco_surprise")
    gauges = _surprise_gauges(day, window_days)
    majors = [item for item in gauges if item["label"] in
              ("USD", "GBP", "EUR", "AUD", "NZD", "CAD", "JPY", "CHF")]
    average = round(sum(item["value"] for item in majors) / len(majors)) if majors else None
    try_row = next((item for item in reference["ranking"] if item["currency"] == "TRY"), None)
    # The reference's ranking table has eleven rows: every gauge except GER
    # (its gauge is the Euro area's economy) plus TRY, which has a rank but no
    # gauge.  Keep that shape instead of ranking all eleven gauge labels.
    ranking_rows = [item for item in gauges if item["label"] != "GER"]
    if try_row is not None:
        ranking_rows.append({"label": "TRY", "value": try_row["score"],
                             "printed": round(try_row["score"]), "source": "reference",
                             "beats": None, "releases": None})
    ranking = sorted(ranking_rows, key=lambda item: item["value"], reverse=True)
    live = {item["label"] for item in gauges if item["source"] == "release store"}
    reference_series = reference["history"]
    live_tail = {}
    for label in live:
        beats, total = _surprise_counts(label, day, window_days)
        if total:
            live_tail[label] = {"date": day.isoformat(), "score": round(beats / total * 100, 2)}
    dates, series = _merge_history(reference_series, live_tail)
    return {
        "status": "live" if live else "fixture",
        "retrieved_at": datetime.now(tz=UTC).isoformat(),
        "snapshot": reference["snapshot"],
        "title": reference["title"],
        "description": reference["description"],
        "window_days": window_days,
        "gauges": gauges,
        "average": {"label": "AVG", "value": average,
                    "printed": average,
                    "source": "computed" if live else "reference"},
        "ranking": ranking,
        "history": {"dates": dates, "series": series},
        "coverage": {
            "live_gauges": len(live),
            "reference_gauges": len(gauges) - len(live),
            "reference_points": sum(len(points) for points in reference_series.values()),
        },
        "global_note": reference["global_note"],
        "method_note": (
            "Gauge = share of the currency's releases in the trailing window whose actual "
            "exceeded forecast (direction-agnostic, as in the reference; weekly jobless "
            "claims are excluded as high-frequency duplicates). The reference's USD "
            "46.15 % is 6 of 13; this store sees 6 of 12 comparable prints, so the "
            "gauge can differ by one denominator. Where the store has no regional "
            "releases (GER, CHY, ZAR) the capture is served and labelled. AVG is the "
            "mean of the eight majors."
        ),
        "source": "investing.com economic calendar (occurrences history)",
    }


# --- Stock Surprise -----------------------------------------------------------

def stock_surprise(as_of: str | None = None) -> dict[str, Any]:
    """Stock Surprise Meter: the reference's stock-specific gauges."""
    _as_of(as_of)
    reference = _reference("stock_surprise")
    captured = {item["label"]: item for item in reference["gauges"]}
    gauges = []
    for symbol, currency, market in STOCK_MARKETS:
        item = captured[symbol]
        gauges.append({
            "symbol": symbol,
            "currency": currency,
            "market": market,
            "value": item["value"],
            "printed": item.get("printed", round(item["value"])),
            "source": "reference",
        })
    average = reference["average"]["value"]
    return {
        "status": "fixture",
        "retrieved_at": datetime.now(tz=UTC).isoformat(),
        "snapshot": reference["snapshot"],
        "title": reference["title"],
        "source_label": reference["source"],
        "gauges": gauges,
        "average": {"label": "AVG", "value": average},
        "about": reference["about"],
        "average_note": reference["average_note"],
        "method_note": (
            "The reference's stock gauge weights each economy's releases for equity "
            "impact (a CPI beat is not automatically bullish for stocks). That weight "
            "is not published and the release store does not carry it, so the eight "
            "gauges are served from the 21/10/2026 capture with source='reference' "
            "instead of substituting the plain Eco Surprise share."
        ),
        "source": "A1 EdgeFinder Pro capture (21/10/2026)",
    }


# --- Real Yield History -------------------------------------------------------

def _cpi_months(as_of: date) -> dict[date, float]:
    """CPI YoY keyed by its *release month*, which is what the reference plots.

    The reference's monthly table aligns each CPI print with the month it was
    published (Dec '24 is the 2.7 % released 11/12/2024; Apr '26 is the 3.3 %
    released 10/04/2026), not with the month the index refers to.  Keying by
    ``reference_period`` instead shifts the whole series one month late — the
    mistake this docstring used to describe as parity.
    """
    out: dict[date, float] = {}
    for row in releases.select_releases("CPI YoY", published=True):
        day = _parse_day(row.get("date"))
        if day is None or day > as_of or row.get("actual") is None:
            continue
        try:
            value = round(float(row["actual"]), 4)
        except (TypeError, ValueError):
            continue
        out[date(day.year, day.month, 1)] = value
    return out


def _rates_by_month(as_of: date, months: list[date]) -> dict[date, float]:
    rows = _rows("Interest Rates (Fed Funds)")
    if not months:
        return {}
    window_start = months[0]
    window_end = (months[-1].replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    rows = [row for row in rows if window_start <= row[0] <= min(as_of, window_end)]
    if not rows:
        return {}
    first_month = rows[0][0].replace(day=1)
    last_month = rows[-1][0].replace(day=1)
    out: dict[date, float] = {}
    dates = [row[0] for row in rows]
    for month in months:
        if month < first_month or month > last_month:
            continue
        end = (month.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        index = bisect_right(dates, end) - 1
        if index >= 0:
            out[month] = round(rows[index][1], 4)
    return out


def real_yield_history(as_of: str | None = None, months: int = 49) -> dict[str, Any]:
    """Real Yield History page: monthly rate, CPI and rate − CPI."""
    day = _as_of(as_of)
    months = max(12, min(months, 120))
    reference = _reference("real_yield")
    cpi = _cpi_months(day)
    if not cpi:
        raise KeyError("real-yield history: no published CPI in the release store")
    end = max(cpi)
    # The reference carries the last known print through months without a
    # release: Nov '25 had no print (the October report was skipped) and shows
    # Oct's 3.0 %, and the current month shows the latest print until its own
    # arrives. Reproduce that and flag every carried point.
    trailing = max(end, day.replace(day=1))
    points = []
    months_in_window: list[date] = []
    for step in range(months - 1, -1, -1):
        absolute = trailing.year * 12 + trailing.month - 1 - step
        month = date(absolute // 12, absolute % 12 + 1, 1)
        months_in_window.append(month)
    for index, month in enumerate(months_in_window):
        value = cpi.get(month)
        carried = False
        if value is None and month > min(cpi):
            previous = next((cpi[prior] for prior in reversed(months_in_window[:index])
                             if prior in cpi), None)
            if previous is not None:
                value = previous
                carried = True
        points.append({
            "period": month.isoformat()[:7],
            "label": month.strftime("%b '%y"),
            "interest_rate": None,
            "cpi_yoy": value,
            "cpi_carried_forward": carried,
            "real_yield": None,
        })
    rates = _rates_by_month(day, [date.fromisoformat(f"{point['period']}-01") for point in points])
    for point in points:
        month = date.fromisoformat(f"{point['period']}-01")
        point["interest_rate"] = rates.get(month)
        if point["interest_rate"] is not None and point["cpi_yoy"] is not None:
            point["real_yield"] = round(point["interest_rate"] - point["cpi_yoy"], 2)
    complete = [point for point in points if point["real_yield"] is not None]
    return {
        "status": "live",
        "retrieved_at": datetime.now(tz=UTC).isoformat(),
        "snapshot": reference["snapshot"],
        "title": reference["title"],
        "points": points,
        "complete_months": len(complete),
        "latest": complete[-1] if complete else None,
        "legend": reference["legend"],
        "method_note": (
            "CPI YoY is keyed by its release month, as the reference plots it; the "
            "interest rate is the Fed Funds value in force in that month. Real Yield "
            "= rate − CPI; a month without both legs has no bar. A month with no CPI "
            "release carries the previous print (flagged cpi_carried_forward), as the "
            "reference does for Nov '25. The rate series "
            "starts at its first release inside the window and stops at its last "
            "release, so Oct '22 and the current month stay partial."
        ),
        "source": "investing.com economic calendar (occurrences history)",
    }


# --- Carry Trade --------------------------------------------------------------

def _policy_rates(as_of: date) -> tuple[dict[str, float], dict[str, str]]:
    rates: dict[str, float] = {}
    sources: dict[str, str] = {}
    for currency in CURRENCIES:
        key = LEVEL_KEYS["interest_rate"][currency]
        row = _latest(key, as_of)
        if row is not None:
            rates[currency] = round(row[1], 4)
            sources[currency] = "release store"
    reference = _reference("carry_trade")["rows"]
    for currency in ("TRY", "ZAR"):
        row = next((item for item in reference
                    if item["symbol"].startswith(currency) or item["symbol"].endswith(currency)), None)
        if row is None:
            continue
        value = row["base_rate"] if row["symbol"].startswith(currency) else row["quote_rate"]
        rates[currency] = value
        sources[currency] = "reference"
    return rates, sources


def carry_trade(as_of: str | None = None) -> dict[str, Any]:
    """Carry Trade Scanner: the reference's twenty pairs from policy rates."""
    day = _as_of(as_of)
    reference = _reference("carry_trade")
    rates, sources = _policy_rates(day)
    rows = []
    for item in reference["rows"]:
        symbol = item["symbol"]
        base, quote = symbol[:3], symbol[3:]
        base_rate, quote_rate = rates.get(base), rates.get(quote)
        if base_rate is None or quote_rate is None:
            continue
        rows.append({
            "symbol": symbol,
            "base": base,
            "quote": quote,
            "base_rate": base_rate,
            "quote_rate": quote_rate,
            "divergence": round(abs(base_rate - quote_rate), 2),
            "direction": "Buy" if base_rate > quote_rate else "Sell" if quote_rate > base_rate else "Flat",
            "rate_source": ("reference" if "reference" in (sources.get(base), sources.get(quote))
                            else "release store"),
        })
    missing = [item["symbol"] for item in reference["rows"]
               if item["symbol"] not in {row["symbol"] for row in rows}]
    captured_rows = any(row["rate_source"] == "reference" for row in rows)
    return {
        "status": "partial" if captured_rows or missing else "live",
        "retrieved_at": datetime.now(tz=UTC).isoformat(),
        "snapshot": reference["snapshot"],
        "title": reference["title"],
        "rows": rows,
        "missing_pairs": missing,
        "rates": [{"currency": currency, "rate": rate, "source": sources[currency]}
                  for currency, rate in sorted(rates.items())],
        "explained": reference["explained"],
        "broker_note": reference["broker_note"],
        "method_note": (
            "Divergence = |base policy rate − quote policy rate|; direction is Buy "
            "when the base pays more and Sell when the quote pays more. The pair order "
            "is the reference's. TRY/ZAR rates come from the capture (no approved "
            "series in the release store) and are flagged per row."
        ),
        "source": "investing.com economic calendar (occurrences history) + reference capture",
    }
