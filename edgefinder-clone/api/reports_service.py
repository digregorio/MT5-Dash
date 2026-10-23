"""Report pages the reference publishes and this system had no source for.

Everything here is derived from stores the product already mines — the
investing.com release store, the CFTC/price stores and the FXSSI retail book —
so a page can be filled without inventing a provider:

* ``eco_board`` — the Eco Surprise Index / Eco Strength Index material: every
  published release in a window, plus one row per currency with its strength
  score, bias and the four macro levels the reference's table prints (GDP
  growth, unemployment, interest rate, CPI YoY).
* ``stock_surprise`` — the Stock Surprise Meter: one gauge per stock market,
  scored as the share of that market's economic releases that beat forecast.
* ``crowd_board`` — the Crowd Sentiment page: the retail book per instrument.
* ``ratio_series`` — Market Spreads (BTC/GOLD), computed from stored daily bars.
* ``annual_seasonality`` — Seasonality Scanners (Annual Seasonality): the
  year × month return matrix behind the monthly average.
* ``technical_scanner`` — Momentum / Volatility / Market heatmaps over every
  instrument with stored bars.

Derivations are named in each payload's ``method_note``; nothing is substituted
when a store is empty, and every row carries its source.
"""
from __future__ import annotations

import logging
import statistics
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from data import history as history_store
from providers import investing_calendar as releases

logger = logging.getLogger(__name__)
UTC = timezone.utc

# Region key prefix of the release store -> ISO currency code it prints.
REGION_CURRENCY = {
    "AU": "AUD", "CA": "CAD", "CH": "CHF", "CN": "CNY", "EU": "EUR",
    "JP": "JPY", "NZ": "NZD", "UK": "GBP",
}

# The reference's Stock Surprise Meter gauges, in its own order, with the
# release-store region each market's score is computed from.
STOCK_MARKETS = [
    ("SPX500", "US", "United States"),
    ("UK100", "UK", "United Kingdom"),
    ("DAX", "EU", "Germany / Euro area"),
    ("NIKKEI", "JP", "Japan"),
    ("NZX50", "NZ", "New Zealand"),
    ("TSX", "CA", "Canada"),
    ("AU200", "AU", "Australia"),
    ("CH20", "CH", "Switzerland"),
]

# The four levels the Eco Strength table prints, per currency.
STRENGTH_LEVELS = {
    "GDP": ("GDP Growth QoQ", "GDP Growth MoM", "GDP Growth YoY"),
    "Unemployment": ("Unemployment Rate %",),
    "InterestRate": ("Interest Rates (Fed Funds)", "Interest Rates (ECB)", "Interest Rates (BoE)",
                     "Interest Rates (BoJ)", "Interest Rates (RBA)", "Interest Rates (BoC)",
                     "Interest Rates (RBNZ)", "Interest Rates (SNB)"),
    "CPI": ("CPI YoY",),
}


def _split_key(key: str) -> tuple[str | None, str]:
    """``"AU CPI YoY"`` -> ``("AU", "CPI YoY")``; a US key has no prefix."""
    head, _, rest = key.partition(" ")
    if head in REGION_CURRENCY and rest:
        return head, rest
    return None, key


def _currency_of(key: str) -> str:
    region, _ = _split_key(key)
    return REGION_CURRENCY.get(region or "", "USD")


def _published(key: str, limit: int = 400) -> list[dict[str, Any]]:
    rows = releases.select_releases(key, limit=limit, published=True)
    return rows or []


def _verdict(actual: Any, forecast: Any) -> str | None:
    """Bullish / Bearish / Neutral of one release against its own forecast."""
    if actual is None or forecast is None:
        return None
    try:
        delta = float(actual) - float(forecast)
    except (TypeError, ValueError):
        return None
    if delta > 0:
        return "Bullish"
    if delta < 0:
        return "Bearish"
    return "Neutral"


def _cutoff(window_days: int) -> datetime:
    return datetime.now(tz=UTC) - timedelta(days=window_days)


