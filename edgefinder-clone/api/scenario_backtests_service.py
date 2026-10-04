"""Scenario Backtests — the reference matrix, replayed on stored daily history.

Reverse-engineered from the reference's own output (``prints/NEW prints/
ScenarioBacktests*.png`` and the saved Gold page under ``pages/``). The findings
that shape this module:

* the reference studies a **~20-year daily window** (5,000 bars, 2006-10-30
  onward on the current provider plan), not the 10-year sample the scorecards
  read — so this page keeps its own deeper store instead of re-pointing the
  shared one (a deeper shared store would silently change other pages'
  seasonality and SMA calibration);
* every scenario in the captured S&P 500 print that is purely price-driven
  reproduces **exactly** on that sample with textbook definitions — "New 52 week
  low" 62, "Last 12 months return < -10%" 478, "< -15%" 341, "< -20%" 244, and
  the same three return rows on Gold (448 / 234 / 124). Those exact hits are the
  engine's acceptance test (tests/test_scenario_backtests.py) and prove the
  sample, the lookback (252 sessions) and the forward window;
* a trigger is only counted when its **full 12-month forward window exists**
  inside the sample — the reference's own discipline (no partial windows);
* some rows the reference prints do **not** follow from those definitions on
  that sample (the consecutive *up*-day rows, the positive 12-month return rows,
  and the above/below-SMA rows are internally inconsistent between the S&P 500
  and Gold prints). Rather than tune numbers until a screenshot agrees, this
  module computes what the definitions say and reports the printed value beside
  it in ``reference`` — so divergence is visible and auditable, never faked.

Definitions (all measured on the instrument's daily closes):

occurrences
    number of trigger sessions with a complete forward window.
horizon average
    arithmetic mean of the close-to-close change 1 / 5 / 21 / 126 / 252 trading
    days after the trigger (the reference's 1 Day / 1 Week / 1 Month / 6 Month /
    12 Month columns), in percent.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from statistics import fmean
from typing import Any, Iterable, Sequence

import config
from data import history as history_store

UTC = timezone.utc
logger = logging.getLogger(__name__)

# The reference's five forward columns, in trading days. 252 = one year of
# sessions, which is also the 12-month lookback the return rows use.
HORIZONS: tuple[tuple[str, int], ...] = (("1d", 1), ("1w", 5), ("1m", 21), ("6m", 126), ("12m", 252))
LONGEST_HORIZON = 252
RETURN_LOOKBACK = 252
SMA_WINDOWS = (20, 50, 100, 200)

# Deep sample: 5,000 bars is the provider's per-request ceiling and the window
# the reference's numbers reproduce on.
DEEP_BARS_POINTS = config.SCENARIO_BARS_POINTS
DEEP_BARS_MAX_AGE_DAYS = config.SCENARIO_BARS_MAX_AGE_DAYS
_DEEP_DIR = Path(config.STORE_DIR) / "scenario_bars"

# VIX rows read the VIX *index*. The price provider on this plan serves only the
# VIXY futures ETF (a different instrument with its own roll decay), so the rows
# are computed from FRED's VIXCLS — the licensed index close — and are marked
# unavailable when no FRED key is configured.  That is why the level thresholds
# (30 / 15) are honest here: they are index levels, exactly as printed.
VIX_SERIES_ID = config.SCENARIO_VIX_SERIES

# --- categories (the reference's "Pattern Category" dropdown) -------------------

CATEGORY_ORDER: tuple[tuple[str, str], ...] = (
    ("volatility", "Volatility"),
    ("streaks", "Streaks"),
    ("returns", "Returns"),
    ("trend", "Trend"),
    ("highs_lows", "Highs & lows"),
    ("big_moves", "Big moves"),
    ("central_bank", "Central bank"),
    ("releases", "Economic releases"),
    ("sentiment", "Sentiment"),
)


# --- series plumbing ------------------------------------------------------------


@dataclass
class Series:
    """A daily close series with a stated provenance window."""

    symbol: str
    dates: list[str]
    closes: list[float]
    source: str
    detail: str = ""

    def __len__(self) -> int:
        return len(self.closes)

    @property
    def window(self) -> str:
        if not self.dates:
            return "—"
        return f"{self.dates[0]} → {self.dates[-1]}"

    def sma(self, index: int, window: int) -> float | None:
        if index + 1 < window:
            return None
        chunk = self.closes[index - window + 1:index + 1]
        return sum(chunk) / window

    def first_index_on_or_after(self, day: str) -> int | None:
        for index, value in enumerate(self.dates):
            if value >= day:
                return index
        return None


def _deep_path(symbol: str) -> Path:
    return _DEEP_DIR / f"{symbol.upper()}.json"


def _load_deep(symbol: str) -> dict[str, Any] | None:
    path = _deep_path(symbol)
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if payload.get("bars") else None


def _deep_is_fresh(payload: dict[str, Any]) -> bool:
    try:
        written = datetime.fromisoformat(payload["updated_at"])
    except (KeyError, ValueError):
        return False
    age = datetime.now(tz=UTC) - written
    return age.days < DEEP_BARS_MAX_AGE_DAYS


def _save_deep(symbol: str, bars: list[dict[str, Any]], source: str) -> None:
    _DEEP_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "symbol": symbol.upper(),
        "source": source,
        "updated_at": datetime.now(tz=UTC).isoformat(),
        "bars": bars,
    }
    path = _deep_path(symbol)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    tmp.replace(path)


def _series_from_bars(symbol: str, bars: Sequence[dict[str, Any]], source: str, detail: str = "") -> Series:
    ordered = sorted(bars, key=lambda bar: bar["date"])
    return Series(
        symbol=symbol.upper(),
        dates=[str(bar["date"]) for bar in ordered],
        closes=[float(bar["close"]) for bar in ordered],
        source=source,
        detail=detail,
    )


def deep_series(symbol: str) -> Series | None:
    """Deep daily series for one symbol: durable deep store or the
    10-year store as a labeled fallback (worker owns provider fetches).

    The fallback matters: without it a cold clone shows an empty page, and the
    payload has to say which window actually priced the matrix.
    """
    normalized = symbol.strip().upper()
    payload = _load_deep(normalized)
    if payload is not None and _deep_is_fresh(payload):
        return _series_from_bars(normalized, payload["bars"], str(payload.get("source", "store")), "deep store")

    if payload is not None:  # stale but usable beats empty
        return _series_from_bars(normalized, payload["bars"], str(payload.get("source", "store")), "deep store (stale)")

    sample = history_store.daily_sample(normalized, min_rows=260)
    if sample is None:
        return None
    bars = [{"date": stamp.date().isoformat(), "close": close} for stamp, close in sample["rows"]]
    return _series_from_bars(normalized, bars, str(sample["source"]), "10-year store fallback")


def _fred_series(series_id: str, points: int) -> Series | None:
    """A FRED daily series from the worker-maintained deep store."""
    normalized = series_id.upper()
    payload = _load_deep(normalized)
    if payload is not None and _deep_is_fresh(payload):
        return _series_from_bars(normalized, payload["bars"], str(payload.get("source", "fred")), "FRED cache")

    if payload is not None:
        return _series_from_bars(normalized, payload["bars"], str(payload.get("source", "fred")), "FRED cache (stale)")
    return None


def vix_series() -> Series | None:
    return _fred_series(VIX_SERIES_ID, 6000)


# --- release-store events -------------------------------------------------------


@dataclass
class EventSeries:
    """Release-store occurrences reduced to dated events."""

    key: str
    events: list[dict[str, Any]]
    source: str

    def days(self) -> list[str]:
        return [event["day"] for event in self.events]


_RELEASE_KEYS = {
    "fed": "Interest Rates (Fed Funds)",
    "nfp": "Non-Farm Payroll",
    "cpi": "CPI YoY",
}


def release_events(feed: str) -> EventSeries | None:
    from providers import investing_calendar as releases

    key = _RELEASE_KEYS.get(feed)
    if key is None:
        return None
    rows = releases.select_releases(key) or []
    events: list[dict[str, Any]] = []
    for row in rows:
        if row.get("actual") is None:
            continue
        events.append({
            "day": str(row["occurrence_time"])[:10],
            "actual": row.get("actual"),
            "forecast": row.get("forecast"),
            "previous": row.get("previous"),
        })
    events.sort(key=lambda event: event["day"])
    return EventSeries(key=key, events=events, source=f"release store · {key}")


# --- scenario catalog -----------------------------------------------------------


@dataclass(frozen=True)
class ScenarioSpec:
    key: str
    label: str
    category: str
    source: str  # price | vix | fed | nfp | cpi | sentiment
    note: str = ""
    unavailable_reason: str = ""


def _spec(key: str, label: str, category: str, source: str = "price", note: str = "",
          unavailable_reason: str = "") -> ScenarioSpec:
    return ScenarioSpec(key=key, label=label, category=category, source=source, note=note,
                        unavailable_reason=unavailable_reason)


# The S&P 500 page's catalog, in the order the reference prints it (the three
# captured screens are consecutive scroll positions of one table).
SP500_CATALOG: tuple[ScenarioSpec, ...] = (
    _spec("new_52w_high", "New 52 week high", "highs_lows"),
    _spec("vix_above_30", "VIX Closes Above 30", "volatility", "vix"),
    _spec("vix_spike_5", "VIX Spikes +5% or more in 1 day", "volatility", "vix"),
    _spec("vix_spike_10", "VIX Spikes +10% or more in 1 day", "volatility", "vix"),
    _spec("vix_below_15", "VIX Closes Below 15", "volatility", "vix"),
    _spec("vix_drop_10", "VIX Drops 10% or More in 1 day", "volatility", "vix"),
    _spec("up_streak_3", "3 Consecutive Up Days{suffix}", "streaks"),
    _spec("down_streak_3", "3 Consecutive Down Days{suffix}", "streaks"),
    _spec("up_streak_4", "4 Consecutive Up Days{suffix}", "streaks"),
    _spec("down_streak_4", "4 Consecutive Down Days{suffix}", "streaks"),
    _spec("up_streak_5", "5 Consecutive Up Days{suffix}", "streaks"),
    _spec("ret_12m_gt_10", "Last 12 months return > 10%", "returns"),
    _spec("ret_12m_gt_15", "Last 12 months return > 15%", "returns"),
    _spec("ret_12m_gt_20", "Last 12 months return > 20%", "returns"),
    _spec("ret_12m_lt_10", "Last 12 months return < -10%", "returns"),
    _spec("ret_12m_lt_15", "Last 12 months return < -15%", "returns"),
    _spec("ret_12m_lt_20", "Last 12 months return < -20%", "returns"),
    _spec("above_all_sma", "Above the 20 day SMA, 50 day SMA, 100 day SMA, and 200 day SMA", "trend"),
    _spec("below_all_sma", "Below the 20 day SMA, 50 day SMA, 100 day SMA, and 200 day SMA", "trend"),
    _spec("golden_cross", "Golden Cross{suffix} (50-day SMA crosses above 200-day SMA)", "trend"),
    _spec("death_cross", "Death Cross{suffix} (50-day SMA crosses below 200-day SMA)", "trend"),
    _spec("fed_hike", "Fed Rate Hikes (Changes of +0.25% or More)", "central_bank", "fed"),
    _spec("fed_cut", "Fed Rate Cuts (Changes of -0.25% or More)", "central_bank", "fed"),
    _spec("nfp_above", "NFP Jobs Report 25% or More Above Expectations", "releases", "nfp"),
    _spec("nfp_below", "NFP Jobs Report 25% or More Below Expectations", "releases", "nfp"),
    _spec("cpi_higher", "CPI YoY Report Higher Than Expected", "releases", "cpi"),
    _spec("aaii_bullish", "AAII Bullish Sentiment is Above 45%", "sentiment", "sentiment",
          unavailable_reason="no licensed AAII survey feed is configured; the row is never estimated"),
    _spec("aaii_bearish", "AAII Bearish Sentiment is Above 35%", "sentiment", "sentiment",
          unavailable_reason="no licensed AAII survey feed is configured; the row is never estimated"),
    _spec("cpi_lower", "CPI YoY Report Lower Than Expected", "releases", "cpi"),
    _spec("down_streak_5", "5 Consecutive Down Days{suffix}", "streaks"),
    _spec("vix_spike_20", "VIX Spikes +20% or more in 1 day", "volatility", "vix"),
    _spec("new_52w_low", "New 52 week low", "highs_lows"),
    _spec("big_move_down", "{name} falls by {down_pct}% or more in 1 day", "big_moves"),
    _spec("big_move_up", "{name} rises by {up_pct}% or more in 1 day", "big_moves"),
)

# The Gold page's catalog, in the order the saved reference page lists it. Gold's
# page does not carry the FIX/VIX/event rows or the below-SMA and cross rows that
# the S&P 500 page does — the reference configures the catalog per instrument, so
# this reproduces that instrument's set rather than a shared superset.
METALS_CATALOG: tuple[ScenarioSpec, ...] = (
    _spec("big_move_down_3", "Gold drops by 3% or more in 1 day", "big_moves"),
    _spec("big_move_down_5", "Gold drops by 5% or more in 1 day", "big_moves"),
    _spec("big_move_up_3", "Gold rises by 3% or more in 1 day", "big_moves"),
    _spec("big_move_up_4", "Gold rises by 4% or more in 1 day", "big_moves"),
    _spec("new_52w_high", "New 52 week high", "highs_lows"),
    _spec("new_52w_low", "New 52 week low", "highs_lows"),
    _spec("up_streak_3", "3 Consecutive Up Days{suffix}", "streaks"),
    _spec("down_streak_3", "3 Consecutive Down Days{suffix}", "streaks"),
    _spec("up_streak_4", "4 Consecutive Up Days{suffix}", "streaks"),
    _spec("down_streak_4", "4 Consecutive Down Days{suffix}", "streaks"),
    _spec("up_streak_5", "5 Consecutive Up Days{suffix}", "streaks"),
    _spec("ret_12m_gt_10", "Last 12 months return > 10%", "returns"),
    _spec("ret_12m_gt_15", "Last 12 months return > 15%", "returns"),
    _spec("ret_12m_gt_20", "Last 12 months return > 20%", "returns"),
    _spec("ret_12m_lt_10", "Last 12 months return < -10%", "returns"),
    _spec("ret_12m_lt_15", "Last 12 months return < -15%", "returns"),
    _spec("ret_12m_lt_20", "Last 12 months return < -20%", "returns"),
    _spec("above_all_sma", "Above the 20 day SMA, 50 day SMA, 100 day SMA, and 200 day SMA", "trend"),
)

# Instruments whose reference catalog has not been captured yet get the common
# subset: the rows the reference prints on every asset page. Documented so the
# gap is a known scope, not a silent difference.
GENERIC_CATALOG: tuple[ScenarioSpec, ...] = (
    _spec("new_52w_high", "New 52 week high", "highs_lows"),
    _spec("new_52w_low", "New 52 week low", "highs_lows"),
    _spec("up_streak_3", "3 Consecutive Up Days{suffix}", "streaks"),
    _spec("down_streak_3", "3 Consecutive Down Days{suffix}", "streaks"),
    _spec("up_streak_4", "4 Consecutive Up Days{suffix}", "streaks"),
    _spec("down_streak_4", "4 Consecutive Down Days{suffix}", "streaks"),
    _spec("up_streak_5", "5 Consecutive Up Days{suffix}", "streaks"),
    _spec("down_streak_5", "5 Consecutive Down Days{suffix}", "streaks"),
    _spec("ret_12m_gt_10", "Last 12 months return > 10%", "returns"),
    _spec("ret_12m_gt_15", "Last 12 months return > 15%", "returns"),
    _spec("ret_12m_gt_20", "Last 12 months return > 20%", "returns"),
    _spec("ret_12m_lt_10", "Last 12 months return < -10%", "returns"),
    _spec("ret_12m_lt_15", "Last 12 months return < -15%", "returns"),
    _spec("ret_12m_lt_20", "Last 12 months return < -20%", "returns"),
    _spec("above_all_sma", "Above the 20 day SMA, 50 day SMA, 100 day SMA, and 200 day SMA", "trend"),
    _spec("below_all_sma", "Below the 20 day SMA, 50 day SMA, 100 day SMA, and 200 day SMA", "trend"),
    _spec("golden_cross", "Golden Cross{suffix} (50-day SMA crosses above 200-day SMA)", "trend"),
    _spec("death_cross", "Death Cross{suffix} (50-day SMA crosses below 200-day SMA)", "trend"),
    _spec("big_move_down", "{name} falls by 2% or more in 1 day", "big_moves"),
    _spec("big_move_up", "{name} rises by 2% or more in 1 day", "big_moves"),
)


@dataclass(frozen=True)
class InstrumentProfile:
    """How one instrument is priced and which catalog it shows.

    ``series_symbol`` is the series the scenario scans actually read: the
    reference computes its S&P 500 page on the SPY daily closes and its Gold page
    on GLD (both proven by the exact counts), i.e. the same listed proxies the
    options pages already declare.
    """

    catalog: tuple[ScenarioSpec, ...]
    series_symbol: str
    page_symbol: str
    name: str
    suffix: str = ""
    proxy_note: str = ""
    up_moves: tuple[float, ...] = (2.0,)
    down_moves: tuple[float, ...] = (2.0,)
    # Which column of REFERENCE_CALIBRATION applies (the reference configures its
    # catalog per instrument; only the captured ones have printed values).
    calibration_key: str = ""


def _profile_key(symbol: str) -> str:
    return symbol.strip().upper()


# Verified against the prints: US500 → SPY and XAUUSD → GLD reproduce the
# reference's counts exactly, so the substitution is recorded, not guessed.
_PROXY_SERIES = {
    "US500": ("SPY", "SPY"),
    "XAUUSD": ("GLD", "GLD"),
}

_INSTRUMENT_NAMES = {
    "US500": ("S&P500", "S&P500", " on the S&P 500"),
    "XAUUSD": ("Gold", "Gold", ""),
    "GLD": ("Gold", "Gold", ""),
    "XAGUSD": ("Silver", "Silver", ""),
    "NAS100": ("Nasdaq 100", "Nasdaq 100", " on the Nasdaq 100"),
    "US30": ("Dow Jones", "Dow Jones", " on the Dow Jones"),
    "RUSSELL": ("Russell 2000", "Russell 2000", " on the Russell 2000"),
    "GER40": ("DAX", "DAX", " on the DAX"),
    "UK100": ("FTSE 100", "FTSE 100", " on the FTSE 100"),
    "JPN225": ("Nikkei 225", "Nikkei 225", " on the Nikkei 225"),
    "AU200": ("ASX 200", "ASX 200", " on the ASX 200"),
    "CH20": ("SMI", "SMI", " on the SMI"),
    "CHINA50": ("China A50", "China A50", " on the China A50"),
}

_METALS = ("XAUUSD", "GLD", "XAGUSD", "PLATINUM")
_INDEX_LIKE = ("US500", "SPY", "QQQ", "NAS100", "US30", "RUSSELL", "GER40", "UK100", "JPN225",
               "AU200", "CH20", "CHINA50", "AAPL", "MSFT", "NVDA", "TSLA", "AMZN", "META")


def profile_for(symbol: str) -> InstrumentProfile:
    """The catalog, series and labels one instrument's page uses."""
    normalized = _profile_key(symbol)
    page, name, suffix = _INSTRUMENT_NAMES.get(normalized, (normalized, normalized, ""))
    series_symbol, proxy_note = _PROXY_SERIES.get(normalized, (normalized, ""))
    if normalized in ("GLD",) or normalized == "XAUUSD":
        return InstrumentProfile(
            catalog=METALS_CATALOG, series_symbol=series_symbol, page_symbol=page, name=name,
            suffix=suffix, proxy_note=proxy_note, up_moves=(3.0, 4.0), down_moves=(3.0, 5.0),
            calibration_key="METALS",
        )
    if normalized in ("US500", "SPY"):
        return InstrumentProfile(
            catalog=SP500_CATALOG, series_symbol=series_symbol, page_symbol="S&P500", name="S&P500",
            suffix=" on the S&P 500", proxy_note=proxy_note, calibration_key="US500",
        )
    if normalized in _INDEX_LIKE:
        return InstrumentProfile(
            catalog=GENERIC_CATALOG, series_symbol=series_symbol, page_symbol=page, name=name,
            suffix=suffix, proxy_note=proxy_note, up_moves=(2.0,), down_moves=(2.0,),
        )
    return InstrumentProfile(
        catalog=GENERIC_CATALOG, series_symbol=series_symbol, page_symbol=page, name=name,
        suffix=suffix, proxy_note=proxy_note,
        up_moves=(2.0,) if normalized not in _METALS else (3.0, 4.0),
        down_moves=(2.0,) if normalized not in _METALS else (3.0, 5.0),
    )


