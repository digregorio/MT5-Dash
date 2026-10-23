"""The five pages under ``pages/others``, rebuilt from their captures.

The family is the export's "Others" bucket, and the five pages publish their
content in three different ways:

* **Market Heatmap** — 54 asset cards (market price, absolute change, daily
  change %) sorted by the daily move, each with the viewer's conditional fill.
  The fill is **not** a monotone function of the printed percentage (DAX +1.35 %
  is ``#4682b4`` while USOIL +1.26 % is ``#3f48cc``), so every card keeps its
  captured colour and the live overlay uses a declared ramp of its own.
* **Economic Calendar** — 38 weekday day-cards from 10/18 to 11/30, 44 events
  with time, currency, indicator and actual/expected/previous; the actual carries
  the export's green/red tone and the current day a yellow border.
* **Data Updates Log** — 18 metric rows (last update, frequency, time since,
  time until) and the 12 visible price quotes out of 54.
* **Geopolitical Risk Tracker** — a line chart whose values are *not* in its
  accessibility table (that table only lists the 70/30 thresholds).  The 28
  points are decoded from the plotted circles against the 0–100 axis.
* **AI News Feed** — 24 asset headlines (of 54; the rest are virtualised away)
  with a "Test Score", plus six market items.

Every page keeps the printed values.  Beside them this module adds only what can
be measured:

* the daily change of the same instrument (or its declared proxy) from the daily
  store, compared with the printed move;
* for calendar events that map to a release-store series, the stored reading of
  the same (currency, indicator) at the capture date;
* for each updates-log metric, the newest observation of the live source the
  metric names — a *different* quantity from the page's ingestion timestamp, and
  labeled as such;
* for the two generative pages, an on-demand DeepSeek V4.1 run (``providers/
  ai_commentary.py``) labeled ``ai_generated`` and never merged into the capture.

``scripts/extract_others_reference.py`` freezes the five captures.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path
from statistics import median
from typing import Any

from data import history as history_store
from providers import ai_commentary, investing_calendar as releases
from providers.cot import published_date as cot_published_date

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures" / "others_reference"
STORE = ROOT / "data" / "store"
UTC = timezone.utc

MIN_ROWS = 30
MAX_MARKET_DELTA_PCT = 0.02  # printed two decimals; half a unit is a match
AI_MOVERS = 12

# Printed display name -> (stored series, is proxy).  The reference's GOLD card
# is the GLD ETF (378.95, not the 4,115 spot), SPX500 is the index but the daily
# store carries the SPY ETF, and DAX/NIKKEI/NASDAQ/DOW are the US-listed country
# ETFs; those are declared proxies, not hidden substitutions.
MARKET_SYMBOLS: dict[str, tuple[str | None, bool]] = {
    "ETHEREUM": ("ETHUSD", False),
    "DAX": ("GER40", True),
    "DOW": ("US30", True),
    "US10T": (None, False),  # 10-year yield: the store holds TLT, not the yield
    "GOLD": ("GLD", True),
    "NIKKEI": ("JPN225", True),
    "NASDAQ": ("NAS100", True),
    "SPX500": ("US500", True),
    "BITCOIN": ("BTCUSD", False),
    "SILVER": ("XAGUSD", False),
    "US-DOLLAR": ("DXY", False),
    "EURO": ("EURUSD", False),
    "JP-YEN": ("USDJPY", False),
    "GB-POUND": ("GBPUSD", False),
    "AU-DOLLAR": ("AUDUSD", False),
    "CA-DOLLAR": ("USDCAD", False),
    "NZ-DOLLAR": ("NZDUSD", False),
    "CH-FRANC": ("USDCHF", False),
}


def _load(slug: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"{slug}.json").read_text(encoding="utf-8"))


def _number(value: Any) -> float | None:
    if value in (None, "", "-"):
        return None
    cleaned = str(value).replace(",", "").replace("%", "").strip()
    try:
        return float(cleaned)
    except ValueError:
        return None


def _decimals(printed: Any) -> int:
    text = str(printed or "").replace("%", "").strip()
    return len(text.split(".", 1)[1]) if "." in text else 0


def _tolerance(printed: Any) -> float:
    return 0.5 * 10 ** -_decimals(printed) + 1e-9


def _stamp(value: str) -> datetime:
    """``'Oct 21, 2026, 10:55:44 PM'`` (the export's own format)."""
    return datetime.strptime(value, "%b %d, %Y, %I:%M:%S %p").replace(tzinfo=UTC)


def _iso_date(value: Any) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _sample(symbol: str | None, before: date | None = None) -> dict[str, Any] | None:
    if not symbol:
        return None
    return history_store.daily_sample(symbol, min_rows=MIN_ROWS, before=before)


# --- Market Heatmap ------------------------------------------------------------


def market_tint(change_pct: float | None) -> str | None:
    """The clone's live ramp (the capture's colours are kept per card instead).

    Thresholds are read off the palette the export actually uses: the flat grey
    around zero, three blues above and three reds below.  They are a presentation
    rule, not a measurement.
    """
    if change_pct is None:
        return None
    if change_pct >= 1.0:
        return "#3f48cc"
    if change_pct >= 0.25:
        return "#4682b4"
    if change_pct > 0:
        return "#AED6F1"
    if change_pct == 0:
        return "#797c80"
    if change_pct > -0.25:
        return "#F5B7B1"
    if change_pct > -1.5:
        return "#Ee6262"
    return "#e63607"


def _market_live(asset: str, before: date | None = None) -> dict[str, Any] | None:
    symbol, proxy = MARKET_SYMBOLS.get(asset, (asset, False))
    sample = _sample(symbol, before)
    if sample is None:
        return None
    dates = [row[0].date().isoformat() for row in sample["rows"]]
    closes = [float(row[1]) for row in sample["rows"]]
    if len(closes) < 2:
        return None
    change = closes[-1] - closes[-2]
    return {
        "symbol": symbol,
        "proxy": proxy,
        "sample_end": dates[-1],
        "price": round(closes[-1], 4),
        "change": round(change, 4),
        "change_pct": round(change / closes[-2] * 100, 2) if closes[-2] else None,
        "source": sample["source"],
    }


def _market_cards(before: date | None = None) -> list[dict[str, Any]]:
    cards = []
    for card in _load("market-heatmap")["cards"]:
        live = _market_live(card["asset"], before)
        delta = None
        if live is not None and live["change_pct"] is not None:
            delta = round(live["change_pct"] - card["change_pct_value"], 2)
        status = (
            "missing" if live is None or delta is None
            else "match" if abs(delta) <= MAX_MARKET_DELTA_PCT
            else "differs"
        )
        cards.append({
            **card,
            "live": live,
            "delta_pct": delta,
            "reference_status": status,
            "live_tint": market_tint(live["change_pct"] if live else None),
        })
    return cards


def market_heatmap() -> dict[str, Any]:
    capture = _load("market-heatmap")
    # The page is compared with the session it describes, not with whatever the
    # worker appended afterwards: ``before`` is the capture's own date.
    cards = _market_cards(_stamp_datetime(capture["captured_at"]).date())
    compared = [card for card in cards if card["reference_status"] != "missing"]
    deltas = [abs(card["delta_pct"]) for card in compared if card["delta_pct"] is not None]
    proxies = [card for card in compared if card["live"] and card["live"]["proxy"]]
    values = sorted(card["change_pct_value"] for card in cards)
    return {
        **{key: capture[key] for key in (
            "title", "header", "section", "source", "captured_at", "cards_total",
            "grids", "axis", "sort", "filters", "fills", "fill_note", "alias_pairs",
            "alias_note",
        )},
        "status": "fixture",
        "cards": cards,
        "parity": {
            "cards": len(cards),
            "compared": len(compared),
            "matched": sum(1 for card in compared if card["reference_status"] == "match"),
            "missing": len(cards) - len(compared),
            "proxy": len(proxies),
            "median_abs_delta_pct": round(median(deltas), 3) if deltas else None,
            "max_abs_delta_pct": round(max(deltas), 3) if deltas else None,
            "printed_max": values[-1],
            "printed_min": values[0],
            "printed_up": sum(1 for value in values if value > 0),
            "printed_down": sum(1 for value in values if value < 0),
            "printed_flat": sum(1 for value in values if value == 0),
        },
        "methodology_note": (
            "The 54 cards are the capture, including each card's own fill. The live "
            "column is the last two stored closes of the instrument (or its declared "
            "proxy), so it is a daily change of a different session and feed than the "
            "printed one; the median absolute difference is reported instead of an "
            "invented match. The live tint is the clone's own magnitude ramp."
        ),
        "limitations": [
            "The capture is stamped 21/10 22:55 and the store's last session is 2026-10-20 (GLD: 2026-10-19), so a same-day match is not expected.",
            "DAX/NIKKEI/NASDAQ/DOW/SPX500/GOLD are read through the US-listed ETF proxies the daily store carries; their moves are correlated, not identical.",
            "US10T is a yield: its printed card is the yield level, and the daily store holds TLT (an ETF), so the row stays live-missing.",
            "The export's fill is not a function of the printed change, so the printed colours are reproduced per card and only the live overlay uses a ramp.",
        ],
    }


# --- Economic Calendar ---------------------------------------------------------

REGION_BY_CURRENCY = {
    "USD": "", "EUR": "EU", "GBP": "UK", "JPY": "JP", "CAD": "CA",
    "AUD": "AU", "NZD": "NZ", "CHF": "CH", "CNY": "CN", "CHY": "CN",
}
CALENDAR_ALIASES = {
    "CPI y/y": "CPI YoY",
    "CPI q/q": "CPI QoQ",
    "CPI m/m": "CPI MoM",
    "Unemployment Rate": "Unemployment Rate %",
    "Employment Change q/q": "Employment Change QoQ",
    "Official Cash Rate": "Interest Rates (RBNZ)",
    "Cash Rate": "Interest Rates (RBA)",
    "Overnight Rate": "Interest Rates (BoC)",
    "Federal Funds Rate": "Interest Rates (Fed Funds)",
    "Official Bank Rate": "Interest Rates (BoE)",
    "Non-Farm Employment Change": "Non-Farm Payroll",
    "Retail Sales m/m": "Retail Sales MoM",
}
def _store_keys() -> set[str]:
    """Key names in the release store — via the store module, so the frozen
    snapshot (D-27) answers here too instead of the live directory."""
    return {path.stem for path in releases.RELEASES_DIR.glob("*.json")}


def calendar_key(currency: str | None, indicator: str) -> str | None:
    """Store key for a printed calendar event, or None when the basis differs."""
    alias = CALENDAR_ALIASES.get(indicator)
    if not alias:
        return None
    prefix = REGION_BY_CURRENCY.get(currency or "", None)
    if prefix is None:
        return None
    for candidate in (f"{prefix} {alias}".strip(), alias):
        if candidate in _store_keys():
            return candidate
    return None


def _release_on(key: str, event_date: date) -> dict[str, Any] | None:
    """The stored occurrence for the event's own date (never a nearby one).

    Release timestamps are UTC while the calendar prints the page's local clock,
    so a one-day window is allowed; a row from a different occurrence is never
    used to answer an event.
    """
    payload = releases.load_releases(key)
    if not payload:
        return None
    candidates = []
    for row in payload.get("releases", []):
        raw = row.get("occurrence_time") or row.get("date")
        day = _iso_date(raw)
        if day is None:
            continue
        distance = abs((day - event_date).days)
        if distance <= 1:
            candidates.append((distance, day, row))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1]))
    distance, day, row = candidates[0]
    return {
        "key": key,
        "observed_at": day.isoformat(),
        "date_distance_days": distance,
        "actual": row.get("actual"),
        "forecast": row.get("forecast"),
        "previous": row.get("previous"),
        "unit": row.get("unit"),
        "reference_period": row.get("reference_period"),
    }