def _release_time(row: dict[str, Any]) -> datetime | None:
    stamp = row.get("occurrence_time") or row.get("date")
    if not stamp:
        return None
    try:
        parsed = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def recent_releases(window_days: int = 90, keys: list[str] | None = None) -> list[dict[str, Any]]:
    """Every published release in the window, newest first, with its verdict."""
    cutoff = _cutoff(window_days)
    out: list[dict[str, Any]] = []
    for key in (keys if keys is not None else list(releases.EVENT_IDS)):
        for row in _published(key):
            when = _release_time(row)
            if when is None or when < cutoff:
                continue
            out.append({
                "key": key,
                "currency": _currency_of(key),
                "indicator": _split_key(key)[1],
                "date": row.get("date") or str(when)[:10],
                "occurrence_time": row.get("occurrence_time"),
                "reference_period": row.get("reference_period"),
                "actual": row.get("actual"),
                "forecast": row.get("forecast"),
                "previous": row.get("previous"),
                "unit": row.get("unit"),
                "verdict": _verdict(row.get("actual"), row.get("forecast")),
                "source": "investing.com economic calendar (occurrences history)",
            })
    out.sort(key=lambda item: item.get("occurrence_time") or "", reverse=True)
    return out


def _latest_published(key: str) -> dict[str, Any] | None:
    rows = _published(key)
    return rows[-1] if rows else None


def _level(currency: str, keys: tuple[str, ...]) -> dict[str, Any] | None:
    """Newest published reading of the first of ``keys`` this currency has."""
    for name in keys:
        store_key = name if currency == "USD" else f"{currency} {name}"
        if store_key not in releases.EVENT_IDS:
            continue
        row = _latest_published(store_key)
        if row is None:
            continue
        return {
            "key": store_key,
            "value": row.get("actual"),
            "unit": row.get("unit"),
            "date": row.get("date"),
            "forecast": row.get("forecast"),
        }
    return None


def eco_board(window_days: int = 90) -> dict[str, Any]:
    """Eco Surprise Index + Eco Strength Index material."""
    rows = recent_releases(window_days)
    by_currency: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if row.get("verdict"):
            by_currency.setdefault(row["currency"], []).append(row)

    currencies: list[dict[str, Any]] = []
    for currency in sorted(by_currency):
        votes = by_currency[currency]
        bullish = sum(1 for row in votes if row["verdict"] == "Bullish")
        bearish = sum(1 for row in votes if row["verdict"] == "Bearish")
        neutral = len(votes) - bullish - bearish
        # Strength = share of the country's releases that beat forecast, on the
        # reference's 0…100 axis (it prints the same scale for every currency).
        strength = round(bullish / len(votes) * 100) if votes else None
        previous_strength = None
        older = [row for row in votes[1:]]
        if older:
            previous_strength = round(sum(1 for row in older if row["verdict"] == "Bullish") / len(older) * 100)
        bias = "Neutral"
        if strength is not None:
            bias = "Bullish" if strength >= 60 else "Bearish" if strength <= 40 else "Neutral"
        levels = {name: _level(currency, keys) for name, keys in STRENGTH_LEVELS.items()}
        currencies.append({
            "currency": currency,
            "bias": bias,
            "strength": strength,
            "delta": None if previous_strength is None else strength - previous_strength,
            "bullish": bullish,
            "bearish": bearish,
            "neutral": neutral,
            "releases": len(votes),
            "levels": levels,
        })
    currencies.sort(key=lambda row: (row["strength"] is None, -(row["strength"] or 0)))
    return {
        "window_days": window_days,
        "rows": currencies,
        "releases": rows,
        "method_note": (
            "Strength = share of the country's economic releases in the window that beat their own "
            "forecast (0–100), computed from the investing.com release store this product mines. "
            "Bias follows the reference's bands: ≥60 Bullish, ≤40 Bearish, otherwise Neutral. "
            "Δ is the same share excluding the newest release."
        ),
        "source": "investing.com economic calendar (occurrences history)",
    }