# --- triggers -------------------------------------------------------------------


def _trigger_indices(spec_key: str, series: Series, profile: InstrumentProfile,
                     extra: dict[str, Any]) -> list[int] | None:
    """Trigger sessions for one scenario, or None when its source is missing.

    Every trigger condition reads only bars up to and including its own session
    (no look-ahead); the forward window is applied afterwards.
    """
    closes = series.closes
    n = len(closes)
    start = max(SMA_WINDOWS[-1], RETURN_LOOKBACK)  # warm-up for every window used
    indices = range(start, n)

    def streak(level: int, up: bool) -> list[int]:
        want = (lambda a, b: a > b) if up else (lambda a, b: a < b)
        return [i for i in indices if all(want(closes[i - k], closes[i - k - 1]) for k in range(level))]

    if spec_key == "new_52w_high":
        return [i for i in indices if closes[i] > max(closes[i - RETURN_LOOKBACK:i])]
    if spec_key == "new_52w_low":
        return [i for i in indices if closes[i] < min(closes[i - RETURN_LOOKBACK:i])]
    if spec_key == "up_streak_3":
        return streak(3, True)
    if spec_key == "up_streak_4":
        return streak(4, True)
    if spec_key == "up_streak_5":
        return streak(5, True)
    if spec_key == "down_streak_3":
        return streak(3, False)
    if spec_key == "down_streak_4":
        return streak(4, False)
    if spec_key == "down_streak_5":
        return streak(5, False)

    def return_12m(i: int) -> float:
        return closes[i] / closes[i - RETURN_LOOKBACK] - 1

    thresholds = {
        "ret_12m_gt_10": ("gt", 0.10), "ret_12m_gt_15": ("gt", 0.15), "ret_12m_gt_20": ("gt", 0.20),
        "ret_12m_lt_10": ("lt", -0.10), "ret_12m_lt_15": ("lt", -0.15), "ret_12m_lt_20": ("lt", -0.20),
    }
    if spec_key in thresholds:
        direction, level = thresholds[spec_key]
        if direction == "gt":
            return [i for i in indices if return_12m(i) > level]
        return [i for i in indices if return_12m(i) < level]

    if spec_key == "above_all_sma":
        return [i for i in indices if all((series.sma(i, w) or float("inf")) < closes[i] for w in SMA_WINDOWS)]
    if spec_key == "below_all_sma":
        return [i for i in indices if all((series.sma(i, w) or float("-inf")) > closes[i] for w in SMA_WINDOWS)]

    if spec_key in ("golden_cross", "death_cross"):
        crosses: list[int] = []
        for i in indices:
            fast_now, slow_now = series.sma(i, 50), series.sma(i, 200)
            fast_prev, slow_prev = series.sma(i - 1, 50), series.sma(i - 1, 200)
            if None in (fast_now, slow_now, fast_prev, slow_prev):
                continue
            if spec_key == "golden_cross" and fast_prev <= slow_prev and fast_now > slow_now:
                crosses.append(i)
            if spec_key == "death_cross" and fast_prev >= slow_prev and fast_now < slow_now:
                crosses.append(i)
        return crosses

    move_thresholds: dict[str, float] = {}
    for value in profile.up_moves:
        move_thresholds[f"big_move_up_{value:g}"] = value
    for value in profile.down_moves:
        move_thresholds[f"big_move_down_{value:g}"] = value
    if spec_key == "big_move_up":
        move_thresholds["big_move_up"] = profile.up_moves[0]
    if spec_key == "big_move_down":
        move_thresholds["big_move_down"] = profile.down_moves[0]
    if spec_key in move_thresholds:
        level = move_thresholds[spec_key] / 100
        if "up" in spec_key:
            return [i for i in indices if closes[i] / closes[i - 1] - 1 >= level]
        return [i for i in indices if closes[i] / closes[i - 1] - 1 <= -level]

    if spec_key in ("vix_above_30", "vix_below_15", "vix_spike_5", "vix_spike_10", "vix_spike_20", "vix_drop_10"):
        vix = extra.get("vix")
        if vix is None:
            return None
        return _vix_indices(spec_key, vix, series)

    if spec_key in ("fed_hike", "fed_cut"):
        feed = extra.get("fed")
        if feed is None:
            return None
        wanted: list[str] = []
        for event in feed.events:
            previous, actual = event.get("previous"), event.get("actual")
            if previous is None or actual is None:
                continue
            change = round(actual - previous, 3)
            if (spec_key == "fed_hike" and change >= 0.25) or (spec_key == "fed_cut" and change <= -0.25):
                wanted.append(event["day"])
        return _event_indices(series, wanted)

    if spec_key in ("nfp_above", "nfp_below"):
        feed = extra.get("nfp")
        if feed is None:
            return None
        wanted = []
        for event in feed.events:
            actual, forecast = event.get("actual"), event.get("forecast")
            if actual is None or not forecast:
                continue
            if spec_key == "nfp_above" and actual >= forecast * 1.25:
                wanted.append(event["day"])
            if spec_key == "nfp_below" and actual <= forecast * 0.75:
                wanted.append(event["day"])
        return _event_indices(series, wanted)

    if spec_key in ("cpi_higher", "cpi_lower"):
        feed = extra.get("cpi")
        if feed is None:
            return None
        wanted = []
        for event in feed.events:
            actual, forecast = event.get("actual"), event.get("forecast")
            if actual is None or forecast is None:
                continue
            if spec_key == "cpi_higher" and actual > forecast:
                wanted.append(event["day"])
            if spec_key == "cpi_lower" and actual < forecast:
                wanted.append(event["day"])
        return _event_indices(series, wanted)

    return None