def _same(printed: Any, live: Any) -> bool | None:
    left, right = _number(printed), _number(live)
    if left is None and right is None:
        return True if str(printed).strip() == "-" else None
    if left is None or right is None:
        return None
    return abs(right - left) <= _tolerance(printed)


def _calendar_event(event: dict[str, Any], event_date: date) -> dict[str, Any]:
    key = calendar_key(event["currency"], event["event"])
    stored = _release_on(key, event_date) if key else None
    if stored is None:
        status = "not-in-store"
        cells = {"actual": None, "forecast": None, "previous": None}
    else:
        cells = {
            "actual": _same(event["actual"], stored["actual"]),
            "forecast": _same(event["expected"], stored["forecast"]),
            "previous": _same(event["previous"], stored["previous"]),
        }
        measured = [value for value in cells.values() if value is not None]
        printed_actual = _number(event["actual"])
        if stored["actual"] is None and printed_actual is None:
            status = "scheduled"
        elif stored["actual"] is None:
            # The page prints an actual the store has not ingested yet (or the
            # store row is still a placeholder): never call that a match.
            status = "store-pending"
        elif measured and all(measured):
            status = "match"
        else:
            status = "differs"
    return {**event, "store_key": key, "store": stored, "cells": cells, "store_status": status}


def economic_calendar() -> dict[str, Any]:
    capture = _load("economic-calendar")
    captured = _stamp_datetime(capture["captured_at"])
    days = []
    for card in capture["days"]:
        # The cards print MM/DD only; the export's range is Oct–Nov 2026 and the
        # capture is 22/10/2026, so the year is the capture's.
        month, day = (int(part) for part in card["day"].split("/"))
        event_day = date(captured.year, month, day)
        days.append({**card, "date": event_day.isoformat(),
                     "events": [_calendar_event(event, event_day) for event in card["events"]]})

    events = [event for card in days for event in card["events"]]
    statuses = [event["store_status"] for event in events]
    return {
        **{key: capture[key] for key in (
            "title", "header", "section", "source", "captured_at", "weekday_headers",
            "date_range", "days_total", "events_total", "today", "day_note",
        )},
        "status": "fixture",
        "days": days,
        "parity": {
            "days": len(days),
            "events": len(events),
            "mapped": sum(1 for event in events if event["store_key"]),
            "match": statuses.count("match"),
            "differs": statuses.count("differs"),
            "scheduled": statuses.count("scheduled"),
            "store_pending": statuses.count("store-pending"),
            "not_in_store": statuses.count("not-in-store"),
            "tone_positive": sum(1 for event in events if event["actual_tone"] == "positive"),
            "tone_negative": sum(1 for event in events if event["actual_tone"] == "negative"),
        },
        "methodology_note": (
            "The 38 day cards and 44 events are the capture. An event is compared "
            "with the release store only when its currency and indicator have the "
            "same basis there (CPI y/y -> CPI YoY, the policy-rate keys); the other "
            "events, including every m/m print with no stored counterpart, are "
            "reported not-in-store rather than matched to a different series."
        ),
        "limitations": [
            "The export prints 44 events for 10/18–11/30 but only the first days carry values; later cards are empty and stay empty.",
            "The store key must have the same basis: CPI m/m, Core CPI and PMIs have no stored counterpart and are not compared.",
            "Most mapped events are in the future at the capture date; their store row has no actual yet and is labeled 'scheduled', not 'match'.",
            "The event times are the page's own (no timezone printed); they are kept verbatim and not converted.",
        ],
    }