def stock_surprise(window_days: int = 90) -> dict[str, Any]:
    """Stock Surprise Meter: the eight gauges plus their average."""
    board = eco_board(window_days)
    by_currency = {row["currency"]: row for row in board["rows"]}
    region_currency = {region: REGION_CURRENCY.get(region, "USD") for _, region, _ in STOCK_MARKETS}
    gauges = []
    for symbol, region, name in STOCK_MARKETS:
        row = by_currency.get(region_currency[region])
        gauges.append({
            "symbol": symbol,
            "region": region,
            "market": name,
            "score": row["strength"] if row else None,
            "bias": row["bias"] if row else None,
            "releases": row["releases"] if row else 0,
        })
    scored = [gauge["score"] for gauge in gauges if gauge["score"] is not None]
    return {
        "gauges": gauges,
        "average": round(sum(scored) / len(scored)) if scored else None,
        "window_days": window_days,
        "method_note": (
            "Each gauge is the share of that market's economic releases in the window that beat "
            "forecast — the reference's own definition (\"the majority of key economic metrics "
            "recently beat/missed expectations\"). The average is the mean of the eight."
        ),
        "source": board["source"],
    }


def crowd_board() -> dict[str, Any]:
    """Crowd Sentiment page: the retail book per instrument."""
    from providers.sentiment import CrowdSentimentAdapter

    adapter = CrowdSentimentAdapter()
    try:
        readings = adapter.readings()
    except Exception as exc:  # noqa: BLE001 - a provider failure must not break the page
        logger.warning("crowd board unavailable: %s", exc)
        return {"status": "missing", "rows": [], "source": "FXSSI Current Ratio", "reason": str(exc)}
    rows = []
    for symbol, reading in sorted(readings.items()):
        rows.append({
            "symbol": symbol,
            "long_pct": reading.long_pct,
            "short_pct": reading.short_pct,
            "bias": reading.bias,
            "source_signal": reading.source_signal,
            "observed_at": reading.observed_at,
        })
    return {
        "status": "live",
        "rows": rows,
        "source": next(iter(readings.values())).source if readings else "FXSSI Current Ratio",
        "method_note": (
            "Retail long/short shares per instrument. The bias follows the crowd's own side, "
            "Neutral within 10 p.p. of a flat book (the reference prints \"Crowd is mixed\")."
        ),
    }


def _stored_symbols() -> list[str]:
    """Every instrument the daily-bars store holds (the scanner's universe)."""
    directory = Path(history_store._DAILY_DIR)  # noqa: SLF001 - same package, single source of truth
    try:
        return sorted(path.stem for path in directory.glob("*.json"))
    except OSError:
        return []


def _bars(symbol: str, limit: int = 400) -> list[dict[str, Any]]:
    try:
        return history_store.load_daily_bars(symbol.strip().upper(), limit=limit) or []
    except Exception:  # noqa: BLE001 - a store read must never break a page
        return []


def ratio_series(base: str, quote: str, points: int = 180) -> dict[str, Any]:
    """Market Spreads: one stored-bar ratio (BTC/GOLD) as a line series."""

    def closes(symbol: str) -> list[dict[str, Any]]:
        return [bar for bar in _bars(symbol, points) if bar.get("close")][-points:]

    left, right = closes(base), closes(quote)
    if not left or not right:
        return {
            "status": "missing",
            "base": base.upper(),
            "quote": quote.upper(),
            "points": [],
            "source": "Stored daily bars",
            "reason": "one of the legs has no stored daily bars",
        }
    indexed = {bar["date"]: bar for bar in left}
    series = []
    for bar in right:
        other = indexed.get(bar["date"])
        if other is None:
            continue
        series.append({
            "date": bar["date"],
            "base_close": other["close"],
            "quote_close": bar["close"],
            "ratio": round(other["close"] / bar["close"], 6) if bar["close"] else None,
        })
    latest = series[-1] if series else None
    change = None
    if len(series) > 1 and series[0]["ratio"]:
        change = round((series[-1]["ratio"] - series[0]["ratio"]) / series[0]["ratio"] * 100, 2)
    return {
        "status": "live" if series else "missing",
        "base": base.upper(),
        "quote": quote.upper(),
        "points": series,
        "latest": latest,
        "change_pct": change,
        "method_note": (
            f"{base.upper()} closed ÷ {quote.upper()} closed on every session both have a stored bar; "
            "change % is measured across the whole window shown."
        ),
        "source": "Stored daily bars (provider history store)",
    }