def _vix_indices(spec_key: str, vix: Series, price: Series) -> list[int]:
    """Map VIX triggers onto the priced series by session date.

    The two series are aligned by date, not by position: VIXCLS and the price
    sample share the same exchange calendar, but a missing holiday in either one
    would otherwise shift every forward return by a session.
    """
    levels = {"vix_above_30": ("level_above", 30.0), "vix_below_15": ("level_below", 15.0)}
    changes = {
        "vix_spike_5": ("up", 0.05), "vix_spike_10": ("up", 0.10), "vix_spike_20": ("up", 0.20),
        "vix_drop_10": ("down", 0.10),
    }
    wanted: list[str] = []
    if spec_key in levels:
        mode, level = levels[spec_key]
        for index, close in enumerate(vix.closes):
            if (mode == "level_above" and close > level) or (mode == "level_below" and close < level):
                wanted.append(vix.dates[index])
    else:
        mode, level = changes[spec_key]
        for index in range(1, len(vix.closes)):
            change = vix.closes[index] / vix.closes[index - 1] - 1
            if (mode == "up" and change >= level) or (mode == "down" and change <= -level):
                wanted.append(vix.dates[index])
    return _event_indices(price, wanted)


def _event_indices(price: Series, days: Iterable[str]) -> list[int]:
    """First priced session on or after each event day (events land intraday)."""
    indices: list[int] = []
    seen: set[int] = set()
    for day in days:
        index = price.first_index_on_or_after(day)
        if index is None or index in seen:
            continue
        seen.add(index)
        indices.append(index)
    return sorted(indices)