def _stamp_datetime(value: str) -> datetime:
    """The extractor's ``2026-10-22T05:05:43`` capture stamp."""
    return datetime.fromisoformat(value).replace(tzinfo=UTC)


# --- Data Updates Log ----------------------------------------------------------

def _last_bar(symbol: str, folder: str = "daily_bars",
              before: date | None = None) -> datetime | None:
    """Newest stored session for a metric's own series.

    The canonical daily store is read through ``data.history`` — the same
    reader every asset page uses — so this log can never report a different
    last session than the page that shows the series.  ``scenario_bars`` is the
    archive of sessions the central store does not hold, so it keeps its own
    reader.
    """
    if folder == "daily_bars":
        bars = history_store.load_daily_bars(symbol)
    else:
        path = STORE / folder / f"{symbol}.json"
        if not path.exists():
            return None
        payload = json.loads(path.read_text(encoding="utf-8"))
        bars = payload.get("bars") or []
    if before is not None:
        cutoff = before.isoformat()
        bars = [bar for bar in bars if str(bar.get("date", ""))[:10] < cutoff]
    if not bars:
        return None
    return datetime.fromisoformat(f"{str(bars[-1]['date'])[:10]}T00:00:00+00:00")


def _last_release(key: str, before: datetime | None = None) -> datetime | None:
    payload = releases.load_releases(key)
    if not payload:
        return None
    published = []
    for row in payload.get("releases", []):
        if row.get("actual") is None:
            continue
        raw = row.get("occurrence_time") or row.get("date")
        if not raw:
            continue
        try:
            moment = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            continue
        published.append(moment if moment.tzinfo else moment.replace(tzinfo=UTC))
    if before is not None:
        published = [moment for moment in published if moment <= before]
    return max(published) if published else None


