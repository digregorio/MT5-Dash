"""Curated multi-asset development catalog and deterministic fixtures."""
from __future__ import annotations

import math
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from api.aliases import aliases_for

UTC = timezone.utc
ASSET_CLASSES = ["commodities", "forex", "indices", "rates", "crypto", "equities", "etfs"]


def fixture_now() -> datetime:
    """Fixture clock: the last closed session (16:00 UTC on a trading day).

    The fixture dashboard is not frozen in time — it advances with the calendar
    the same way a market does: weekdays roll forward at 16:00 UTC, weekends
    stay pinned to Friday. `EF_FIXTURE_CLOCK` (ISO datetime) overrides it for
    tests and deterministic replay.
    """
    override = os.getenv("EF_FIXTURE_CLOCK")
    if override:
        return datetime.fromisoformat(override).astimezone(UTC)
    now = datetime.now(tz=UTC)
    session = now.replace(hour=16, minute=0, second=0, microsecond=0)
    if session > now:  # before today's close, use yesterday
        session -= timedelta(days=1)
    while session.weekday() >= 5:  # Sat/Sun -> Friday
        session -= timedelta(days=1)
    return session


def asset(symbol: str, name: str, asset_class: str, sector: str, instrument_type: str = "reference") -> dict[str, Any]:
    """Build the canonical instrument-shaped fixture record.

    A development mapping is deliberately namespaced instead of pretending that
    the UI symbol is a real broker/exchange identifier.

    ``aliases`` carries every other name that means this instrument (US30 → DOW,
    DJI, DJIA, …). It is served with the instrument so a caller can see the
    spellings the API accepts without keeping a second list in sync — see
    ``api/aliases.py``.
    """
    return {
        "id": f"instrument:{symbol.lower()}:development",
        "symbol": symbol,
        "name": name,
        "asset_class": asset_class,
        "subclass": sector,
        "sector": sector,
        "instrument_type": instrument_type,
        "currency": "USD",
        # FX symbols encode their local macro legs; non-FX instruments are
        # priced in USD and deliberately retain that explicit scope.
        "base_currency": symbol[:3] if asset_class == "forex" and len(symbol) == 6 else "USD",
        "quote_currency": symbol[3:] if asset_class == "forex" and len(symbol) == 6 else None,
        "provider_symbols": {"market_data": f"development:{symbol}"},
        "provider_symbol": None,
        "aliases": list(aliases_for(symbol)[1:]),
        "coverage": ["quote", "ohlcv", "technical", "macro"],
        "optional_modules": ["sentiment", "positioning", "seasonality"],
    }