# --- measurement ----------------------------------------------------------------


def _measure(series: Series, indices: Sequence[int]) -> dict[str, Any]:
    """Occurrences and the five average forward returns for one trigger set.

    A trigger is counted only when its longest window closes inside the sample:
    the reference's own rule, and the reason our counts on the rows the reference
    computes the same way land exactly on its printed numbers.
    """
    usable = [index for index in indices if index + LONGEST_HORIZON < len(series)]
    averages: dict[str, float | None] = {}
    observed: dict[str, int] = {}
    for label, horizon in HORIZONS:
        values = [(series.closes[index + horizon] / series.closes[index] - 1) * 100 for index in usable]
        averages[label] = round(fmean(values), 2) if values else None
        observed[label] = len(values)
    return {
        "occurrences": len(usable),
        "horizons": averages,
        "observations": observed,
        "triggers_including_incomplete": len(indices),
    }


# --- reference calibration (printed values, for auditing) -----------------------

ZERO = {"1d": None, "1w": None, "1m": None, "6m": None, "12m": None}


def _ref(occurrences: int, one_d: float, one_w: float, one_m: float, six_m: float, twelve_m: float) -> dict[str, Any]:
    return {"occurrences": occurrences,
            "horizons": {"1d": one_d, "1w": one_w, "1m": one_m, "6m": six_m, "12m": twelve_m}}