def _last_release_store(before: datetime | None = None) -> datetime | None:
    """Newest ``updated_at`` across the release store (the calendar's refresh)."""
    newest = None
    for path in releases.RELEASES_DIR.glob("*.json"):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            moment = datetime.fromisoformat(str(payload.get("updated_at")))
        except (OSError, ValueError, TypeError):
            continue
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        if before is not None and moment > before:
            continue
        if newest is None or moment > newest:
            newest = moment
    return newest


def _last_crowd(symbol: str = "EURUSD", before: date | None = None) -> datetime | None:
    path = STORE / "crowd_history" / f"{symbol}.json"
    if not path.exists():
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    points = payload.get("points") or []
    if before is not None:
        cutoff = before.isoformat()
        points = [point for point in points if str(point.get("date", ""))[:10] < cutoff]
    if not points:
        return None
    return datetime.fromisoformat(f"{points[-1]['date']}T00:00:00+00:00")


def _last_pcr(symbol: str = "GLD", before: date | None = None) -> datetime | None:
    # The PCR page and this log must not open the same file through two
    # readers: ``load_pcr_series`` owns the path (STORE_DIR-aware) and its cache.
    series = history_store.load_pcr_series(symbol)
    if not series:
        series = history_store.load_pcr_series("SPY")
    if before is not None:
        cutoff = before.isoformat()
        series = [row for row in series if str(row.get("date", ""))[:10] < cutoff]
    if not series:
        return None
    return datetime.fromisoformat(f"{series[-1]['date']}T00:00:00+00:00")