# This is the development universe. It is deliberately broad and provider-neutral;
# a live adapter may add broker/exchange-specific symbols later.
ASSETS = [
    asset("USOIL", "US crude oil", "commodities", "energy", "cfd_or_reference"),
    asset("UKOIL", "Brent crude oil", "commodities", "energy", "cfd_or_reference"),
    asset("NATGAS", "Natural gas", "commodities", "energy", "cfd_or_reference"),
    asset("XAUUSD", "Gold spot / US dollar", "commodities", "precious_metals", "spot"),
    asset("XAGUSD", "Silver", "commodities", "metals"),
    asset("COPPER", "Copper", "commodities", "industrial_metals"),
    asset("WHEAT", "Wheat", "commodities", "agriculture"),
    asset("CORN", "Corn", "commodities", "agriculture"),
    asset("EURUSD", "Euro / US dollar", "forex", "major"),
    asset("GBPUSD", "British pound / US dollar", "forex", "major"),
    asset("USDJPY", "US dollar / Japanese yen", "forex", "major"),
    asset("AUDUSD", "Australian dollar / US dollar", "forex", "major"),
    asset("USDCAD", "US dollar / Canadian dollar", "forex", "major"),
    asset("USDCHF", "US dollar / Swiss franc", "forex", "major"),
    asset("NZDUSD", "New Zealand dollar / US dollar", "forex", "major"),
    asset("EURGBP", "Euro / British pound", "forex", "cross"),
    asset("US30", "Dow Jones Industrial Average", "indices", "us_equity"),
    asset("US500", "S&P 500", "indices", "us_equity"),
    asset("NAS100", "Nasdaq 100", "indices", "us_equity"),
    asset("GER40", "DAX 40", "indices", "europe_equity"),
    asset("UK100", "FTSE 100", "indices", "europe_equity"),
    asset("JPN225", "Nikkei 225", "indices", "asia_equity"),
    asset("VIX", "CBOE volatility index", "indices", "volatility"),
    asset("US10Y", "US 10-year Treasury yield", "rates", "sovereign"),
    asset("US02Y", "US 2-year Treasury yield", "rates", "sovereign"),
    asset("DXY", "US Dollar Index", "rates", "currency_index"),
    asset("BTCUSD", "Bitcoin / US dollar", "crypto", "layer_1"),
    asset("ETHUSD", "Ether / US dollar", "crypto", "layer_1"),
    asset("SOLUSD", "Solana / US dollar", "crypto", "layer_1"),
    asset("AAPL", "Apple", "equities", "technology", "equity"),
    asset("MSFT", "Microsoft", "equities", "technology", "equity"),
    asset("NVDA", "NVIDIA", "equities", "semiconductors", "equity"),
    asset("TSLA", "Tesla", "equities", "automotive", "equity"),
    asset("AMZN", "Amazon", "equities", "consumer", "equity"),
    asset("META", "Meta Platforms", "equities", "technology", "equity"),
    asset("SPY", "SPDR S&P 500 ETF", "etfs", "broad_market", "etf"),
    asset("QQQ", "Invesco QQQ ETF", "etfs", "technology", "etf"),
    asset("GLD", "SPDR Gold Shares", "etfs", "commodities", "etf"),
    asset("TLT", "iShares 20+ Year Treasury Bond ETF", "etfs", "rates", "etf"),
    # Reference Top Setups / regional pages also expose these instruments. They
    # are catalogued explicitly; provider proxies and missing macro coverage are
    # surfaced rather than collapsing them into a neighboring market.
    asset("AUDNZD", "Australian dollar / New Zealand dollar", "forex", "cross"),
    asset("AUDCAD", "Australian dollar / Canadian dollar", "forex", "cross"),
    asset("AUDCHF", "Australian dollar / Swiss franc", "forex", "cross"),
    asset("AUDJPY", "Australian dollar / Japanese yen", "forex", "cross"),
    asset("EURAUD", "Euro / Australian dollar", "forex", "cross"),
    asset("EURCAD", "Euro / Canadian dollar", "forex", "cross"),
    asset("EURCHF", "Euro / Swiss franc", "forex", "cross"),
    asset("EURJPY", "Euro / Japanese yen", "forex", "cross"),
    asset("EURNZD", "Euro / New Zealand dollar", "forex", "cross"),
    asset("GBPAUD", "British pound / Australian dollar", "forex", "cross"),
    asset("GBPCAD", "British pound / Canadian dollar", "forex", "cross"),
    asset("GBPCHF", "British pound / Swiss franc", "forex", "cross"),
    asset("GBPJPY", "British pound / Japanese yen", "forex", "cross"),
    asset("GBPNZD", "British pound / New Zealand dollar", "forex", "cross"),
    asset("CADCHF", "Canadian dollar / Swiss franc", "forex", "cross"),
    asset("CADJPY", "Canadian dollar / Japanese yen", "forex", "cross"),
    asset("CHFJPY", "Swiss franc / Japanese yen", "forex", "cross"),
    asset("NZDCAD", "New Zealand dollar / Canadian dollar", "forex", "cross"),
    asset("NZDCHF", "New Zealand dollar / Swiss franc", "forex", "cross"),
    asset("NZDJPY", "New Zealand dollar / Japanese yen", "forex", "cross"),
    asset("USDZAR", "US dollar / South African rand", "forex", "cross"),
    asset("PLATINUM", "Platinum spot", "commodities", "precious_metals", "spot"),
    asset("RUSSELL", "Russell 2000", "indices", "us_equity"),
    asset("CHINA50", "China A50", "indices", "asia_equity"),
    asset("AU200", "ASX 200", "indices", "asia_equity"),
    asset("NZX50", "NZX 50", "indices", "asia_equity"),
    asset("CH20", "Swiss Market Index", "indices", "europe_equity"),
]