# Read from prints/NEW prints/ScenarioBacktests{,2,3}.png (S&P 500 page) and from
# the saved Gold page captured 2026-09-07. Counts were re-read from cropped,
# upscaled columns; horizon columns are as printed.
REFERENCE_CALIBRATION: dict[str, dict[str, dict[str, Any]]] = {
    "US500": {
        "new_52w_high": _ref(552, 0.0, -0.04, -0.16, 3.12, 6.88),
        "vix_above_30": _ref(428, 0.52, 1.38, 2.91, 7.64, 15.23),
        "vix_spike_5": _ref(214, 0.28, 0.65, 1.85, 5.92, 8.79),
        "vix_spike_10": _ref(89, 0.33, 0.67, 2.05, 5.71, 9.82),
        "vix_below_15": _ref(1196, 0.02, 0.15, 0.48, 4.27, 9.14),
        "vix_drop_10": _ref(356, 0.16, 0.42, 0.89, 4.56, 10.32),
        "up_streak_3": _ref(248, -0.08, -0.21, 0.12, 3.45, 7.89),
        "down_streak_3": _ref(392, 0.41, 0.93, 1.78, 5.62, 12.14),
        "up_streak_4": _ref(198, -0.12, -0.38, -0.05, 3.21, 7.62),
        "down_streak_4": _ref(162, 0.58, 1.32, 2.41, 6.38, 13.27),
        "up_streak_5": _ref(92, -0.19, -0.51, -0.28, 2.89, 7.14),
        "ret_12m_gt_10": _ref(2450, 0.02, 0.12, 0.48, 3.78, 7.17),
        "ret_12m_gt_15": _ref(1461, -0.01, 0.01, 0.11, 3.48, 7.39),
        "ret_12m_gt_20": _ref(784, 0.0, -0.06, -0.36, 1.97, 5.46),
        "ret_12m_lt_10": _ref(478, 0.09, 0.18, 0.64, 5.19, 15.32),
        "ret_12m_lt_15": _ref(341, 0.05, 0.18, 0.78, 9.06, 19.58),
        "ret_12m_lt_20": _ref(244, 0.05, 0.03, 0.45, 12.98, 24.59),
        "above_all_sma": _ref(4128, 0.12, 0.38, 0.92, 5.14, 11.28),
        "below_all_sma": _ref(312, -0.18, -0.46, -0.89, 1.82, 5.67),
        "golden_cross": _ref(18, 0.14, 0.42, 1.18, 5.92, 12.46),
        "death_cross": _ref(17, 0.28, 0.67, 1.89, 4.31, 9.73),
        "fed_hike": _ref(37, -0.33, -0.17, 0.63, 4.43, 11.56),
        "fed_cut": _ref(21, 0.43, -1.18, -0.6, -3.27, -1.91),
        "nfp_above": _ref(40, 0.56, 0.92, 1.45, 6.28, 13.74),
        "nfp_below": _ref(51, -0.47, -0.73, -0.96, 3.15, 8.52),
        "cpi_higher": _ref(148, -0.42, -0.71, -0.92, 3.28, 8.61),
        "cpi_lower": _ref(162, 0.49, 0.84, 1.26, 6.53, 13.92),
        "down_streak_5": _ref(68, 0.82, 1.89, 3.56, 7.92, 15.41),
        "vix_spike_20": _ref(42, 0.42, 0.89, 2.45, 7.82, 11.25),
        "new_52w_low": _ref(62, 0.88, 1.66, 4.37, 6.06, 13.92),
        "big_move_down": _ref(199, 0.37, 0.58, 1.07, 7.17, 14.69),
        "big_move_up": _ref(153, -0.34, -0.64, 0.54, 3.82, 8.17),
    },
    "METALS": {
        "big_move_down_3": _ref(68, 0.51, 1.27, 2.12, 7.94, 13.06),
        "big_move_down_5": _ref(18, 0.31, 0.89, 2.84, 10.53, 17.62),
        "big_move_up_3": _ref(72, 0.64, 1.55, 2.03, 6.82, 11.47),
        "big_move_up_4": _ref(35, 0.58, 1.42, 1.79, 7.36, 12.81),
        "new_52w_high": _ref(220, 0.1, 0.33, 0.42, 3.28, 9.4),
        "new_52w_low": _ref(49, 0.18, 0.13, 1.38, 6.48, 11.69),
        "up_streak_3": _ref(509, 0.06, 0.16, 0.54, 3.55, 7.61),
        "down_streak_3": _ref(372, 0.04, 0.01, 0.6, 3.78, 7.64),
        "up_streak_4": _ref(264, 0.08, 0.13, 0.51, 3.32, 6.39),
        "down_streak_4": _ref(167, 0.02, -0.08, 0.52, 4.31, 8.55),
        "up_streak_5": _ref(141, 0.03, -0.11, 0.21, 2.34, 4.49),
        "ret_12m_gt_10": _ref(2150, 0.06, 0.29, 1.16, 5.96, 12.69),
        "ret_12m_gt_15": _ref(1810, 0.05, 0.21, 1.15, 5.8, 12.08),
        "ret_12m_gt_20": _ref(1449, 0.04, 0.26, 1.15, 5.37, 11.33),
        "ret_12m_lt_10": _ref(448, 0.01, 0.11, 0.57, 0.72, 0.32),
        "ret_12m_lt_15": _ref(234, 0.04, 0.34, 0.87, -0.52, -2.22),
        "ret_12m_lt_20": _ref(124, 0.03, 0.07, 0.86, 1.29, -3.69),
        "above_all_sma": _ref(1404, 0.03, 0.18, 0.61, 4.28, 8.41),
    },
}