def _cot_published_on(report: dict[str, Any]) -> str:
    """The report's publication date (the CFTC Friday), or its own day."""
    raw = str(report.get("report_date") or report.get("date") or "")[:10]
    return cot_published_date(raw) or raw


def _last_cot(symbol: str = "XAUUSD", before: date | None = None) -> datetime | None:
    folder = STORE / "cot_history"
    path = folder / f"{symbol}.json"
    if not path.exists():
        path = folder / f"disaggregated_{symbol}.json"
    if not path.exists():
        candidates = sorted(folder.glob("*.json"))
        if not candidates:
            return None
        path = candidates[0]
    payload = json.loads(path.read_text(encoding="utf-8"))
    reports = payload.get("reports") or []
    if before is not None:
        # Availability is the publication, not the report date: CFTC positions
        # are as of Tuesday and the report lands the following Friday
        # (``providers.cot.published_date``). A report whose Friday postdates
        # the capture was not observable yet — the 20/10 report, published
        # 23/10, moved this metric between two runs until this cut. Publication
        # dates are facts of the CFTC cycle, so the answer stays put (D-38).
        cutoff = before.isoformat()
        reports = [report for report in reports
                   if _cot_published_on(report) <= cutoff]
    if not reports:
        return None
    # The newest report by its own date, not the last row: the legacy and
    # disaggregated files are stored newest-first while hp_ is oldest-first, so
    # reports[-1] answered "100 days" for a book published 9 days ago (D-38).
    newest = max(reports, key=lambda report: str(report.get("report_date") or report.get("date") or ""))
    raw = newest.get("report_date") or newest.get("date")
    return datetime.fromisoformat(f"{str(raw)[:10]}T00:00:00+00:00") if raw else None


def _last_ai(before: datetime | None = None) -> datetime | None:
    run = ai_commentary.read_run("market")
    if not run or not run.get("generated_at"):
        return None
    moment = datetime.fromisoformat(str(run["generated_at"]))
    if before is not None and moment > before:
        return None
    return moment


def _last_cache(name: str, before: datetime | None = None) -> datetime | None:
    path = ROOT / "data" / "cache" / "feeds" / name
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    raw = payload.get("stored_at")
    try:
        moment = datetime.fromisoformat(str(raw)) if raw else None
    except ValueError:
        return None
    if moment is not None and before is not None:
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        if moment > before:
            return None
    return moment


LIVE_SOURCES: dict[str, tuple[str, str | None]] = {
    "US GDP growth QoQ": ("release", "GDP Growth QoQ"),
    "Seasonality scanners": ("bar", "US500"),
    "Scenario Backtests": ("scenario", "AAPL"),
    "Retail sentiment": ("crowd", None),
    "Retail sales": ("release", "Retail Sales MoM"),
    "Put-call ratio": ("pcr", None),
    "Price quotes (all symbols)": ("bar", "USDJPY"),
    "PPI data": ("release", "PPI YoY"),
    "PCE data": ("release", "PCE YoY"),
    "GDP data": ("release", "GDP Growth QoQ"),
    "Employment data": ("release", "Non-Farm Payroll"),
    "Economic calendar": ("releases", None),
    "Central bank interest rates": ("release", "Interest Rates (Fed Funds)"),
    "Carry trade scanner": ("none", None),
    "CPI data": ("release", "CPI YoY"),
    "COT data": ("cot", None),
    "AI news feed": ("ai", None),
    "AAII investor sentiment": ("cache", "aaii_sent_results.cache"),
}