def _seed(symbol: str) -> int:
    return sum(ord(char) * (index + 3) for index, char in enumerate(symbol))


def _base_price(asset_record: dict[str, Any]) -> float:
    symbol = asset_record["symbol"]
    fixed = {"USOIL": 68.42, "UKOIL": 72.18, "XAUUSD": 2498.6, "XAGUSD": 28.74, "BTCUSD": 108420.0, "ETHUSD": 4280.0, "US10Y": 4.08, "US02Y": 3.74, "DXY": 103.4, "VIX": 17.9}
    if symbol in fixed:
        return fixed[symbol]
    return round(0.8 + (_seed(symbol) % 7000) / 100, 2)


def _raw_factor(asset_record: dict[str, Any], offset: int) -> float:
    value = ((_seed(asset_record["symbol"]) + offset * 29) % 160 - 80) / 80
    return max(-1.0, min(1.0, value))


def _ts(dt: datetime) -> str:
    """ISO label with Z suffix (fixture timestamps follow the fixture clock)."""
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _factor(asset_record: dict[str, Any], key: str, label: str, weight: float, offset: int, source: str = "Development market fixture") -> dict[str, Any]:
    normalized = round(_raw_factor(asset_record, offset), 3)
    if key == "volatility_regime":
        direction = "elevated" if abs(normalized) > 0.55 else "contained"
    else:
        direction = "constructive" if normalized > 0.12 else "unfavorable" if normalized < -0.12 else "mixed"
    # Volatility is available context, but is explicitly direction-neutral.
    # Directional contributions are renormalized by build_asset_overview.
    return {
        "key": key,
        "label": label,
        "instrument_id": asset_record["id"],
        "raw_value": round(normalized * 100, 2),
        "raw_unit": "normalized_percentile",
        "normalized_value": normalized,
        "weight": weight,
        "contribution": None if key == "volatility_regime" else 0.0,
        "direction": direction,
        "direction_role": "direction_neutral" if key == "volatility_regime" else "directional",
        "source": source,
        "observed_at": _ts(fixture_now()),
        "retrieved_at": _ts(fixture_now()),
        "timezone": "UTC",
        "status": "fixture",
        "quality": "development_fixture",
        "calculation_version": "edgefinder-v0",
        "data_class": "derived",
    }