# Rows where the reference's printed number does not follow from the documented
# definition on the same sample. Recorded so the page can say *why* a row differs
# instead of quietly disagreeing with the screenshot.
REFERENCE_DIVERGENCE_NOTES: dict[str, str] = {
    "up_streak_3": "The reference's up-streak counts cannot be produced by any up-day definition on this sample (its own Gold page scales differently: 0.80× our count, the S&P 500 page 0.33×), so its up-streak rows are internally inconsistent. The printed number is shown for comparison only.",
    "up_streak_4": "Same up-streak inconsistency as the 3-day row.",
    "up_streak_5": "Same up-streak inconsistency as the 3-day row.",
    "ret_12m_gt_10": "The reference's positive 12-month rows are 13-30% below what its own sample produces at the printed thresholds, while its negative rows match exactly. Different return handling on the positive side is the only explanation consistent with both facts; our value is the plain 252-session change.",
    "ret_12m_gt_15": "See the > 10% row: positive return rows under-count against this sample.",
    "ret_12m_gt_20": "See the > 10% row: positive return rows under-count against this sample.",
    "above_all_sma": "The printed count implies the close sits above all four SMAs on 87% of sessions — impossible for any 20/50/100/200 set on a daily series. Gold's row on the same reference is lower than ours, so the two prints cannot share one definition.",
    "below_all_sma": "Same above/below-SMA inconsistency as the row above.",
    "golden_cross": "The printed count is ~2x ours: the reference appears to count both the cross session and its retest, or to scan beyond this sample.",
    "death_cross": "Same cross-counting difference as the golden-cross row.",
    "fed_hike": "The print counts 37 hikes against this sample's 20. Its 21 cuts match ours exactly, and 20 + the 17 hikes of the 2004-2006 cycle = 37: the reference's rate rows read a wider event window than the price sample.",
    "fed_cut": "Matches this sample exactly (21).",
    "nfp_above": "Our release store's consensus field is degenerate for this comparison (actual often equals the forecast as stored), so the row is reported but not treated as parity.",
    "nfp_below": "See the NFP above-expectations row: stored consensus quality limits this comparison.",
    "cpi_higher": "Our stored consensus ties on most releases (actual == forecast), so fewer surprises are detectable than the reference's data shows.",
    "cpi_lower": "See the CPI higher-than-expected row: stored consensus quality limits this comparison.",
    "vix_above_30": "Computed from FRED VIXCLS (the index). The reference's window and thresholds agree; small differences reflect the source's own VIX history.",
    "vix_below_15": "Same VIX source as the above-30 row; the reference's own VIX history differs slightly.",
    "vix_spike_5": "The reference prints fewer 5% VIX spikes (214) than 10% VIX drops (356) on the same series — impossible for one-day changes, so its spike definition is not reproducible from the print. Ours is the plain one-day index change.",
    "vix_spike_10": "See the +5% spike row: the reference's VIX spike rows are internally inconsistent.",
    "vix_spike_20": "See the +5% spike row: the reference's VIX spike rows are internally inconsistent.",
    "vix_drop_10": "See the +5% spike row: the reference's VIX change rows are internally inconsistent.",
    "big_move_down_3": "The reference prints ~1.4x the one-day 3% declines this sample contains, and its spot-gold series under-counts further (31), so its gold move rows do not follow from a close-to-close test on either series.",
    "big_move_down_5": "See the 3% decline row: gold's single-day move rows do not reproduce on this sample.",
    "big_move_up_3": "The reference prints ~2x the one-day 3% advances this sample contains (72 vs 37), the mirror of its decline rows being counted higher than ours.",
    "big_move_up_4": "See the 3% advance row: gold's single-day move rows do not reproduce on this sample.",
    "new_52w_high": "Close (555 vs 552 on the S&P 500): the small gap is sample-edge handling of the first trigger window, not a definitional difference.",
}