def _live_observation(metric: str, before: datetime | None = None) -> dict[str, Any] | None:
    """Newest observation of the source at or before the capture, if any.

    ``before`` is the capture stamp: the page is a snapshot, so a source that
    only reported later must not be presented as what the page showed.
    """
    kind, key = LIVE_SOURCES.get(metric, ("none", None))
    observed = None
    cutoff = before.date() if before is not None else None
    label = {
        "release": "release store",
        "bar": "daily bars",
        "scenario": "scenario bars",
        "crowd": "crowd history",
        "pcr": "PCR history",
        "cot": "COT history",
        "ai": "AI run",
        "cache": "provider cache",
        "releases": "release store",
    }.get(kind, "no live source")
    if kind == "releases":
        observed = _last_release_store(before)
    elif kind == "release" and key:
        observed = _last_release(key, before)
    elif kind == "bar" and key:
        observed = _last_bar(key, before=cutoff)
    elif kind == "scenario" and key:
        observed = _last_bar(key, "scenario_bars", before=cutoff)
    elif kind == "crowd":
        observed = _last_crowd(before=cutoff)
    elif kind == "pcr":
        observed = _last_pcr(before=cutoff)
    elif kind == "cot":
        observed = _last_cot(before=cutoff)
    elif kind == "ai":
        observed = _last_ai(before)
    elif kind == "cache" and key:
        observed = _last_cache(key, before)
    if observed is None:
        return None
    return {
        "source": label,
        "key": key,
        "observed_at": observed.isoformat(),
        "observed_date": observed.date().isoformat(),
    }


def data_updates_log() -> dict[str, Any]:
    capture = _load("data-updates-log")
    captured = _stamp_datetime(capture["captured_at"])
    capture_day = captured.date()
    metrics = []
    for row in capture["metrics"]:
        live = _live_observation(row["metric"], captured)
        age = (capture_day - date.fromisoformat(live["observed_date"])).days if live else None
        status = (
            "missing" if live is None
            else "ahead" if age is not None and age < 0
            else "same-day" if age == 0
            else "behind" if age is not None and age <= 3
            else "stale"
        )
        metrics.append({**row, "live": live, "age_days": age, "status": status})

    quotes = [{**quote, "live": _live_observation("Price quotes (all symbols)", captured)}
              for quote in capture["quotes"]]
    return {
        **{key: capture[key] for key in (
            "title", "header", "section", "source", "captured_at", "log_columns",
            "quote_columns", "quotes_total", "quotes_shown", "provider_error_row",
            "provider_error_text", "note",
        )},
        "status": "fixture",
        "metrics": metrics,
        "quotes": quotes,
        "parity": {
            "metrics": len(metrics),
            "with_live_source": sum(1 for row in metrics if row["live"] is not None),
            "same_day": sum(1 for row in metrics if row["status"] == "same-day"),
            "behind": sum(1 for row in metrics if row["status"] == "behind"),
            "stale": sum(1 for row in metrics if row["status"] == "stale"),
            "missing": sum(1 for row in metrics if row["status"] == "missing"),
            "quotes_shown": len(quotes),
            "quotes_total": capture["quotes_total"],
        },
        "methodology_note": (
            "The printed Last Update column is the page's own ingestion stamp, not "
            "the release's publication time. The live column shows the newest "
            "observation of the source the metric names (the release store's last "
            "published actual, the last stored bar, the crowd/PCR/COT session, the "
            "AI run); the age is measured against the capture day, so the two "
            "timestamps are never presented as the same quantity."
        ),
        "limitations": [
            "The Carry trade scanner and AAII rows have no durable timestamp of their own (AAII's is the provider cache write).",
            "The release store's last published actual can trail the calendar's ingestion because the miner writes in batches.",
            "The quote table prints 12 rows of 54; the other 42 are not in the export and are not invented.",
            "The AAII 'time until next update' is the provider's error sentence, kept verbatim and not parsed as a duration.",
        ],
    }