def build_asset_overview(asset_record: dict[str, Any]) -> dict[str, Any]:
    price = _base_price(asset_record)
    change_pct = round(_raw_factor(asset_record, 7) * 3.2, 2)
    factors = [
        _factor(asset_record, "technical_trend", "Technical trend", 0.35, 1),
        _factor(asset_record, "momentum", "Momentum", 0.15, 2),
        _factor(asset_record, "volatility_regime", "Volatility regime", 0.15, 3),
        _factor(asset_record, "macro_context", "Macro context", 0.25, 4, "Development macro fixture"),
    ]
    exclusions = [{"key": "positioning_sentiment", "reason": "No approved provider connected", "weight": 0.10, "status": "disabled"}]
    model_weight = 1.0
    enabled_weight = 0.35 + 0.15 + 0.15 + 0.25
    directional_weight = sum(factor["weight"] for factor in factors if factor["direction_role"] == "directional")
    for factor in factors:
        if factor["direction_role"] == "directional":
            factor["contribution"] = round(factor["normalized_value"] * factor["weight"] / directional_weight * 10, 2)
    score = round(sum(factor["contribution"] or 0 for factor in factors), 2)
    directional_values = [factor["normalized_value"] for factor in factors if factor["direction_role"] == "directional"]
    dispersion = round(max(directional_values) - min(directional_values), 3)
    positive = max((factor for factor in factors if factor["direction_role"] == "directional"), key=lambda factor: factor["contribution"] or -999)
    negative = min((factor for factor in factors if factor["direction_role"] == "directional"), key=lambda factor: factor["contribution"] or 999)
    conflict = positive["normalized_value"] > 0.35 and negative["normalized_value"] < -0.35
    # Neutral regime factors count as covered evidence, but not as direction.
    completeness = round(sum(factor["weight"] for factor in factors) / model_weight, 2)
    return {
        "instrument": asset_record,
        "quote": {
            "instrument_id": asset_record["id"],
            "last_price": price,
            "change_pct": change_pct,
            "change": round(price * change_pct / 100, 4),
            "currency": asset_record["currency"],
            "market_state": "fixture_session",
            "source": "Development market fixture",
            "observed_at": _ts(fixture_now()),
            "retrieved_at": _ts(fixture_now()),
            "timezone": "UTC",
            "status": "fixture",
            "is_stale": False,
            "data_class": "observed",
            "license_scope": "internal-development",
        },
        "score": {
            "instrument_id": asset_record["id"],
            "score": score,
            "scale": [-10, 10],
            "calculated_at": _ts(fixture_now()),
            "direction": _direction(score),
            "completeness": completeness,
            "model_version": "edgefinder-v0",
            "factors": factors,
            "exclusions": exclusions,
            "conflict": conflict,
            "conflict_label": "Directional factors disagree" if conflict else None,
            "strongest_positive_key": positive["key"],
            "strongest_negative_key": negative["key"],
            "dispersion": dispersion,
        },
        "quality": "fixture",
        "returns": {"1D": change_pct, "5D": round(change_pct * 1.8, 2), "1M": round(change_pct * 3.7, 2), "YTD": round(change_pct * 7.4, 2)},
        "macro_context": {"label": "Rates-sensitive / mixed", "normalized_value": round(_raw_factor(asset_record, 16), 2), "source": "Development macro fixture", "status": "fixture"},
        "modules": {
            "technical": {"status": "available", "source": "Development market fixture"},
            "macro": {"status": "partial", "source": "Development macro fixture"},
            "sentiment": {"status": "disabled", "reason": "No approved sentiment provider"},
            "positioning": {"status": "disabled", "reason": "No approved COT/positioning provider"},
            "seasonality": {"status": "disabled", "reason": "Seasonality calculator not connected"},
        },
    }


def _direction(score: float | None) -> str:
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


def build_chart(asset_record: dict[str, Any], timeframe: str, points: int) -> dict[str, Any]:
    base = _base_price(asset_record)
    seed = _seed(asset_record["symbol"])
    timeframe_steps = {"15M": timedelta(minutes=15), "1H": timedelta(hours=1), "4H": timedelta(hours=4), "1D": timedelta(days=1)}
    timeframe = timeframe.upper()
    step = timeframe_steps.get(timeframe, timedelta(days=1))
    start = fixture_now() - step * (points - 1)
    bars = []
    previous = base * (1 - ((_raw_factor(asset_record, 11) * 0.1)))
    for index in range(points):
        wave = math.sin((index + seed % 11) / 5.5) * base * 0.012
        drift = (index / max(1, points - 1) - 0.5) * base * _raw_factor(asset_record, 13) * 0.08
        close = max(0.0001, previous + wave * 0.12 + drift * 0.04)
        high = max(previous, close) * 1.004
        low = min(previous, close) * 0.996
        bars.append({"instrument_id": asset_record["id"], "source": "Development market fixture", "provider_symbol": f"development:{asset_record['symbol']}", "observed_at": _ts(fixture_now()), "retrieved_at": _ts(fixture_now()), "timezone": "UTC", "status": "fixture", "data_class": "observed", "license_scope": "internal-development", "timestamp": (start + step * index).isoformat(), "timeframe": timeframe, "open": round(previous, 5), "high": round(high, 5), "low": round(low, 5), "close": round(close, 5), "volume": 1000 + (seed + index * 73) % 9000})
        previous = close
    return {"symbol": asset_record["symbol"], "timeframe": timeframe, "bars": bars, "source": "Development market fixture", "status": "fixture", "overlays": {"ema20": round(base * 0.994, 5), "ema50": round(base * 0.987, 5), "ema200": round(base * 0.96, 5)}}