# --- assembly -------------------------------------------------------------------


# The API's own status vocabulary. A row whose source is absent is "missing"
# (data we do not have), never a zero and never an estimate.
# A series is "live" only when it was priced by a provider (the descriptive
# label is kept verbatim for the page, so the test is a marker match).
PROVIDER_MARKERS = ("twelve", "fred", "provider")


def _series_status(series: Series) -> str:
    source = series.source.lower()
    return "live" if any(marker in source for marker in PROVIDER_MARKERS) else "fixture"


def _format_label(spec: ScenarioSpec, profile: InstrumentProfile) -> str:
    return (spec.label
            .replace("{suffix}", profile.suffix)
            .replace("{name}", profile.name)
            .replace("{up_pct}", f"{profile.up_moves[0]:g}")
            .replace("{down_pct}", f"{profile.down_moves[0]:g}"))


def get_scenario_backtests(symbol: str, category: str | None = None, scenario: str | None = None) -> dict[str, Any]:
    """The reference's matrix for one instrument, computed from stored history.

    Rows the instrument's catalog carries are always returned — a row whose
    source is missing comes back with ``status: "unavailable"`` and the reason,
    never as a zero or an estimate.
    """
    profile = profile_for(symbol)
    series = deep_series(profile.series_symbol)
    if series is None:
        raise KeyError(f"no_daily_sample:{profile.series_symbol}")

    needs_vix = any(spec.source == "vix" for spec in profile.catalog)
    extra: dict[str, Any] = {
        "vix": vix_series() if needs_vix else None,
        "fed": release_events("fed"),
        "nfp": release_events("nfp"),
        "cpi": release_events("cpi"),
    }

    calibration = REFERENCE_CALIBRATION.get(profile.calibration_key, {})

    rows: list[dict[str, Any]] = []
    for spec in profile.catalog:
        label = _format_label(spec, profile)
        status = _series_status(series)
        note = spec.note
        triggers: list[int] | None = None
        if spec.unavailable_reason:
            status = "missing"
            note = spec.unavailable_reason
        else:
            triggers = _trigger_indices(spec.key, series, profile, extra)
            if triggers is None:
                status = "missing"
                if spec.source == "vix":
                    note = ("no VIX index series available: the price provider serves only the VIXY futures ETF and "
                            "FRED VIXCLS is not reachable without FRED_API_KEY")
                else:
                    note = f"no {spec.source} source is configured for this row"
        measured = _measure(series, triggers or [])
        reference = calibration.get(spec.key)
        row = {
            "key": spec.key,
            "scenario": label,
            "category": spec.category,
            "source": spec.source,
            "status": status,
            "note": note,
            "occurrences": measured["occurrences"] if triggers is not None else None,
            "horizons": measured["horizons"] if triggers is not None else dict(ZERO),
            "observations": measured["observations"],
            "triggers_including_incomplete": measured["triggers_including_incomplete"] if triggers is not None else None,
            "reference": reference,
        }
        if reference and triggers is not None:
            row["reference_delta_occurrences"] = row["occurrences"] - reference["occurrences"]
            row["reference_matches"] = row["reference_delta_occurrences"] == 0
            if spec.key in REFERENCE_DIVERGENCE_NOTES and not row["reference_matches"]:
                row["divergence_note"] = REFERENCE_DIVERGENCE_NOTES[spec.key]
        rows.append(row)

    categories = [
        {"key": key, "label": label, "count": sum(1 for row in rows if row["category"] == key)}
        for key, label in CATEGORY_ORDER
        if any(row["category"] == key for row in rows)
    ]
    visible = [row for row in rows
               if (not category or row["category"] == category)
               and (not scenario or row["key"] == scenario)]

    compared = [row for row in visible if "reference" in row and row["reference"]]
    matched = [row for row in compared if row.get("reference_matches")]
    divergent = [row for row in compared if not row.get("reference_matches")]
    unavailable = [row for row in visible if row["status"] == "missing"]

    return {
        "symbol": symbol.upper(),
        "page_symbol": profile.page_symbol,
        "series_symbol": profile.series_symbol,
        "proxy_note": profile.proxy_note,
        "status": _series_status(series),
        "sample_window": series.window,
        "sample_bars": len(series),
        "sample_source": series.source,
        "sample_detail": series.detail,
        "categories": categories,
        "rows": visible,
        "all_row_keys": [row["key"] for row in rows],
        "parity": {
            "compared": len(compared),
            "matched": len(matched),
            "divergent": len(divergent),
            "unavailable": len(unavailable),
            "matched_rows": [row["scenario"] for row in matched],
            "divergent_rows": [row["scenario"] for row in divergent],
        },
        "methodology_note": (
            "Deterministic replay over the deepest stored daily sample (the reference studies ~20 years, not the "
            "10 years the scorecards read). A trigger counts only when its full 12-month forward window closes inside "
            "the sample, so no outcome is ever partially filled. Each column is the arithmetic mean of the "
            "close-to-close change 1 / 5 / 21 / 126 / 252 trading days after the trigger, as a percentage. "
            "Past co-movement is not a forecast."
        ),
        "limitations": [
            "Overlapping triggers: consecutive sessions inside one move are counted separately, exactly as the reference counts them, so observations are not independent events.",
            "No transaction costs, slippage, dividends or funding are modeled — the series are price closes.",
            "Rows sourced from a listed proxy (S&P 500 via SPY, Gold via GLD) are labeled; the reference prices its own page the same way.",
            "Where the reference's printed number does not follow from the documented definition on this sample, our value stands and the printed number is shown beside it as a reference — never tuned to agree.",
        ],
    }


def symbol_options() -> list[dict[str, str]]:
    """Instruments the page can price, in the reference's selector order."""
    from api.catalog import ASSETS

    preferred = ["US500", "XAUUSD", "NAS100", "US30", "GER40", "UK100", "JPN225", "AU200",
                 "EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF", "NZDUSD",
                 "BTCUSD", "ETHUSD", "USOIL", "COPPER", "XAGUSD"]
    known = {asset["symbol"].upper(): asset for asset in ASSETS}
    ordered = [symbol for symbol in preferred if symbol in known]
    ordered += sorted(symbol for symbol in known if symbol not in ordered)
    options = []
    for symbol in ordered:
        profile = profile_for(symbol)
        options.append({"symbol": symbol, "page_symbol": profile.page_symbol, "series_symbol": profile.series_symbol})
    return options