# --- Geopolitical Risk Tracker -------------------------------------------------


def _geo_capture() -> dict[str, Any]:
    capture = _load("geopolitical-risk")
    points = capture["points"]
    values = [point["value"] for point in points]
    return {
        **{key: value for key, value in capture.items() if key != "slug"},
        "status": "fixture",
        "distribution": {
            "points": len(points),
            "min": min(values),
            "max": max(values),
            "mean": round(sum(values) / len(values), 2),
            "above_high_threshold": sum(1 for value in values if value >= capture["thresholds"]["high"]),
            "below_low_threshold": sum(1 for value in values if value <= capture["thresholds"]["low"]),
        },
        "live": None,
        "methodology_note": (
            "The 28 points are decoded from the chart's own plotted circles against "
            "the printed 0–100 axis (0 at the plot's bottom, 100 at its top) and the "
            "complete series is served; the export's date labels are thinned to "
            "every second day and are kept as printed, not interpolated."
        ),
        "limitations": [
            "No free geopolitical-risk feed is connected: the page reproduces the 22/10 capture and does not update itself.",
            "The 28 plotted points carry no individual date; only the 15 printed axis labels are dated.",
            "The chart also draws a 30/70 threshold band, but every captured point sits above 70, so the band does not discriminate the series.",
        ],
    }


def geopolitical_risk() -> dict[str, Any]:
    capture = _geo_capture()
    return {
        **capture,
        "ai": {
            "provider": ai_commentary.provider_info(),
            "latest_run": ai_commentary.read_run("geopolitical"),
            "inputs": {"headlines": len(_load("ai-news-feed")["news_rows"])},
        },
    }


def generate_geopolitical_risk(refresh: bool = False) -> dict[str, Any]:
    """On-demand DeepSeek read of the captured headlines (never merged)."""
    news = _load("ai-news-feed")["news_rows"]
    return ai_commentary.generate_risk(news, refresh=refresh)


# --- AI News Feed --------------------------------------------------------------


def _ai_movers() -> list[dict[str, Any]]:
    cards = [card for card in _market_cards() if card["live"] is not None]
    cards.sort(key=lambda card: abs(card["live"]["change_pct"] or 0), reverse=True)
    return [
        {
            "asset": card["asset"],
            "symbol": card["live"]["symbol"],
            "price": card["live"]["price"],
            "change_pct": card["live"]["change_pct"],
            "sample_end": card["live"]["sample_end"],
        }
        for card in cards[:AI_MOVERS]
    ]


def ai_news() -> dict[str, Any]:
    capture = _load("ai-news-feed")
    movers = _ai_movers()
    return {
        **{key: value for key, value in capture.items() if key != "slug"},
        "status": "fixture",
        "ai": {
            "provider": ai_commentary.provider_info(),
            "latest_run": ai_commentary.read_run("market"),
            "inputs": {
                "instruments": len(movers),
                "headlines": len(capture["news_rows"]),
                "movers": movers,
            },
        },
        "parity": {
            "asset_rows_printed": len(capture["asset_rows"]),
            "asset_rows_total": capture["pagination"]["total"],
            "news_rows": len(capture["news_rows"]),
            "test_score_max": max(row["test_score"] for row in capture["asset_rows"]),
            "test_score_min": min(row["test_score"] for row in capture["asset_rows"]),
            "movers_with_live": len(movers),
        },
        "methodology_note": (
            "The 24 printed asset headlines and six market items are the model's own "
            "output, captured verbatim (54 asset rows exist on the page but only 24 "
            "were in the export's viewport). The live block is a new DeepSeek V4.1 "
            "run over today's stored moves and the captured headlines; it is labeled "
            "ai_generated and never replaces the capture."
        ),
        "limitations": [
            "The export virtualises the asset table: 24 of 54 rows are printed and the other 30 are not in the file.",
            "The captured 'Test Score' is the reference model's own confidence, not a probability or a backtested edge.",
            "The live run depends on a configured Vyce AI key (DeepSeek V4.1) and on the daily store, which stops at its last session.",
            "Generated text is commentary, not investment advice; no target, stop or position size is produced.",
        ],
    }


def generate_ai_news(refresh: bool = False) -> dict[str, Any]:
    capture = _load("ai-news-feed")
    return ai_commentary.generate_market(_ai_movers(), capture["news_rows"], refresh=refresh)