def annual_seasonality(symbol: str) -> dict[str, Any]:
    """Seasonality Scanners: the year × month return matrix.

    Same arithmetic as the Monthly Seasonality page — close of a month's last
    stored session over that month's first, in percent — but kept per year so the
    matrix behind the monthly average is visible instead of only its mean.
    """
    symbol = symbol.strip().upper()
    closes: list[tuple[datetime, float]] = []
    for bar in _bars(symbol, 4000):
        close = bar.get("close")
        if close is None:
            continue
        try:
            stamp = datetime.fromisoformat(f"{str(bar.get('date'))[:10]}T00:00:00+00:00")
        except ValueError:
            continue
        closes.append((stamp, float(close)))
    # Same month-over-month arithmetic as the Monthly Seasonality page
    # (`data.history.monthly_returns`), so the matrix and the table agree.
    returns = {
        (year, month): round(value, 2)
        for (year, month), value in history_store.monthly_returns(closes).items()
    }
    years = sorted({year for year, _ in returns})
    months = []
    for month in range(1, 13):
        values = [returns[(year, month)] for year in years if (year, month) in returns]
        months.append({
            "month": date(2000, month, 1).strftime("%B"),
            "avg_return_pct": round(statistics.fmean(values), 2) if values else None,
            "win_rate": round(sum(1 for value in values if value > 0) / len(values) * 100) if values else None,
            "years": len(values),
        })
    matrix = [
        {
            "year": year,
            "returns": {str(month): returns.get((year, month)) for month in range(1, 13)},
            "total_pct": round(sum(value for month in range(1, 13)
                                   if (value := returns.get((year, month))) is not None), 2),
        }
        for year in reversed(years)
    ]
    return {
        "symbol": symbol,
        "years": years,
        "months": months,
        "matrix": matrix,
        "method_note": (
            "Return per calendar month of each stored year (close-to-close, %), from the same daily "
            "series the Monthly Seasonality page averages. A cell is empty when that year has no "
            "stored bar pair for the month."
        ),
        "source": "Daily bars (provider history store)",
    }


def technical_scanner(mode: str = "momentum", lookback: int = 20) -> dict[str, Any]:
    """Momentum / Volatility / Market heatmaps over every instrument with bars."""
    mode = mode if mode in {"momentum", "volatility", "market"} else "momentum"
    rows: list[dict[str, Any]] = []
    for entry in _stored_symbols():
        bars = _bars(entry, lookback + 40)
        closes = [bar.get("close") for bar in bars if bar.get("close") is not None]
        if len(closes) < lookback + 1:
            continue
        window = closes[-(lookback + 1):]
        change = (window[-1] - window[0]) / window[0] * 100 if window[0] else None
        returns = [
            (window[index] - window[index - 1]) / window[index - 1]
            for index in range(1, len(window)) if window[index - 1]
        ]
        volatility = None
        if len(returns) > 1:
            volatility = round(statistics.stdev(returns) * (252 ** 0.5) * 100, 2)
        if mode == "momentum":
            score = change
        elif mode == "volatility":
            score = volatility
        else:
            score = change
        rows.append({
            "symbol": entry,
            "last": closes[-1],
            "change_pct": None if change is None else round(change, 2),
            "volatility_pct": volatility,
            "score": None if score is None else round(score, 2),
            "bias": None if change is None else ("Bullish" if change > 0 else "Bearish" if change < 0 else "Neutral"),
            "last_bar": bars[-1].get("date"),
        })
    rows.sort(key=lambda row: (row["score"] is None, -(row["score"] or 0)))
    return {
        "mode": mode,
        "lookback": lookback,
        "rows": rows,
        "method_note": (
            f"{lookback}-session {'price change (%)' if mode != 'volatility' else 'annualised standard deviation of daily returns (%)'} "
            "computed from the stored daily bars of every instrument that has them. Instruments "
            "without stored bars are absent rather than filled with a fixture."
        ),
        "source": "Stored daily bars (provider history store)",
    }


def cache_note() -> str:
    return "Derived from the same stores the scorecard reads; no separate provider call."
