"""Reference Asset Scorecard pack (prints/standartforassetscorecard.png).

Rebuilds the reference dashboard structure 1:1 with honest data:
- Macro group tables (Eco Growth Signal / Jobs Market / Inflation) with Date,
  Actual, Forecast, Surprise and a per-row sentiment.
- Score split (Neutral / Bullish / Bearish votes) with the Very Bullish …
  Very Bearish verdict scale.
- COT positioning card (Long %, Short %, Change %) plus the weekly
  Buys/Sells divergent series.
- Technical Signal and the Total Score verdict.

Data policy: every reading names its source. Macro rows are live FRED series
(+ the ForexFactory calendar feed for release consensus and actuals), sentiment
is the FXSSI retail book, positioning is CFTC, and the technical/seasonality
readings are computed from the stored daily bars. Rows with no connected source
stay ``null`` and are flagged — missing is never faked as real data.

Forecast is the calendar's consensus for one specific release and Surprise is
``actual - forecast`` **of that same release**; they are never mixed across two
different releases.
"""
from __future__ import annotations

import logging
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from threading import Lock
from typing import Any

import config
from api import enrichment_service, macro_service
from api.catalog import fixture_now
from api.catalog import ASSETS, _base_price, _raw_factor
from api.catalog import build_asset_overview
from api.provider_registry import mapping_for
from data import history as history_store
from providers.calendar import CalendarAdapter, CalendarEvent, consensus_for
from providers import cot as cot_provider
from providers import investing_calendar as investing_releases
from providers.sentiment import CrowdSentimentAdapter

logger = logging.getLogger(__name__)
UTC = timezone.utc

# Shared adapters: both cache internally (calendar 1h, sentiment 30m), so the
# feed is polled at release cadence rather than per request.
_CALENDAR = CalendarAdapter()
_SENTIMENT = CrowdSentimentAdapter()
_FIXTURE_RETRIEVED_AT = None  # computed per request from the fixture clock

MODEL_VERSION = "edgefinder-v0"

# The reference dashboard shows a USD-strength verdict axis on the Asset
# Scorecard. Thresholds mirror the reference scale (−12 … +12 displayed).
VERDICT_SCALE = [-12, -7, -4, 4, 7, 12]
VERDICT_LABELS = ["Very Bearish", "Bearish", "Neutral", "Bullish", "Very Bullish"]

# Reference verdict widget (bottom of the print): two synchronized −12…+12
# scales with an ordered list of single-value rows.
SUMMARY_VERDICT_ROWS = [
    ("Technicals", "technical_signal"),
    ("Institutional activity", "cot_net"),
    ("Economic growth", "eco_growth"),
    ("Inflation", "inflation"),
    ("Jobs market", "jobs_market"),
    ("Crowd sentiment signal", "sentiment"),
]


def _summary_value(value: float | None) -> int | None:
    """Map a −1..1 normalized reading onto the reference −12…+12 integer scale."""
    if value is None:
        return None
    return int(round(max(-1.0, min(1.0, value)) * 12))


def _verdict(total: float | None) -> dict[str, Any]:
    # Bands mirror the reference axis: [-12,-7) Very Bearish, [-7,-4) Bearish,
    # [-4,+4) Neutral, [+4,+7) Bullish, [+7,+12] Very Bullish.
    if total is None:
        return {"verdict": VERDICT_LABELS[2], "verdict_index": None}
    for index in range(len(VERDICT_SCALE) - 1):
        low, high = VERDICT_SCALE[index], VERDICT_SCALE[index + 1]
        if low <= total < high:
            clamped = max(0, min(4, index))
            return {"verdict": VERDICT_LABELS[clamped], "verdict_index": clamped}
    return {"verdict": VERDICT_LABELS[-1], "verdict_index": 4}


def _sentiment(surprise: float) -> str:
    if surprise > 0.05:
        return "Bullish"
    if surprise < -0.05:
        return "Bearish"
    return "Neutral"


def _date_label(period: str | None) -> str | None:
    """`2026-09-04` -> `Sep 04` (reference widget shows short US labels)."""
    if not period:
        return None
    try:
        stamp = datetime.strptime(period[:10], "%Y-%m-%d")
        return stamp.strftime("%b %d")
    except ValueError:
        return period


# FRED stamps monthly and quarterly observations on the 1st of the month, so a
# bare "Sep 01" reads like New Year's and hides a two-year-old reading. The
# period label carries the granularity the series actually has.
_PERIOD_FORMATS = {"daily": "%b %d", "weekly": "%b %d", "monthly": "%b %Y", "quarterly": None, "annual": "%Y"}

# An observation older than this is labelled stale instead of being shown as a
# current reading (months of slack cover each frequency's publishing lag).
_STALE_AFTER_DAYS = {"daily": 10, "weekly": 30, "monthly": 100, "quarterly": 220, "annual": 600}


def _frequency_kind(frequency: str | None) -> str:
    text = (frequency or "daily").strip().lower()
    for kind in ("annual", "quarterly", "monthly", "weekly", "daily"):
        if text.startswith(kind[:5]):
            return kind
    return "daily"


def _period_label(period: str | None, frequency: str | None) -> str | None:
    """Period shown with the granularity of the series (Aug 2026, Q2 2026, Sep 05)."""
    if not period:
        return None
    try:
        stamp = datetime.strptime(period[:10], "%Y-%m-%d")
    except ValueError:
        return period
    kind = _frequency_kind(frequency)
    if kind == "quarterly":
        return f"Q{(stamp.month - 1) // 3 + 1} {stamp.year}"
    return stamp.strftime(_PERIOD_FORMATS[kind] or "%b %d")


def _observation_age_days(period: str | None) -> int | None:
    if not period:
        return None
    try:
        stamp = datetime.strptime(period[:10], "%Y-%m-%d").replace(tzinfo=UTC)
    except ValueError:
        return None
    return max(0, (datetime.now(tz=UTC) - stamp).days)


def _macro_row(
    label: str,
    series_id: str | None,
    unit: str,
    actual: float | None,
    forecast: float | None,
    previous: float | None,
    period: str | None,
    status: str,
    source: str,
    group: str,
    frequency: str | None = None,
    consensus: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """One Scorecard macro table row, with each reading and its basis kept apart.

    `consensus` is the calendar feed's block for this row's release:
    ``{forecast, actual, previous, event_date, released, unit}`` already
    converted to the row's unit. When the release has been published, the
    calendar's actual/forecast pair is used so Actual, Forecast and Surprise all
    describe **one** release; otherwise the forecast is the upcoming consensus
    and surprise stays null with a stated reason.

    The Bullish/Bearish mark follows a real surprise when one exists, and
    otherwise falls back to `change_vs_previous` (the move against the previous
    release), which the payload names as such.
    """
    # A release only counts as published when the calendar itself carries its
    # actual. Pairing FRED's latest observation with the calendar's forecast for
    # the *next* release would be a different-release mix — the exact error this
    # module exists to avoid — so Surprise is computed from one event only.
    release_published = bool(consensus and consensus.get("released") and consensus.get("actual") is not None)
    if release_published:
        actual = consensus["actual"]
        previous = consensus.get("previous") if consensus.get("previous") is not None else previous
        period = consensus.get("event_date", period)
        frequency = frequency or "monthly"
        forecast = consensus.get("forecast")
        surprise = (
            round(actual - forecast, 4)
            if actual is not None and forecast is not None
            else None
        )
    else:
        # Pending (or unmatched) release: the row keeps its own series reading as
        # the actual, and the forecast is the *upcoming* consensus — carried with
        # `forecast_basis = "next_release"` so the UI can mark it. Surprise stays
        # empty because actual and forecast would describe different releases.
        forecast = consensus.get("forecast") if consensus else None
        surprise = None
    change = round(actual - previous, 4) if actual is not None and previous is not None else None
    mark_basis = surprise if surprise is not None else change
    # The reference's trailing "*" ("signals that new data is expected in the
    # next few days"): the release store carries the next scheduled occurrence
    # for this row's indicator, so the mark is a fact of the calendar and not a
    # guess from the row's cadence. GOLD's Aug 14 Retail Sales carries it on the
    # print because the next release is due 2026-09-16; Consumer Confidence's
    # next release is 13 days out and prints bare.
    next_release = (consensus or {}).get("next_event_date")
    pending = False
    if next_release:
        try:
            due = datetime.fromisoformat(str(next_release).replace("Z", "+00:00"))
            if due.tzinfo is None:
                due = due.replace(tzinfo=UTC)
            pending = timedelta(0) <= due - datetime.now(tz=UTC) <= timedelta(days=7)
        except ValueError:
            pending = False
    age_days = _observation_age_days(period)
    stale_after = _STALE_AFTER_DAYS[_frequency_kind(frequency)]
    color = "Red" if status == "error" else "Normal"
    return {
        "label": label,
        "series_id": series_id,
        "group": group,
        # "numbers" (the default) or "statement": the 2yr-yield row prints a
        # sentence where the value columns sit. The numeric fields stay on the
        # row as provenance (and the Top Setups Interest Rates column reads
        # them) but the scorecard never prints them.
        "display": "numbers",
        "statement": None,
        "statement_direction": None,
        "date": _date_label(period),
        "period_label": _period_label(period, frequency),
        "period": period,
        "frequency": frequency,
        "age_days": age_days,
        "is_stale": bool(age_days is not None and age_days > stale_after),
        "unit": unit,
        "actual": actual,
        "forecast": forecast,
        "previous": previous,
        "surprise": surprise,
        "change_vs_previous": change,
        "mark_basis": mark_basis,
        "sentiment": _sentiment(mark_basis) if mark_basis is not None else None,
        "date_color": color,
        "status": status,
        "source": source,
        # Reference "*": new data expected in the next few days.
        "pending": pending,
        "next_release": next_release or None,
        "consensus": consensus,
        "surprise_reason": _surprise_reason(consensus, surprise, actual),
        "forecast_note": _forecast_note(consensus, release_published),
        "forecast_basis": (
            "same_release" if release_published and forecast is not None
            else ("next_release" if forecast is not None else None)
        ),
        "mark_basis_kind": "surprise" if surprise is not None else ("change_vs_previous" if change is not None else None),
    }


def _surprise_reason(consensus: dict[str, Any] | None, surprise: float | None, actual: float | None) -> str | None:
    """Why the Surprise cell is empty, in the caller's own words."""
    if surprise is not None:
        return None
    if consensus is None:
        return "no event for this release in the connected calendar window"
    if not consensus.get("released"):
        return "release pending: consensus published, actual not out yet"
    if consensus.get("actual") is None:
        return "release published without a numeric actual"
    if consensus.get("forecast") is None:
        return "no consensus published for this release"
    if actual is None:
        return "actual unavailable from the series source"
    return None


def _forecast_note(consensus: dict[str, Any] | None, release_published: bool) -> str | None:
    """Explain an empty Forecast cell, naming the upcoming consensus when known."""
    if release_published:
        return None
    if consensus is None:
        return "no event in the calendar window"
    upcoming = consensus.get("forecast")
    when = str(consensus.get("event_date") or "")[:10]
    if upcoming is not None:
        return f"next release consensus {upcoming} ({consensus.get('title')} on {when}); not yet published, so it is not shown against the previous actual"
    return f"{consensus.get('title')} on {when} has no consensus published yet"


def _consensus_value(value: float | None, cal_unit: str, row_unit: str) -> float | None:
    """Convert a calendar value into the row's own unit (or None if incomparable)."""
    if value is None:
        return None
    cal_unit = (cal_unit or "").strip()
    row_unit = (row_unit or "").strip()
    if row_unit == "%":
        # Only a percentage consensus may fill a percentage row: a count must
        # never be printed as a percent (or the reverse).
        return round(value, 2) if cal_unit == "%" else None
    if row_unit in {"k", ""}:
        # parse_value already expanded 'K'/'M' to absolute units; a bare number
        # from the feed is taken at face value. A percent is incomparable.
        if cal_unit in {"k", "M"}:
            return round(value / 1000, 2)
        if cal_unit == "":
            return round(value, 2)
        return None
    return round(value, 4)


def calendar_provider_status() -> dict[str, Any]:
    """Feed coverage for /health and the pack's source block."""
    return _CALENDAR.window()


def crowd_provider_status() -> dict[str, Any]:
    """Crowd sentiment coverage for /health and the pack's source block."""
    return _SENTIMENT.status()


def _calendar_events() -> list[CalendarEvent]:
    """Calendar feed events; empty when the feed is unavailable."""
    try:
        return _CALENDAR.events()
    except Exception as exc:  # noqa: BLE001 - provider errors must not break the pack
        logger.warning("calendar feed unavailable: %s", exc)
        return []


def _consensus_block(label: str, row_unit: str, events: list[CalendarEvent]) -> dict[str, Any] | None:
    """Row-ready consensus block: values converted to the row's unit.

    The investing.com release store is the primary source — full publication
    history with per-release consensus, so Actual/Forecast/Surprise always
    describe one release and never empty for staleness. The ForexFactory feed
    stays as the fallback for the *upcoming* release when the store has no
    scheduled row (its one-week window is exactly the upcoming-release source).
    """
    stored = investing_releases.consensus_for_label(label, row_unit)
    if stored is not None:
        return stored
    if not events:
        return None
    block = consensus_for(label, events)
    if block is None:
        return None
    cal_unit = block.get("unit", "")
    converted = {
        "title": block["title"],
        "event_date": block["event_date"],
        "impact": block["impact"],
        "forecast": _consensus_value(block.get("forecast"), cal_unit, row_unit),
        "previous": _consensus_value(block.get("previous"), cal_unit, row_unit),
        "actual": _consensus_value(block.get("actual"), cal_unit, row_unit),
        "released": block["released"],
        "raw_unit": cal_unit,
        "source": block["source"],
    }
    if block.get("released") and converted["actual"] is not None and converted["forecast"] is not None:
        converted["surprise"] = round(converted["actual"] - converted["forecast"], 4)
    else:
        converted["surprise"] = None
        converted["surprise_reason"] = block.get("surprise_reason")
    return converted


def _format_number(value: float, unit: str) -> str:
    if unit == "%":
        return f"{value:.2f}%"
    if abs(value) >= 1000:
        return f"{value:,.0f}"
    return f"{value:g}"


def _fixture_macro_group(group: str, asset: dict) -> dict[str, Any]:
    """Deterministic labeled fixture rows per macro group (reference layout)."""
    seed = sum(ord(c) * (i + 3) for i, c in enumerate(asset["symbol"]))
    pick = seed % 3  # deterministic sentiment mix per asset

    def value(offset: int, base: float, scale: float) -> float:
        return round(base + _raw_factor(asset, offset) * scale, 2)

    session_date = fixture_now().date()

    def period(days_ago: int) -> str:
        return (session_date - timedelta(days=days_ago)).isoformat()

    if group == "eco_growth":
        rows = [
            _macro_row("GDP Growth QoQ", None, "%", value(21, 1.5, 1.2), value(22, 1.3, 0.8), value(23, 1.1, 0.8), period(18), "fixture", "Development macro fixture", group, frequency="quarterly"),
            _macro_row("Manufacturing PMIS", None, "", value(24, 52.0, 4.0), value(25, 52.5, 2.5), value(26, 51.8, 2.5), period(12), "fixture", "Development macro fixture", group),
            _macro_row("Services PMIS", None, "", value(27, 54.0, 4.0), value(28, 53.5, 2.5), value(29, 53.9, 2.5), period(10), "fixture", "Development macro fixture", group),
            _macro_row("Retail Sales MoM", None, "%", value(30, 0.3, 1.0), value(31, 0.2, 0.5), value(32, 0.1, 0.5), period(10), "fixture", "Development macro fixture", group),
            _macro_row("Consumer Confidence", None, "", value(33, 96.0, 12.0), value(34, 97.0, 6.0), value(35, 95.5, 6.0), period(18), "fixture", "Development macro fixture", group),
        ]
    elif group == "jobs_market":
        rows = [
            _macro_row("Non-Farm Payroll", None, "k", value(41, 162.0, 120.0), value(42, 55.0, 40.0), value(43, 107.0, 40.0), period(7), "fixture", "Development macro fixture", group),
            _macro_row("Unemployment Rate %", None, "%", value(44, 4.2, 0.4), value(45, 4.2, 0.2), value(46, 4.3, 0.2), period(7), "fixture", "Development macro fixture", group, frequency="monthly"),
            _macro_row("Weekly Jobless Claims", None, "k", value(47, 231.0, 40.0), value(48, 225.0, 15.0), value(49, 228.0, 15.0), period(8), "fixture", "Development macro fixture", group),
            _macro_row("ADP Employment Change", None, "k", value(50, 99.0, 80.0), value(51, 88.0, 30.0), value(52, 92.0, 30.0), period(9), "fixture", "Development macro fixture", group),
            _macro_row("JOLTS Job Openings", None, "k", value(53, 7640.0, 900.0), value(54, 7700.0, 300.0), value(55, 7600.0, 300.0), period(13), "fixture", "Development macro fixture", group),
        ]
    else:  # inflation
        rows = [
            _macro_row("CPI YoY", None, "%", value(61, 2.9, 0.8), value(62, 2.9, 0.2), value(63, 3.0, 0.2), period(30), "fixture", "Development macro fixture", group),
            _macro_row("PPI YoY", None, "%", value(64, 3.3, 0.8), value(65, 3.2, 0.2), value(66, 3.1, 0.2), period(28), "fixture", "Development macro fixture", group),
            _macro_row("PCE YoY", None, "%", value(67, 2.6, 0.6), value(68, 2.6, 0.2), value(69, 2.7, 0.2), period(13), "fixture", "Development macro fixture", group),
            # The reference's inflation card holds four rows: the three price
            # indices and the 2yr-yield statement. A policy-rate row is not part
            # of that card (the 14-row table is exactly what the print shows),
            # so no Fed Funds row is emitted — the yield row is the rate metric.
            _macro_row("2 Yr Yield (21 day SMA)", None, "%", value(73, 3.74, 0.4), None, None, period(1), "fixture", "Development macro fixture", group),
        ]
    return {"group": group, "rows": rows}


# Reference layout rows (pages/ Asset Scorecard HTML) mapped to FRED series.
# Transforms are applied to raw index levels: yoy (YoY %), mom (%), qoq (%),
# diff_k (monthly change in thousands, e.g. payrolls), level, sma21.
# `None` series = no approved FRED series exists; the row stays "missing".
_LIVE_REFERENCE_ROWS: list[tuple[str, str, str | None, str, str]] = [
    ("eco_growth", "GDP Growth QoQ", "GDPC1", "%", "qoq"),
    # No free FRED series exists for the ISM PMI or the ADP release; the calendar
    # feed supplies their consensus/actual when the release falls in its window.
    ("eco_growth", "Manufacturing PMIS", None, "", "level"),
    ("eco_growth", "Services PMIS", None, "", "level"),
    ("eco_growth", "Retail Sales MoM", "RSAFSNA", "%", "mom"),
    ("eco_growth", "Consumer Confidence", "UMCSENT", "", "level"),
    ("jobs_market", "Non-Farm Payroll", "PAYEMS", "k", "diff_k"),
    ("jobs_market", "Unemployment Rate %", "UNRATE", "%", "level"),
    ("jobs_market", "Weekly Jobless Claims", "ICSA", "k", "level_k"),
    ("jobs_market", "ADP Employment Change", None, "k", "diff_k"),
    # JOLTS is read in millions in the reference table (7.27M / 7.33M / −0.06M), so
    # the row keeps that unit and the FRED series is scaled into it.
    ("jobs_market", "JOLTS Job Openings", "JTSJOL", "M", "level_m"),
    # CPI/PPI are index levels transformed to YoY, so the reading tracks the
    # current release instead of a stopped annual series.
    ("inflation", "CPI YoY", "CPIAUCSL", "%", "yoy"),
    ("inflation", "PPI YoY", "PPIFIS", "%", "yoy"),
    ("inflation", "PCE YoY", "PCEPI", "%", "yoy"),
    # The reference's own table (14 rows: 5 growth, 5 jobs, 4 inflation) has no
    # policy-rate row: the rate dimension of the macro block is the 2yr yield,
    # whose row prints a statement instead of numbers ("The 2yr yield is rising
    # (hawkish)") with its Bearish/Bullish chip. A Fed Funds row here used to
    # add a 15th row the reference does not show.
    ("inflation", "2 Yr Yield (21 day SMA)", "DGS2", "%", "sma21"),
]

# The one row that prints as a sentence rather than as numbers, exactly as the
# reference lays it out. Its direction is the rate metric every other page
# carries in the "Interest Rates" column.
_VELOCITY_ROW = "2 Yr Yield (21 day SMA)"
_STATEMENTS = {
    "rising": "The 2yr yield is rising (hawkish)",
    "falling": "The 2yr yield is falling (dovish)",
    "flat": "The 2yr yield is flat (neutral)",
}


def _transform_observation(transform: str, values: list[float], points: int) -> float | None:
    """Apply the reference transform to the last `points` observations."""
    if len(values) < max(2, points):
        return None
    if transform == "level":
        return round(values[-1], 2)
    if transform == "yoy":
        return round((values[-1] / values[-13] - 1) * 100, 2) if len(values) >= 13 else None
    if transform == "mom":
        return round((values[-1] / values[-2] - 1) * 100, 2)
    if transform == "qoq":
        return round((values[-1] / values[-2] - 1) * 100, 2)  # quarterly series: consecutive quarters
    if transform == "diff_k":
        return round(values[-1] - values[-2], 0)
    if transform == "level_k":
        return round(values[-1] / 1000, 0)  # persons -> thousands (claims)
    if transform == "level_m":
        return round(values[-1] / 1000, 2)  # thousands -> millions (JOLTS)
    return None


def _live_reference_macro_rows() -> list[dict[str, Any]]:
    """Reference rows in live mode: FRED values + transforms + release consensus.

    Series fetches run concurrently — one worker per series, so a cold cache is
    a single wave of FRED round-trips instead of two — and a short TTL cache
    keeps repeat views instant: macro indicators change at most once per
    release, not per request.

    Consensus comes from the calendar feed. A row whose release the feed has
    published is rebuilt around that release, so Actual, Forecast and Surprise
    all describe one event. Otherwise the FRED reading stands on its own, the
    Forecast cell carries the upcoming consensus when the feed has one, and
    Surprise stays empty with an explicit reason.
    """
    active = [item for item in _LIVE_REFERENCE_ROWS if item[2] is not None]
    with ThreadPoolExecutor(max_workers=max(1, len(active))) as pool:
        fetched = dict(zip([item[2] for item in active], pool.map(
            # Two extra observations: one for the transform's window, one so the
            # same transform applied to the previous release still fits.
            lambda item: _fetch_series_safe(item[2], _reference_window(item[4]) + 2),
            active,
        )))
    events = _calendar_events()
    rows: list[dict[str, Any]] = []
    for group, label, series_id, unit, transform in _LIVE_REFERENCE_ROWS:
        consensus = _consensus_block(label, unit, events)
        released = bool(consensus and consensus.get("released") and consensus.get("actual") is not None)
        series = fetched.get(series_id) if series_id else None
        if series is None:
            if released:
                rows.append(_macro_row(
                    label, series_id, unit, None, None, None, None,
                    "live", consensus["source"], group, frequency="monthly", consensus=consensus,
                ))
                continue
            rows.append(_macro_row(
                label, series_id, unit, None, None, None, None, "missing",
                "FRED (no direct series)" if series_id is None else "FRED", group,
                consensus=consensus,
            ))
            continue
        window = _reference_window(transform)
        values = [record["value"] for record in series["records"] if record["value"] is not None]
        if transform == "sma21":
            actual = round(sum(values[-21:]) / min(21, len(values)), 2) if values else None
        else:
            actual = _transform_observation(transform, values, window)
        if actual is None:
            rows.append(_macro_row(
                label, series_id, unit, None, None, None, None, "missing",
                "FRED (insufficient window)", group, consensus=consensus,
            ))
            continue
        previous = _previous_observation(transform, values, window)
        rows.append(_macro_row(
            label, series_id, unit, actual, None, previous,
            series["records"][-1]["timestamp"][:10], series["status"], series["source"], group,
            frequency=series.get("frequency"), consensus=consensus,
        ))
    return _with_statement(rows)


def _with_statement(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Give the 2yr-yield row the sentence the reference prints in its place.

    The reference's inflation card does not print the yield's numbers: the row
    reads *"The 2yr yield is rising (hawkish)"* with its Bearish/Bullish chip.
    The direction is taken from the row's own reading against the previous one,
    so the sentence is auditable rather than decorative, and the numeric fields
    stay on the row as provenance (the Top Setups *Interest Rates* column reads
    the same mark).
    """
    for row in rows:
        if row.get("label") != _VELOCITY_ROW:
            continue
        change = row.get("change_vs_previous")
        if change is None:
            direction = "flat"
        else:
            direction = "rising" if change > 0 else "falling" if change < 0 else "flat"
        row["display"] = "statement"
        row["statement_direction"] = direction
        row["statement"] = _STATEMENTS[direction]
    return rows


def _reference_window(transform: str) -> int:
    return 21 if transform == "sma21" else (13 if transform == "yoy" else 2)


def _previous_observation(transform: str, values: list[float], window: int) -> float | None:
    """The same transform applied to the series one release earlier."""
    if len(values) < 2:
        return None
    trimmed = values[:-1]
    if transform == "sma21":
        return round(sum(trimmed[-21:]) / min(21, len(trimmed)), 2) if trimmed else None
    return _transform_observation(transform, trimmed, window)


def _fetch_series_safe(series_id: str, points: int) -> dict | None:
    """get_series with TTL cache; network errors degrade to a missing row."""
    cached = _SERIES_CACHE.get(series_id)
    if cached is not None:
        return cached
    try:
        series = macro_service.get_series(series_id, points=points)
    except Exception:
        return None
    _SERIES_CACHE.set(series_id, series)
    return series


class _TtlCache:
    """Tiny TTL cache so repeat scorecard views skip redundant FRED round-trips."""

    def __init__(self, ttl_seconds: int = 900) -> None:
        self._ttl = timedelta(seconds=ttl_seconds)
        self._store: dict[str, tuple[datetime, Any]] = {}
        self._lock = Lock()

    def get(self, key: str) -> Any | None:
        with self._lock:
            entry = self._store.get(key)
            if entry and datetime.now(tz=UTC) - entry[0] < self._ttl:
                return entry[1]
            return None

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            self._store[key] = (datetime.now(tz=UTC), value)


_SERIES_CACHE = _TtlCache(ttl_seconds=900)


def _current_seasonality_row(symbol: str) -> dict[str, Any] | None:
    """The stored seasonality block for the current calendar month, if any."""
    try:
        months = (enrichment_service.get_seasonality(symbol) or {}).get("months") or []
    except KeyError:
        return None
    index = datetime.now(tz=UTC).month - 1
    return months[index] if 0 <= index < len(months) else None


# --- Reference signal model -----------------------------------------------------
#
# The reference platform documents how a surprise is scored, in its own page:
#
#   "It assigns a bullish or bearish score based on how the data 'surprises' the
#    market. For example, a higher-than-expected GDP print is scored as bullish for
#    indices and industrial commodities, but bearish for safe havens like Gold."
#   "For example, a higher-than-expected CPI print is scored as bearish for indices,
#    gold and industrial commodities, but bullish for the currency..."
#
# The same surprise therefore carries opposite signs on different assets, which two
# prints of the same session confirm: PPI +0.10% reads Bearish on GOLD and Bullish
# on US-DOLLAR; Non-Farm Payroll +107k reads Bearish on GOLD and Bullish on the
# dollar. The section scores are the *sums* of those marks — Technical −3/3,
# Sentiment 3/2, Macroeconomic 2/−1 — and the EdgeFinder score is their sum (2 on
# GOLD, 4 on US-DOLLAR), with the gauge bands at ±3 and ±7 (its own ruler reads
# …−7, −4, −3, 3, 4, 7…).
#
# Before this the engine applied one absolute sign (positive surprise → Bullish)
# to every asset: it reproduced the US-DOLLAR print and inverted the GOLD one on
# 8 of 15 rows. An inferred direction is a bug that re-appears on every refresh;
# the documented rule is the one implemented here.
_DOLLAR_ASSETS = {"DXY"}
_USD_BASE_PAIRS = {"USDJPY", "USDCAD", "USDCHF"}
_NON_USD_BASE_PAIRS = {"EURUSD", "GBPUSD", "AUDUSD", "NZDUSD", "EURGBP"}
# Safe havens move against strong US data (documented) — GLD is gold, not a basket.
_SAFE_HAVENS = {"XAUUSD", "XAGUSD", "GLD"}
_INDUSTRIAL_COMMODITIES = {"USOIL", "UKOIL", "COPPER", "NATGAS", "CORN", "WHEAT"}
_RISK_GROUPS = {"indices", "equities", "etfs", "crypto"}
# Bond and volatility instruments: the reference documents no rule for them, so the
# mark stays direct and the payload names the reason instead of guessing an
# inversion that cannot be evidenced.
_NO_DOCUMENTED_RULE = {"TLT", "VIX", "US02Y", "US10Y"}
# Gauge bands of the reference scale, read off the reference's own score-history
# chart legend ("Bullish 4 · Bullish 7 · Bearish −4 · Bearish −7 · Very Bullish 7
# · Very Bullish 12 · Very Bearish −7 · Very Bearish −12"): |score| ≤ 3 Neutral,
# 4…7 Bullish/Bearish, 8+ Very. Those are the bands of the four *score rows*.
_REFERENCE_BANDS: tuple[tuple[int, str], ...] = ((7, "Very Bullish"), (4, "Bullish"), (-4, "Neutral"), (-7, "Bearish"))
# Section chips are not on that gauge. The print shows them directional for ±1/±2
# sums (Technicals −2 → Very Bearish, Institutional +2 → Bullish, Inflation −2 →
# Bearish, Jobs +1 → Bullish), so a section chip uses the sum's own scale: 0
# Neutral, ±1…±2 Bullish/Bearish, ±3 or more Very. The reference's own group
# formula is not documented and its two prints contradict any single rule (two
# sections with the same +2 sum print "Bullish" and "Very Bullish"), so the method
# travels with the number in `groups[].method`.
_SECTION_BANDS: tuple[tuple[int, str], ...] = ((3, "Very Bullish"), (1, "Bullish"), (0, "Neutral"), (-2, "Bearish"))
_GROUP_LABELS = (("eco_growth", "Economic growth"), ("inflation", "Inflation"), ("jobs_market", "Jobs market"))

# Indicators whose *direction* is inverse to the growth reading: a higher
# Jobless Claims print means a weaker labour market. The raw surprise is
# bullish for the series (claims above forecast), but the reference prints the
# row's chip against the economy — USOIL/GOLD both show "+1k → Bearish". The
# inversion is intrinsic to the row, applied before the per-asset direction, so
# a claim rising is Bearish for every instrument and a claim falling Bullish.
_INVERSE_INDICATORS = frozenset({"Weekly Jobless Claims"})


def _indicator_sign(label: str | None) -> int:
    """+1 for a reading used as-is, −1 for an inverse indicator (see above)."""
    return -1 if label in _INVERSE_INDICATORS else 1


def _reference_verdict(score: float) -> str:
    """Five-level verdict of a reference-scale score (Very Bearish … Very Bullish).

    Bands are the gauge's own ticks — |score| ≤ 3 Neutral, 4…6 directional, ≥ 7
    the "very" ends — and they are symmetric, so −4 and −7 land in the negative
    bands the legend names ("Bearish −4", "Bearish −7", "Very Bearish −7"): −4 is
    Bearish and −7 is Very Bearish. The earlier `score >= limit` scan put both a
    band higher (−4 Neutral, −7 Bearish).
    """
    if score >= _REFERENCE_BANDS[0][0]:
        return _REFERENCE_BANDS[0][1]
    if score >= _REFERENCE_BANDS[1][0]:
        return _REFERENCE_BANDS[1][1]
    if score > _REFERENCE_BANDS[2][0]:
        return "Neutral"
    if score > _REFERENCE_BANDS[3][0]:
        return _REFERENCE_BANDS[3][1]
    return "Very Bearish"


def _section_verdict(score: float | None) -> str | None:
    """Chip of one section row, on the sum's own scale (see `_SECTION_BANDS`)."""
    if score is None:
        return None
    for limit, verdict in _SECTION_BANDS:
        if score >= limit:
            return verdict
    return "Very Bearish"


def _direction_word(value: int | None) -> str | None:
    """±1/0 → the reference's own Bullish/Bearish/Neutral wording."""
    if value is None:
        return None
    return "Bullish" if value > 0 else "Bearish" if value < 0 else "Neutral"


def _sign_mark(value: Any) -> int | None:
    """One reading's vote in the reference arithmetic: ±1, or 0 for neutral."""
    if value is None:
        return None
    if isinstance(value, str):
        value = _verdict_mark(value)
    if value is None:
        return None
    return 1 if value > 0 else -1 if value < 0 else 0


# Every currency with a mined heatmap region store. All eight now carry the
# growth/jobs/inflation set a Scorecard reads (plus the CPI YoY row the
# year-x-year page needs). Keeping this in step with the miner's own
# `_CURRENCY_TO_REGION` is what lets a cross like AUDNZD read the AU and NZ
# stores instead of collapsing to "no local data".
_CURRENCY_REGION = {
    "USD": "US", "AUD": "AU", "JPY": "JP", "EUR": "EU", "GBP": "UK",
    "NZD": "NZ", "CAD": "CA", "CHF": "CH",
}
_CURRENCY_NAMES = {
    "USD": "United States", "AUD": "Australia", "JPY": "Japan",
    "EUR": "Euro area", "GBP": "United Kingdom",
    "NZD": "New Zealand", "CAD": "Canada", "CHF": "Switzerland",
}
# Only these regional series are approved for currency-local context. Unsupported
# currencies are deliberately reported as unavailable rather than borrowing US,
# Australian, or Japanese data under a different currency label.
_LOCAL_SERIES = {
    "AU": {"CPI YoY": "AUSCPIALLQINMEI", "2 Yr Yield (21 day SMA)": "IRLTLT01AUM156N"},
    "JP": {"CPI YoY": "JPNCPIALLMINMEI", "2 Yr Yield (21 day SMA)": "IRLTLT01JPM156N"},
    "EU": {"CPI YoY": "CP0000EZ19M086NEST", "2 Yr Yield (21 day SMA)": "IRLTLT01EZM156N"},
    "UK": {"CPI YoY": "GBRCPIALLMINMEI", "2 Yr Yield (21 day SMA)": "IRLTLT01GBM156N"},
}


def _currency_legs(asset: dict[str, Any]) -> tuple[str, str | None]:
    """Return base/quote currency exposure without inferring unsupported crosses."""
    symbol = str(asset.get("symbol", "")).upper()
    if asset.get("asset_class") != "forex":
        # XAUUSD/BTCUSD are six-letter symbols too, but they are not currency
        # pairs. Treating them as FX was a subtle source of missing macro votes.
        return "USD", None
    if len(symbol) == 6 and symbol[:3].isalpha() and symbol[3:].isalpha():
        return symbol[:3], symbol[3:]
    return "USD", None


def _macro_scope(asset: dict[str, Any]) -> dict[str, Any]:
    base, quote = _currency_legs(asset)
    currencies = [base] + ([quote] if quote else [])
    regions = []
    unsupported = []
    for currency in currencies:
        region = _CURRENCY_REGION.get(currency)
        if region is None:
            unsupported.append(currency)
        else:
            regions.append({"currency": currency, "region": region, "name": _CURRENCY_NAMES[currency]})
    return {
        "base_currency": base,
        "quote_currency": quote,
        "legs": regions,
        "unsupported_currencies": unsupported,
        "status": "partial" if unsupported else "available",
        "note": (
            "FX macro is evaluated base currency versus quote currency. "
            "Regional series are used only where an approved local catalog exists; "
            "unsupported currencies remain missing instead of inheriting US readings."
        ),
    }


def _release_cadence_days(dates: list[str]) -> float:
    """How often this row's own releases land, from its stored history.

    Self-calibrating on purpose: a monthly indicator publishes every ~30 days
    and a quarterly one every ~92, so a single global freshness threshold would
    either retire live quarterly data or keep accepting a year-old monthly row.
    The lower quartile is used rather than the median: a row that went quiet
    mid-history (or was re-published after a long gap) pushes the median up and
    would keep its stale reading alive, while the tight quartile still describes
    how often the row actually lands.
    """
    days = sorted({d for d in dates if d})
    gaps = sorted((date.fromisoformat(b) - date.fromisoformat(a)).days for a, b in zip(days, days[1:]))
    gaps = [gap for gap in gaps if 0 < gap <= 400]
    if not gaps:
        return 30.0
    return float(gaps[len(gaps) // 4])


# A reading is still "current" while it is inside 2.5 of its own publication
# gaps (floor 120 days so a quarterly row is never retired a week early).
_STALE_CADENCE_MULTIPLE = 2.5
_STALE_MIN_DAYS = 120.0


def _regional_release_rows(region: str) -> dict[str, dict[str, Any]]:
    """Latest release per reference row from the unified investing.com store.

    The country Economic Heatmap pages mine the same calendar the reference
    platform reads, one store key per indicator ('AU CPI YoY'). This turns that
    persisted store into Scorecard-style rows so every asset scored against
    this region reads the SAME numbers the heatmap page prints — one source,
    one identity-gated pipeline, no per-page re-mining.

    Rows are keyed by the store key's *family* — the reference row the release
    answers — because a pair votes on a row only when both legs publish the same
    indicator, whatever variant each country prints (AU Retail Sales MoM vs
    NZ Retail Sales QoQ vs JP Retail Sales YoY are all the Retail Sales row).

    A row whose newest reading has gone quiet (investing.com retired 'Australia
    Retail Sales MoM' after Jul 2025, so its stored surprise was 412 days old)
    is dropped instead of voting with a stale number; it is reported in the
    context's ``stale`` list so the coverage gap stays visible.
    """
    rows, _stale = _regional_store_scan(region)
    return rows


def _regional_store_scan(region: str) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """One pass over a region's store: current rows plus the retired ones."""
    rows: dict[str, dict[str, Any]] = {}
    stale: dict[str, dict[str, Any]] = {}
    for key in investing_releases.region_store_keys(region):
        if not investing_releases.store_identity(key)[0]:
            continue
        releases = investing_releases.load_releases(key).get("releases") or []
        published = [r for r in releases if r.get("actual") is not None]
        if not published:
            continue
        latest = published[-1]
        spec = investing_releases.all_indicator_specs().get(key, {})
        family = investing_releases.indicator_family(key)
        label = key.split(" ", 1)[1] if " " in key else key
        staleness = _row_staleness(key, published, latest)
        if staleness:
            stale[family] = staleness
            continue
        rows[family] = {
            "label": label,
            "family": family,
            "store_key": key,
            "unit": spec.get("unit", ""),
            "actual": latest.get("actual"),
            "forecast": latest.get("forecast"),
            "previous": latest.get("previous"),
            "period": latest.get("date"),
            "released": True,
            "source": f"investing.com calendar store ({key})",
        }
    return rows, stale


def _row_staleness(key: str, published: list[dict[str, Any]], latest: dict[str, Any]) -> dict[str, Any] | None:
    """Is this row's newest reading too old to vote? None when it is current."""
    try:
        age_days = (date.today() - date.fromisoformat(str(latest.get("date")))).days
    except (TypeError, ValueError):
        return {"key": key, "reason": "undated"}
    cadence = _release_cadence_days([str(r.get("date") or "") for r in published])
    limit = max(_STALE_MIN_DAYS, _STALE_CADENCE_MULTIPLE * cadence)
    if age_days <= limit:
        return None
    return {
        "key": key,
        "age_days": age_days,
        "cadence_days": round(cadence, 1),
        "limit_days": round(limit, 1),
        "latest": latest.get("date"),
        "reason": (
            f"the newest stored reading is {age_days} days old while this row "
            f"publishes about every {round(cadence)} days; the release appears retired at the source"
        ),
    }


def _local_macro_context(currency: str) -> dict[str, Any]:
    """Read one currency's local macro context, from the unified heatmap store.

    Primary source: the country Economic Heatmap mining (persisted in
    data/store/releases/<REGION> <label>.json, identity-gated at capture and
    read time). Fallback: the FRED regional series, whose reading carries no
    consensus. Unsupported currencies are deliberately reported as unavailable
    rather than borrowing US, Australian, or Japanese data under a different
    currency label.
    """
    region = _CURRENCY_REGION.get(currency)
    if currency == "USD":
        return {"currency": currency, "region": "US", "status": "live", "source": "US scorecard rows"}
    context: dict[str, Any] = {"currency": currency, "region": region, "status": "live", "source": "investing.com heatmap store", "rows": {}, "stale": []}
    store_rows, stale_rows = _regional_store_scan(region) if region else ({}, {})
    # Freshness guard: a retired release (its store stopped at the source) must
    # not keep voting with a year-old surprise as if it were today's print.
    context["stale"] = [{"family": family, **info} for family, info in sorted(stale_rows.items())]
    for family, release in store_rows.items():
        actual, forecast, previous = release["actual"], release["forecast"], release["previous"]
        surprise = round(actual - forecast, 4) if actual is not None and forecast is not None else None
        change = round(actual - previous, 4) if actual is not None and previous is not None else None
        mark_basis = surprise if surprise is not None else change
        context["rows"][family] = {
            "label": release["label"],
            "family": family,
            "store_key": release["store_key"],
            "actual": actual,
            "forecast": forecast,
            "previous": previous,
            "surprise": surprise,
            "change_vs_previous": change,
            "period": release["period"],
            "source": release["source"],
            "mark_basis_kind": "surprise" if surprise is not None else ("change_vs_previous" if change is not None else None),
            "sentiment": _sentiment(mark_basis) if mark_basis is not None else None,
        }
    if context["rows"]:
        return context
    # Store empty for this region: fall back to the FRED local series so the
    # context degrades to change-vs-previous evidence instead of vanishing.
    if not macro_service.macro_provider_enabled():
        return {"currency": currency, "region": region, "status": "missing", "source": "local FRED macro provider not configured"}
    if region is None or region not in _LOCAL_SERIES:
        return {"currency": currency, "region": region, "status": "missing", "source": "no approved local macro series"}
    context["source"] = "FRED regional series"
    for label, series_id in _LOCAL_SERIES[region].items():
        transform = "yoy" if label == "CPI YoY" else "sma21"
        window = _reference_window(transform)
        series = _fetch_series_safe(series_id, window + 2)
        if series is None:
            context["status"] = "partial"
            continue
        values = [record["value"] for record in series.get("records", []) if record.get("value") is not None]
        actual = (
            _transform_observation(transform, values, window)
            if transform != "sma21" else
            (round(sum(values[-21:]) / min(21, len(values)), 2) if len(values) >= 2 else None)
        )
        previous = _previous_observation(transform, values, window)
        if actual is None:
            context["status"] = "partial"
            continue
        context["rows"][label] = {
            "actual": actual,
            "previous": previous,
            "change_vs_previous": round(actual - previous, 4) if previous is not None else None,
            "series_id": series_id,
            "source": series.get("source", "FRED regional series"),
            "period": series["records"][-1]["timestamp"][:10],
            # No local consensus was obtained: this mark is a local change
            # context, not a release surprise.
            "mark_basis_kind": "change_vs_previous" if previous is not None else None,
            "sentiment": _sentiment(actual - previous) if previous is not None else None,
        }
    if not context["rows"]:
        context["status"] = "missing"
    return context


def _asset_macro_context(asset: dict[str, Any]) -> dict[str, Any]:
    scope = _macro_scope(asset)
    contexts = {leg["currency"]: _local_macro_context(leg["currency"]) for leg in scope["legs"]}
    return {**scope, "contexts": contexts}


# Short TTL cache over the store-backed local contexts: the releases change
# at most once per publication, but Top Setups + Scorecard recompute them
# many times per request (one context per currency leg, per asset). The entry
# is keyed to the current _local_macro_context function object, so replacing
# that implementation (tests monkeypatch it) invalidates every cached entry.
_LOCAL_CONTEXT_CACHE: dict[str, tuple[Any, float, dict[str, Any]]] = {}
_LOCAL_CONTEXT_TTL_SECONDS = 300.0


def _cached_local_context(currency: str) -> dict[str, Any]:
    marker = _local_macro_context
    entry = _LOCAL_CONTEXT_CACHE.get(currency)
    now = datetime.now(tz=UTC).timestamp()
    if entry and entry[0] is marker and now - entry[1] < _LOCAL_CONTEXT_TTL_SECONDS:
        return entry[2]
    context = _local_macro_context(currency)
    _LOCAL_CONTEXT_CACHE[currency] = (marker, now, context)
    return context


def _label_supports_differential(asset: dict[str, Any], label: str) -> bool:
    """Can this label be marked from the two currencies' local evidence?

    Labels the unified heatmap store mines for both legs can be differenced
    directly. The USD leg always has evidence — its reading is the US row
    itself — so a cross against the dollar is supported when the other leg's
    store has the label. A rate series without a local store release falls
    back to the FRED local proxy inside the context.
    """
    base, quote = _currency_legs(asset)
    if quote is None:
        return False
    def leg_has_label(currency: str) -> bool:
        if currency == "USD":
            return True
        return _cached_local_context(currency).get("rows", {}).get(label) is not None
    return leg_has_label(base) and leg_has_label(quote)


def _local_differential_mark(asset: dict[str, Any], label: str, us_row: dict[str, Any]) -> int | None:
    """Mark a local-vs-quote pair from both currencies' own readings.

    Any indicator the unified heatmap store mines for both currencies is
    differenced directly (base sentiment minus quote sentiment); the 2yr-yield
    row keeps its US/FRED rate proxy on the legs that lack a local release.
    Labels with no two-sided evidence stay null here — this prevents the old
    error where AUD and JPY silently inherited every US surprise — and the
    caller answers the row from the dollar leg (`_us_leg_fallback_mark`) when
    the pair actually has one.

    The difference is deliberately NOT clamped. The 2026-09-17 matrix print
    (prints/NEW prints/topsetups_today.png) prints |2| cells and sums them:
    EURUSD shows sPMI −2 · Retail −2, and its Score is the exact sum of its
    columns (−2 −1 −2 −1 −2 = −8); both −2 cells are precisely the unclamped
    base-minus-quote difference (EU sPMI −1 − US sPMI +1 = −2, EU Retail −1 −
    US Retail +1 = −2). An earlier build clamped here to close one FX Scorecard
    card (−5 on the 2026-09-15 capture, a different day's data); that clamp made
    a −2 cell impossible and is gone. Scorecard and matrix now read the same
    marks, so one instrument cannot show two scores on two pages of one build.
    """
    base, quote = _currency_legs(asset)
    if quote is None:
        return None
    base_context = _cached_local_context(base)
    quote_context = _cached_local_context(quote)
    def row_mark(currency: str, context: dict[str, Any]) -> int | None:
        if currency == "USD":
            mark = _sign_mark(us_row.get("sentiment"))
        else:
            local_row = (context.get("rows") or {}).get(label)
            mark = _sign_mark(local_row.get("sentiment")) if local_row else None
        # An inverse indicator (Jobless Claims) reads the opposite way on both
        # legs before the differential, so a rising claim is Bearish on either.
        return None if mark is None else mark * _indicator_sign(label)
    base_mark = row_mark(base, base_context)
    quote_mark = row_mark(quote, quote_context)
    if base_mark is None or quote_mark is None:
        return None
    return base_mark - quote_mark


def _us_leg_fallback_mark(asset: dict[str, Any], label: str, us_row: dict[str, Any]) -> int | None:
    """Mark a USD-leg pair's row from the dollar leg when the other leg is silent.

    The reference's own labels for those rows are the US series names ("JOLTS",
    "ADP", "Weekly unemp. claims"), and its Sep-15 prints read them exactly that
    way: every EURUSD row with no Euro-area release (Consumer Conf., NFP,
    claims, ADP, JOLTS, PCE) carries the US surprise with the pair's dollar
    exposure applied, and USDJPY reads the same rows directly. The guard is the
    dollar leg: a cross with no USD leg (GBPAUD, AUDJPY …) keeps the row Neutral,
    which is what its own print shows for every jobs row — this is the earlier
    "AUD and JPY silently inherited every US surprise" error kept fixed.
    """
    base, quote = _currency_legs(asset)
    if base != "USD" and quote != "USD":
        return None
    us_directed = _sign_mark(_flip_sentiment(us_row.get("sentiment"), _indicator_sign(label)))
    if us_directed is None:
        return None
    # Quote-USD pairs vote against the dollar (a strong US print sinks EURUSD);
    # USD-base pairs vote with it (the same print lifts USDJPY).
    return us_directed if base == "USD" else -us_directed


def _top_setup_macro_mark(asset: dict[str, Any], label: str, row: dict[str, Any] | None) -> int | None:
    """Retained for callers that need the standalone mark."""
    if row is None:
        return None
    diff = _local_differential_mark(asset, label, row)
    if diff is not None:
        return max(-1, min(1, diff))
    return row.get("reference_mark")




def _top_setup_macro_note(asset: dict[str, Any], label: str, row: dict[str, Any] | None) -> str:
    """Name the basis of the mark the ECO score counts for this cell."""
    scope = _macro_scope(asset)
    if row is None:
        return f"{label}: no macro reading"
    mark = row.get("reference_mark")
    if scope["quote_currency"]:
        # The cell shows the same mark the ECO score sums and names where it
        # came from, so a dollar-leg mark never reads as local evidence.
        basis_text = {
            "base_minus_quote_local_series": (
                f"local base-vs-quote differential ({scope['base_currency']}/{scope['quote_currency']})"
                " · investing.com heatmap store"
            ),
            "us_leg_surprise_usd_exposure": (
                "no release for the second leg, so the mark comes from the dollar leg with the "
                "pair's USD exposure — the reference's own rule for this column"
            ),
        }.get(
            row.get("asset_macro_basis"),
            "local base-vs-quote data unavailable",
        )
        return f"{label}: {basis_text} (mark {mark:+d})" if mark is not None else f"{label}: {basis_text} (no mark)"
    return (
        f"{label}: {row.get('sentiment') or 'No data'} — {row.get('actual', 'No data')}{row.get('unit') or ''} "
        f"({row.get('period_label') or row.get('date') or 'n/a'}) · {row.get('source')}"
    )


def _macro_direction(asset: dict[str, Any]) -> dict[str, Any]:
    """Per-family sign of a positive surprise for this asset, and why.

    ``activity`` covers growth and jobs rows, ``inflation`` the price and rate rows.
    """
    symbol = str(asset.get("symbol", "")).upper()
    klass = str(asset.get("asset_class", ""))
    if symbol in _DOLLAR_ASSETS or symbol in _USD_BASE_PAIRS:
        basis, activity, inflation = "dollar", 1, 1
    elif symbol in _SAFE_HAVENS:
        basis, activity, inflation = "safe_haven", -1, -1
    elif symbol in _NON_USD_BASE_PAIRS:
        basis, activity, inflation = "non_usd_base_pair", -1, -1
    elif symbol in _NO_DOCUMENTED_RULE:
        basis, activity, inflation = "no_documented_rule", 1, 1
    elif symbol in _INDUSTRIAL_COMMODITIES or klass == "commodities":
        basis, activity, inflation = "industrial_commodity", 1, -1
    elif klass in _RISK_GROUPS:
        basis, activity, inflation = "risk_asset", 1, -1
    else:
        basis, activity, inflation = "no_documented_rule", 1, 1
    return {"basis": basis, "activity": activity, "inflation": inflation}


def _flip_sentiment(sentiment: str | None, sign: int) -> str | None:
    """The same surprise, read for this asset."""
    if sign >= 0 or sentiment is None:
        return sentiment
    return {"Bullish": "Bearish", "Bearish": "Bullish"}.get(sentiment, sentiment)


# Labels the Asset-Scorecard prints for FX pairs even though only the United
# States publishes them: the EURUSD print of 2026-09-17 shows these rows as the
# empty row (0 · 0 · 0 · 0, no chip) — the reference carries the slot with the
# US series name but never fills a quote-USD pair's row with a US surprise.
_FX_STANDALONE_US_ONLY = frozenset({
    "Non-Farm Payroll", "Weekly Jobless Claims", "ADP Employment Change",
    "JOLTS Job Openings", "PCE YoY",
})
# Indicators whose standalone mark reads against the raw surprise on a FX pair's
# base-region row: unemployment above forecast is a weaker base economy (the
# EURUSD print: 6.40% vs 6.30% consensus, surprise +0.10, chip Bearish). This is
# the standalone rule only — the Top-Setups matrix keeps its raw differential
# (its own 2026-09-17 print validates it), so the inversion must not leak into
# _INVERSE_INDICATORS.
_FX_STANDALONE_INVERSE = frozenset({"Unemployment Rate %", "Weekly Jobless Claims"})


def _fx_standalone_reading(asset: dict[str, Any], row: dict[str, Any]) -> tuple[int | None, dict[str, Any] | None]:
    """The Asset-Scorecard reading of a FX pair's row: the base currency's own release.

    The 2026-09-17 EURUSD print (prints/NEW prints/EURUSD.png) settled the rule:
    every macro row prints the euro-area release (GDP 0.60%/0.40%/+0.20% Sep 07,
    CPI 3.2% Sep 17, Unemployment 6.40% Bearish …) — never a US surprise and
    never a base-minus-quote differential, which is the Top-Setups matrix rule
    and stays there. The mark is the row's own surprise (unrounded, ±0.05
    deadband), inverted for the inverse indicators above; PPI (no consensus in
    the store) reads its change against the previous release; US-only labels and
    regions without the family print the empty row — 0 values, no chip — and
    cast no vote. The 2yr-yield statement keeps its sentence on every pair but
    only a USD-base pair votes with it (the USDJPY print); a quote-USD pair's
    rate row is Neutral (the EURUSD print of the same day).

    Returns (mark, display-overrides); display is None when the US row's own
    cells stand.
    """
    base, quote = _currency_legs(asset)
    label = row.get("label", "")
    if row.get("display") == "statement" and label == _VELOCITY_ROW:
        raw = {"rising": 1, "falling": -1, "flat": 0}.get(row.get("statement_direction"), 0)
        return (raw if base == "USD" else None), None
    if quote is None:
        return None, None
    if base == "USD":
        # USD-base pairs read the US release directly — the row IS the base
        # currency's own release, so its own surprise is the standalone
        # reading (the USDJPY print votes with the US NFP/claims/ADP/JOLTS/PCE
        # rows; only quote-USD pairs keep those slots empty). Display stays
        # None: the US row's own cells stand.
        inverse = -1 if label in _FX_STANDALONE_INVERSE else 1
        surprise = row.get("surprise")
        basis = surprise if surprise is not None else row.get("change_vs_previous")
        return ((_sign_mark(_sentiment(basis)) * inverse) if basis is not None else 0), None
    if label in _FX_STANDALONE_US_ONLY:
        return None, {
            "actual": 0, "forecast": 0, "surprise": 0, "previous": None,
            "unit": "", "date": "0", "standalone_empty": True,
            "status": "missing",
            "source": f"US-only release; the reference prints the empty row for {base}{quote}",
            "mark_basis_kind": None, "change_vs_previous": None,
        }
    local = (_cached_local_context(base).get("rows") or {}).get(label)
    if local is None:
        # No local store family (or the release went quiet at the source): same
        # empty row as the US-only labels — the score never borrows a US print.
        return None, {
            "actual": 0, "forecast": 0, "surprise": 0, "previous": None,
            "unit": "", "date": "0", "standalone_empty": True,
            "status": "missing",
            "source": f"no current {base} release for this row; the reference prints the empty row for {base}{quote}",
            "mark_basis_kind": None, "change_vs_previous": None,
        }
    inverse = -1 if label in _FX_STANDALONE_INVERSE else 1
    surprise = local.get("surprise")
    basis = surprise if surprise is not None else local.get("change_vs_previous")
    mark = (_sign_mark(_sentiment(basis)) * inverse) if basis is not None else 0
    display = {
        "actual": local.get("actual"), "forecast": local.get("forecast"),
        "previous": local.get("previous"),
        "surprise": surprise if surprise is not None else local.get("change_vs_previous"),
        "unit": local.get("unit") or "",
        "date": _date_label(local.get("period")),
        "period": local.get("period"),
        "status": "live", "source": local.get("source"),
        "mark_basis_kind": local.get("mark_basis_kind"),
        "standalone_empty": False,
        "change_vs_previous": local.get("change_vs_previous"),
    }
    return mark, display


def _apply_macro_direction(
    asset: dict[str, Any],
    rows: list[dict[str, Any]],
    fx_rule: str = "standalone",
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Point every row's mark in this asset's direction and mark its vote.

    Returns copied rows (the undirected rows are shared/cached across assets, so
    they must never be flipped in place) plus the direction used.

    ``fx_rule`` picks the pair rule the two reference pages print:
      * "standalone" (default — the Asset Scorecard): rows read the base
        currency's own releases, US-only labels stay the empty row (see
        `_fx_standalone_reading`).
      * "matrix" (Top Setups): base-minus-quote differentials, with the dollar
        leg answering rows the second leg is silent on — the matrix print of the
        same day (prints/NEW prints/topsetups_today.png) validates exactly that
        (EURUSD sPMI −2 = EU −1 − US +1).
    FX rows always also carry the matrix-rule mark as ``fx_card_mark`` /
    ``fx_card_sentiment`` so the Forex Scorecard's comparison cards (whose own
    prints show the differential rows) never read the standalone rule.
    """
    direction = _macro_direction(asset)
    directed: list[dict[str, Any]] = []
    base_currency, quote_currency = _currency_legs(asset)
    is_fx_pair = quote_currency is not None
    for row in rows:
        sign = direction["inflation"] if row.get("group") == "inflation" else direction["activity"]
        local_mark = None
        us_leg_basis = False
        fx_card_mark = None
        fx_card_sentiment = None
        display_overrides: dict[str, Any] | None = None
        # A currency pair is not a US asset. Where both currencies publish the
        # row, use base-minus-quote evidence. Where only the dollar leg does,
        # answer the row from that leg (its exposure sign applied) — that is how
        # the EURUSD/USDJPY prints read their NFP/claims/ADP/JOLTS/PCE rows —
        # and a cross with no dollar leg keeps the row Neutral, never a borrowed
        # US surprise (the GBPAUD print shows Neutral across its jobs card).
        if is_fx_pair:
            label = row.get("label", "")
            if row.get("display") == "statement" and label == _VELOCITY_ROW:
                raw = {"rising": 1, "falling": -1, "flat": 0}.get(row.get("statement_direction"), 0)
                rate_vote = raw if base_currency == "USD" else (-raw if quote_currency == "USD" else None)
                local_mark = None
                mark = rate_vote
                fx_card_mark = rate_vote
                us_leg_basis = rate_vote is not None
            else:
                # The matrix rule (base-minus-quote, dollar-leg fallback) always
                # runs first: the Forex Scorecard's comparison cards and the Top
                # Setups matrix print it.
                differential = _local_differential_mark(asset, label, row)
                fallback = _us_leg_fallback_mark(asset, label, row)
                fx_card_mark = differential if differential is not None else fallback
                fx_card_sentiment = _direction_word(fx_card_mark)
                if fx_rule == "matrix":
                    # Exact legacy semantics: the differential's own sign (0
                    # included) prints the chip, the dollar leg answers only
                    # when the differential is silent.
                    local_mark = differential
                    mark = differential if differential is not None else fallback
                    us_leg_basis = differential is None and mark is not None
                else:
                    # Asset Scorecard: the base currency's own release.
                    local_mark, display_overrides = _fx_standalone_reading(asset, row)
                    if local_mark is not None:
                        mark = local_mark
                    else:
                        mark = fallback
                        us_leg_basis = fallback is not None
        elif row.get("display") == "statement":
            raw = {"rising": 1, "falling": -1, "flat": 0}.get(row.get("statement_direction"))
            direct = _direction_word(raw)
            mark = _sign_mark(_flip_sentiment(direct, sign))
        else:
            direct = row.get("sentiment")
            # Inverse indicators (Jobless Claims) cast their vote the other way:
            # a rise in claims is a weaker labour market, so it prints Bearish
            # for a growth-positive asset and Bullish for a growth-negative one.
            effective_sign = sign * _indicator_sign(row.get("label"))
            mark = _sign_mark(_flip_sentiment(direct, effective_sign))
        if row.get("display") == "statement" and is_fx_pair and row.get("label") != "2 Yr Yield (21 day SMA)":
            mark = local_mark
        # The chip the table prints is the *same* reading that scores: a row
        # whose mark is asset-directed must print its asset-directed word, never
        # the raw US direction. Before this, gold's table showed "Bearish" next
        # to a +1 mark (the print shows Bullish for the same surprise) — the
        # chip and the score contradicted each other in every negative-sign
        # asset. `_direction_word(mark)` makes that disagreement impossible.
        directed.append({
            **row,
            # Standalone display overrides first (the base region's own cells),
            # so the table prints exactly the rows the reference prints.
            **(display_overrides or {}),
            "sentiment": (
                _direction_word(local_mark) if is_fx_pair and local_mark is not None
                else _direction_word(mark)
            ),
            "reference_mark": mark,
            "mark_direction": sign if not is_fx_pair else None,
            "asset_macro_basis": (
                direction["basis"] if not is_fx_pair
                else (
                    "us_leg_surprise_usd_exposure" if us_leg_basis
                    else "base_minus_quote_local_series" if (fx_rule == "matrix" and local_mark is not None)
                    else "base_region_standalone" if (local_mark is not None)
                    else "local_series_unavailable"
                )
            ),
            # Forex-Scorecard cards + Top-Setups matrix keep the differential
            # rule even on the Asset Scorecard's standalone rows (their own
            # prints show it) — carried beside, never instead of, the row vote.
            "fx_card_mark": fx_card_mark if is_fx_pair else None,
            "fx_card_sentiment": fx_card_sentiment if is_fx_pair else None,
        })
    return directed, direction


def _macro_group_verdicts(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Section chips: the group's marks, averaged over the rows that voted.

    The reference's own group formula is not documented, so the method travels in
    the payload with the number instead of being implied. A group whose rows all
    agree at the neutral mark reports Neutral, not a directional chip.
    """
    verdicts: list[dict[str, Any]] = []
    for group, label in _GROUP_LABELS:
        marks = [row["reference_mark"] for row in rows
                 if row.get("group") == group and row.get("reference_mark") is not None]
        decisive = [mark for mark in marks if mark]
        if not marks:
            verdicts.append({
                "group": group, "label": label, "mark_sum": 0, "decisive_rows": 0,
                "verdict": "No data",
                "method": "No row of this group carries a consensus surprise for this asset yet.",
            })
            continue
        verdicts.append({
            "group": group, "label": label, "mark_sum": sum(marks), "decisive_rows": len(decisive),
            "average": round(sum(marks) / len(decisive), 3) if decisive else 0.0,
            "verdict": _section_verdict(sum(marks)),
            "method": (
                "Chip = verdict of the sum of this asset's row marks (−3 or less Very Bearish … "
                "+3 or more Very Bullish), the only mapping that reproduces the section chips the "
                "print shows for ±1/±2 sections. The reference's own group formula is not documented "
                "and its two prints disagree with any single monotone rule, so the method travels "
                "with the number instead of being implied."
            ),
        })
    return verdicts


def _macro_groups(asset: dict, fx_rule: str = "standalone") -> dict[str, Any]:
    live = macro_service.macro_provider_enabled()
    if live:
        rows = _live_reference_macro_rows()
        statuses = {row["status"] for row in rows}
        status = "live" if statuses == {"live"} else "partial"
    else:
        rows = []
        for group in ("eco_growth", "jobs_market", "inflation"):
            rows.extend(_fixture_macro_group(group, asset)["rows"])
        status = "fixture"
    directed, direction = _apply_macro_direction(asset, rows, fx_rule=fx_rule)
    return {
        "status": status,
        "rows": directed,
        "groups": _macro_group_verdicts(directed),
        "direction_basis": direction["basis"],
        "macro_scope": _asset_macro_context(asset),
    }


def _sum_marks(marks: dict[str, int | None]) -> int | None:
    """Sum the readings that voted; None when none of them exists."""
    values = [value for value in marks.values() if value is not None]
    return sum(values) if values else None


# Dead zone of the "COT - Latest Change" *vote* (in percentage points). The chip
# the page prints is the sign of the weekly move — the USOIL print shows Bearish
# next to −0.03%, GOLD Bullish next to +1.04% — but a move at rounding level must
# not flip a whole section's score: USOIL's Sentiment 1 on the print is COT net
# +1 plus a weekly change that stays out of the vote. The chip and the vote are
# therefore carried separately (chip sign, vote band) and both are on screen.
_COT_CHANGE_BAND = 0.05

# FX Scorecard "Institutional Activity (COT)" card gauge. The three pair prints
# pin it to the net non-commercial share of the base currency's book with a
# dead zone and a 5-point step: EURUSD 45.15/54.85 (net −9.7) → −2, AUDUSD
# 46.9/53.1 (net −6.2) → −1, USDJPY 51.56/48.44 (net +3.1) → 0 — while the
# Asset-Scorecard card (GOLD 2, SPX 0) follows the ±20 p.p. band instead, so
# the two pages carry different (both print-verified) rules.
_FX_COT_DEAD_ZONE = 4.0
_FX_COT_STEP = 5.0


def _fx_cot_gauge(long_share: Any, short_share: Any) -> int | None:
    """FX card gauge: dead zone at ±4 p.p., then one vote per 5 p.p. (cap ±2)."""
    if long_share is None or short_share is None:
        return None
    net = float(long_share) - float(short_share)
    if abs(net) <= _FX_COT_DEAD_ZONE:
        return 0
    return max(-2, min(2, round(net / _FX_COT_STEP)))

# Neutral band of the weekly net-positioning spread (long share − short share).
# Evidence: the SPX500 print shows 41.92 / 58.08 (a 16.2 p.p. short skew) chipped
# **Neutral**, while GOLD at 89.99 / 10.01 (80.0 p.p.) chips Bullish — so the band
# sits above 16.2 and at or below 80. 20 p.p. is the tightest round value inside
# that window; every other pair print carries a far wider skew.
_COT_NET_BAND_PCT = 20.0


def _cot_net_mark(long_share: Any, short_share: Any) -> int | None:
    """Reference vote of the net positioning book, with its neutral band."""
    if long_share is None or short_share is None:
        return None
    spread = float(long_share) - float(short_share)
    if abs(spread) <= _COT_NET_BAND_PCT:
        return 0
    return 1 if spread > 0 else -1


def _cot_change_mark(change_pct: Any) -> int | None:
    """Reference vote of the weekly long-share move, with its neutral band."""
    if change_pct is None:
        return None
    try:
        value = float(change_pct)
    except (TypeError, ValueError):
        return _sign_mark(change_pct)
    if abs(value) <= _COT_CHANGE_BAND:
        return 0
    return 1 if value > 0 else -1


def _reference_marks(
    asset: dict[str, Any],
    macro: dict[str, Any],
    cot: dict[str, Any],
    crowd: dict[str, Any],
    technical: dict[str, Any],
    seasonal: dict[str, Any] | None,
) -> dict[str, Any]:
    """The reference model's four numbers, as sums of ±1 readings.

    Both prints show that arithmetic exactly: GOLD = Technical −3 · Sentiment 3 ·
    Macroeconomic 2 · EdgeFinder 2, US-DOLLAR = 3 · 2 · −1 · 4 — the EdgeFinder
    score being the sum of the three sections. Each reading is one widget on the
    page, so the score can never disagree with what is on screen.
    """
    rows = macro.get("rows", [])
    macro_marks = [row["reference_mark"] for row in rows if row.get("reference_mark") is not None]
    if not macro_marks:
        # When rows aren't materialized (e.g. hermetic tests pass group sums),
        # derive the macro score from the group marks instead.
        macro_marks = [
            entry["mark_sum"] for entry in macro.get("groups", [])
            if entry.get("mark_sum") is not None
        ]

    # Technicals: the two trend rows the page shows. The reference counts a 4H leg
    # as well; only daily bars are stored here, so that leg is declared missing
    # instead of being invented or silently folded into the daily reading.
    four_hour = _four_hour_trend(asset)
    technical_marks: dict[str, int | None] = {
        # The row the page prints, then the two legs behind it. The reference
        # scores the 4H leg as its own mark (Technical −3 on the GOLD print with
        # one Bearish row chip and one Bearish seasonality row).
        "4H / Daily Chart Trend": _sign_mark((technical or {}).get("signal")),
        "4H chart trend": _sign_mark(four_hour.get("signal")),
        # The seasonality leg is graded from the *seasonality* reading. Reading
        # trend_reading here made the row duplicate the trend (the chip printed
        # on the page and the mark that entered the score disagreed, e.g.
        # GBPAUD: chip Bearish, mark +1).
        "Seasonality Trend": _sign_mark((seasonal or {}).get("seasonality_signal")),
    }
    cot_net = _cot_net_mark(cot.get("long_share_pct"), cot.get("short_share_pct"))
    cot_change = _cot_change_mark(cot.get("change_pct"))
    # The FX Scorecard is a different printed arithmetic: its COT card gauge
    # follows the FX dead-zone rule above, and its Sentiment card is the crowd
    # vote alone (contrarian) — the print chips read "Retail sentiment" +
    # "Crowd Bias", no COT rows. Asset page keeps the 3-mark sentiment.
    is_fx_pair = _macro_scope(asset)["quote_currency"] is not None
    fx_cot_gauge = _fx_cot_gauge(cot.get("long_share_pct"), cot.get("short_share_pct")) if is_fx_pair else None
    sentiment_marks: dict[str, int | None] = {
        "COT - Net Positioning": cot_net,
        "COT - Latest Change": cot_change,
        "Crowd sentiment signal": _sign_mark(crowd.get("bias")),
    }

    technical_score = _sum_marks(technical_marks)
    # Two printed arithmetics share these primitives. Asset page sentiment:
    # COT net + COT change + crowd contrarian (the formula that reproduces
    # GOLD 3 and SPX500 0). FX page sentiment: the crowd vote alone — its
    # card rows are "Retail sentiment" + "Crowd Bias", no COT rows (USDJPY
    # print: retail 67% long → gauge −1; EURUSD mixed → 0).
    # `bias` itself is the contrarian signal (a long book reads Bearish), so
    # no negation happens anywhere: _crowd_mark, the ranking note, the FX vote
    # and the options path all already treat it that way.
    crowd_vote = _sign_mark(crowd.get("bias"))
    fx_crowd_vote = crowd_vote
    sentiment_score = _sum_marks(sentiment_marks)
    macro_score = sum(macro_marks)
    sections = {
        "Technicals": technical_score,
        "Institutional activity": fx_cot_gauge if is_fx_pair else _sum_marks({
            "COT - Net Positioning": cot_net,
            "COT - Latest Change": cot_change,
        }),
        "Economic growth": next((entry["mark_sum"] for entry in macro.get("groups", [])
                                 if entry["group"] == "eco_growth"), None),
        "Inflation": next((entry["mark_sum"] for entry in macro.get("groups", [])
                           if entry["group"] == "inflation"), None),
        "Jobs market": next((entry["mark_sum"] for entry in macro.get("groups", [])
                             if entry["group"] == "jobs_market"), None),
        "Crowd sentiment signal": fx_crowd_vote if is_fx_pair else _sign_mark(crowd.get("bias")),
    }
    # Forex Scorecard's comparison cards read the *differential* rows (its own
    # prints — EURUSD/USDJPY Sep 15 — show the base-vs-quote cells), so its three
    # macro gauges sum the fx_card marks even on the standalone Asset rows.
    fx_card_rows = [row for row in rows if row.get("fx_card_mark") is not None]
    fx_card_sections = {
        "Economic growth": sum(row["fx_card_mark"] for row in fx_card_rows if row.get("group") == "eco_growth"),
        "Inflation": sum(row["fx_card_mark"] for row in fx_card_rows if row.get("group") == "inflation"),
        "Jobs market": sum(row["fx_card_mark"] for row in fx_card_rows if row.get("group") == "jobs_market"),
    } if is_fx_pair else {}
    # FX Scorecard total: the print sums the six cards (EURUSD −3−2+0+0+1−1 =
    # −5, USDJPY −1+0−1−3−3+0 = −8) — the macro leg splits into its three
    # group sums (the comparison cards' differential marks, see
    # `fx_card_sections`), and the sentiment card is the crowd-only vote. Kept
    # beside (not instead of) the asset-page total: the compact Top Setups table
    # sums Technical + Sentiment + ECO with the three-mark sentiment, and its
    # print validates THAT arithmetic (AUDNZD 3+1+8=12).
    fx_total = None
    if is_fx_pair:
        fx_parts = [technical_score, fx_cot_gauge, fx_crowd_vote, *fx_card_sections.values()]
        fx_total = sum(score for score in fx_parts if score is not None) if any(score is not None for score in fx_parts) else None
    parts = [score for score in (technical_score, sentiment_score, macro_score) if score is not None]
    total = sum(parts) if parts else None
    missing_legs: list[str] = []
    if technical_score is not None and four_hour.get("signal") is None:
        missing_legs.append(
            f"4h_trend: {four_hour.get('source')}, so the reference's 4H leg of "
            "\"4H / Daily Chart Trend\" casts no mark"
        )
    if macro_score is None:
        missing_legs.append("macro: no row of the macro table carries a consensus surprise yet")
    return {
        "technical": technical_score,
        "sentiment": sentiment_score,
        "macro": macro_score,
        "total": total,
        "verdict": _reference_verdict(total) if total is not None else "Neutral",
        # Print-verified FX Scorecard decomposition (None when not a pair).
        "fx": {
            "cot_gauge": fx_cot_gauge, "sentiment": fx_crowd_vote, "total": fx_total,
            # The comparison cards' own (differential) section sums.
            "sections": fx_card_sections,
        } if is_fx_pair else None,
        "sections": sections,
        "fx_card_sections": fx_card_sections,
        "marks": {
            "macro_rows": {row["label"]: row.get("reference_mark") for row in rows},
            "technical": technical_marks,
            "sentiment": sentiment_marks,
        },
    "macro_scope": _asset_macro_context(asset),
        "macro_rows": {row["label"]: row.get("reference_mark") for row in rows},
        "missing_legs": missing_legs,
        "scale": [-12, 12],
    }


# Band that separates a directional vote from a neutral one, on -1..1.
_COMPONENT_BAND = 0.12


def _live_score_inputs(
    technical: dict[str, Any],
    cot: dict[str, Any],
    macro: dict[str, Any],
    crowd: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Every score input, each carrying its own value, status and source.

    Before this the split was computed from the catalog's development fixtures,
    so the ECO score could disagree with the macro tables on screen (a *fixture*
    9 next to a live group bar of +2) and the sentiment vote ignored the live
    COT. Here each component is the very reading the rest of the page shows:
    technical = the bar-derived trend, sentiment = CFTC + crowd, eco/inflation/
    jobs = the surprise marks of that macro group.
    """
    by_group: dict[str, list[dict[str, Any]]] = {}
    for row in macro["rows"]:
        by_group.setdefault(row["group"], []).append(row)

    def _group(group: str) -> dict[str, Any]:
        rows = by_group.get(group, [])
        value = _group_sentiment_norm(rows)
        return {
            "value": value,
            "status": "live" if value is not None else "missing",
            "source": f"Macro rows: {len(rows)} readings ({', '.join(sorted({r['source'] for r in rows}))})",
            "readings": len(rows),
        }

    cot_norm: float | None = None
    if cot.get("long_share_pct") is not None and cot.get("short_share_pct") is not None:
        cot_norm = max(-1.0, min(1.0, (cot["long_share_pct"] - cot["short_share_pct"]) / 100.0))
    crowd_norm: float | None = None
    if crowd.get("long_pct") is not None and crowd.get("short_pct") is not None:
        # Contrarian, matching the source's own buy/sell flag: a long crowd
        # reads bearish.
        crowd_norm = max(-1.0, min(1.0, -(crowd["long_pct"] - crowd["short_pct"]) / 100.0))

    return {
        "technical": {
            "value": technical.get("normalized_value"),
            "status": technical.get("status"),
            "source": technical.get("source"),
        },
        "cot": {"value": cot_norm, "status": cot.get("status"), "source": cot.get("source")},
        "crowd": {
            "value": crowd_norm,
            "status": crowd.get("status"),
            "source": crowd.get("source"),
        },
        "eco_growth": _group("eco_growth"),
        "inflation": _group("inflation"),
        "jobs_market": _group("jobs_market"),
    }


def _score_split(inputs: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Neutral / Bullish / Bearish split and the four component scores.

    Computed only from ``_live_score_inputs`` — readings that are on screen —
    so the component numbers and the group bars can no longer contradict each
    other. Missing inputs are excluded and named in ``coverage``; nothing is
    substituted with a fixture value.
    """
    def _mean(*keys: str) -> float | None:
        values = [inputs[key]["value"] for key in keys if inputs[key].get("value") is not None]
        return sum(values) / len(values) if values else None

    def _scaled(value: float | None) -> float | None:
        return None if value is None else round(max(-1.0, min(1.0, value)) * 12, 1)

    technical_norm = inputs["technical"].get("value")
    sentiment_norm = _mean("cot", "crowd")
    eco_norm = inputs["eco_growth"].get("value")
    total_norm = _mean("technical", "cot", "crowd", "eco_growth", "inflation", "jobs_market")

    votes = [entry["value"] for entry in inputs.values() if entry.get("value") is not None]
    neutral = sum(1 for value in votes if abs(value) <= _COMPONENT_BAND)
    bullish = sum(1 for value in votes if value > _COMPONENT_BAND)
    bearish = sum(1 for value in votes if value < -_COMPONENT_BAND)
    missing = sorted(key for key, entry in inputs.items() if entry.get("value") is None)
    total_inputs = len(inputs)
    live_inputs = total_inputs - len(missing)
    scaled = _scaled(total_norm)
    return {
        "neutral": neutral,
        "bullish": bullish,
        "bearish": bearish,
        "total": scaled,
        "technical": _scaled(technical_norm),
        "sentiment": _scaled(sentiment_norm),
        "eco": _scaled(eco_norm),
        "composite_score": None if total_norm is None else round(total_norm, 4),
        "model_version": MODEL_VERSION,
        "completeness": round(live_inputs / total_inputs, 2) if total_inputs else 0.0,
        "verdict": _verdict(scaled),
        "coverage": {"live": live_inputs, "total": total_inputs, "missing": missing, "votes": len(votes)},
        "inputs": inputs,
    }


def _cot_contract_symbol(symbol_upper: str) -> tuple[str, str | None]:
    """The CFTC report that answers this instrument's COT card, and its basis.

    A cross with no USD leg has no CFTC contract of its own, and the reference
    still prints a COT card for it: the GBPAUD page (Sep 14) reads Bearish net
    positioning and a Bearish weekly change, which is the *British Pound*
    report — base net −58,836 (short) and the long share down 12.60% that week,
    while the AUD leg was net short but improving (+3.76%). The rule is
    therefore "the base currency's own positioning": net long is Bullish for
    the pair, both reads scored ±1. It is applied only where a direct contract
    is missing, so the mappings the prints already validated (EURUSD, GBPUSD,
    AUDUSD, NZDUSD, USDJPY, USDCAD, USDCHF) are untouched.
    """
    if symbol_upper in cot_provider.CFTC_CONTRACT_MAP:
        return symbol_upper, None
    if len(symbol_upper) == 6 and symbol_upper.isalpha() and symbol_upper[:3] != "USD":
        leg = f"{symbol_upper[:3]}USD"
        if leg in cot_provider.CFTC_CONTRACT_MAP:
            return leg, (
                f"no CFTC contract exists for {symbol_upper}; the card reads the "
                f"{symbol_upper[:3]} currency report ({leg}), the base leg's own positioning"
            )
    return symbol_upper, None


def _cot_pack(symbol_upper: str) -> dict[str, Any]:
    """COT Long%/Short%/Change% card + weekly Buys/Sells divergent series.

    Long% and Short% are a *split of the non-commercial book* — they add up to
    100% exactly as the reference layout shows (88.95% / 11.05%). The share of
    open interest is a different denominator and is reported separately, never
    mixed into the split.
    """
    base = {
        "status": "fixture",
        "mapping_confirmed": True,
        "long_share_pct": None,
        "short_share_pct": None,
        "open_interest_share_pct": None,
        "net_noncommercial": None,
        "change_pct": None,
        "buys_sells": [],
        "source": "Development COT fixture",
    }
    contract_symbol, cot_basis = _cot_contract_symbol(symbol_upper)
    try:
        history = enrichment_service.get_cot_history(contract_symbol, report_count=26)
    except KeyError:
        return base
    if cot_basis:
        base["basis"] = cot_basis
        base["contract_symbol"] = contract_symbol
    reports = history.get("reports") or []
    if not reports:
        return base
    latest = reports[0]
    open_interest = latest.get("open_interest") or 0
    noncomm_long = latest.get("noncommercial_long") or 0
    noncomm_short = latest.get("noncommercial_short") or 0
    book = noncomm_long + noncomm_short
    long_share = round(noncomm_long / book * 100, 2) if book else None
    short_share = round(noncomm_short / book * 100, 2) if book else None
    open_interest_share = round(book / open_interest * 100, 2) if open_interest else None
    # Change % in the reference card is the move in the *long share* of the book
    # against the previous report — 89.99% − 88.95% = +1.04%, which the print
    # shows while the net position actually fell 3,836 contracts. The net-based
    # move is kept separately and named as such rather than passed off as the
    # card's number.
    previous_long_share = None
    if len(reports) > 1:
        previous = reports[1]
        previous_book = (previous.get("noncommercial_long") or 0) + (previous.get("noncommercial_short") or 0)
        if previous_book:
            previous_long_share = round((previous.get("noncommercial_long") or 0) / previous_book * 100, 2)
    change_pct = (
        round(long_share - previous_long_share, 2)
        if long_share is not None and previous_long_share is not None
        else None
    )
    net_change_pct = latest.get("net_change_pct")
    if net_change_pct is None and len(reports) > 1 and reports[1].get("net_noncommercial"):
        # Live CFTC reports carry the two latest net figures but not the derived
        # week-over-week percentage, so it is computed from the same source.
        net_change_pct = round(
            (latest["net_noncommercial"] - reports[1]["net_noncommercial"])
            / abs(reports[1]["net_noncommercial"]) * 100,
            2,
        )
    # CFTC publishes the Tuesday report on the following Friday, which is the date
    # the reference card shows (report 2026-09-08 → published Sep 11).
    published_at = None
    report_date = latest.get("report_date")
    if report_date:
        try:
            published_at = (datetime.strptime(report_date, "%Y-%m-%d") + timedelta(days=3)).date().isoformat()
        except ValueError:
            published_at = None
    buys_sells = [
        {
            "report_date": report["report_date"],
            "net_noncommercial": report["net_noncommercial"],
            "wow_delta": (
                reports[index + 1]["net_noncommercial"] - report["net_noncommercial"]
                if index + 1 < len(reports)
                else None
            ),
        }
        for index, report in enumerate(reports[:12])
    ]
    return {
        "status": history["status"],
        "mapping_confirmed": history.get("mapping_confirmed", True),
        "long_share_pct": long_share,
        "short_share_pct": short_share,
        "open_interest_share_pct": open_interest_share,
        "net_noncommercial": latest.get("net_noncommercial"),
        "change_pct": change_pct,
        "change_pct_note": "Change in the long share of the non-commercial book, in percentage points (the reference card's Change %).",
        "net_change_pct": net_change_pct,
        "previous_long_share_pct": previous_long_share,
        "contract": history.get("contract_name"),
        "contract_symbol": contract_symbol,
        "basis": cot_basis,
        "report_date": report_date,
        "published_at": published_at,
        "buys_sells": buys_sells,
        "source": history.get("source") or "CFTC public reports",
    }


def _options_crowd(symbol_upper: str) -> dict[str, Any] | None:
    """Crowd reading of the symbol's options book — the one that scores.

    The reference's Sentiment block scores three ±1 readings: COT net positioning,
    the COT weekly change and the crowd. The crowd reading is the option book's own
    skew, and the signal that scores is its *contrarian* reading: a put-heavy book
    (PCR at or above the High Put threshold) is a bearish crowd, so the signal is
    Bullish. GOLD's print shows exactly that — "Crowd sentiment signal: Bullish"
    over a bar that is mostly red, with Sentiment 3 = COT net +1, COT change +1,
    crowd +1 — and the SPX500 print repeats it (crowd bar mostly red → Bullish,
    Sentiment 0 = 0 − 1 + 1).

    The percentages carried here are the option book's own call/put shares (the
    "Bullish sentiment"/"Bearish sentiment" pair the page labels), not retail
    accounts. Symbols without an options mapping return None so the retail book
    can back the card instead; a missing reading is never invented.
    """
    proxy = config.OPTIONS_PROXY_MAP.get(symbol_upper)
    if proxy is None:
        return None
    try:
        from api import options_service

        payload = options_service.get_put_call_ratio(symbol_upper)
    except Exception as exc:  # noqa: BLE001 - a missing feed must not break the pack
        logger.warning("options crowd unavailable for %s: %s", symbol_upper, exc)
        return None
    # `fixture` here means no chain was collected and the page is showing the
    # stored calibration: that is a display fallback, so it does not outrank a
    # live retail reading (the retail book then backs the card instead).
    if str(payload.get("status")) == "fixture":
        return None
    zone = payload.get("current_sentiment")
    if zone not in {"bearish", "bullish", "neutral"}:
        return None
    contrarian = {"bearish": "Bullish", "bullish": "Bearish", "neutral": "Neutral"}[zone]
    thresholds = payload.get("thresholds") or {}
    ma = payload.get("latest_pcr_5d_ma")
    # The bars: the book's call share is its bullish side, the put share its bearish
    # side, so the pair reads as the page's own two labels.
    call_share = put_share = None
    series = payload.get("series") or []
    if series:
        last = series[-1]
        call = int(last.get("call_volume") or 0)
        put = int(last.get("put_volume") or 0)
        if call + put:
            call_share = round(call / (call + put) * 100, 2)
            put_share = round(100 - call_share, 2)
    return {
        "status": payload.get("status") or "live",
        "symbol": symbol_upper,
        "long_pct": call_share,
        "short_pct": put_share,
        "bias": contrarian,
        "source_signal": zone,
        "source": (
            f"{proxy} option book (put/call ratio 5d MA "
            f"{ma if ma is not None else 'n/a'}; High Put {thresholds.get('high_put_volume', 'n/a')}, "
            f"High Call {thresholds.get('high_call_volume', 'n/a')})"
        ),
        "observed_at": payload.get("retrieved_at"),
        "method_note": (
            "Crowd signal is the contrarian reading of the option book: a put-heavy "
            "book (bearish crowd) scores Bullish, a call-heavy book scores Bearish. "
            "The percentages are the book's call/put volume shares of the last session."
        ),
    }


def _crowd_sentiment(symbol_upper: str) -> dict[str, Any]:
    """Reference Crowd sentiment card: the crowd's own book and the bias it scores.

    The retail book (FXSSI Current Ratio, contrarian bias like the source's
    own buy/sell flag) comes first — it is what the reference's Sentiment
    block prints. The listed-options book backs the card for symbols with no
    retail mapping. Symbols neither source covers stay missing rather than
    borrowing another instrument's crowd.
    """
    reading = _SENTIMENT.reading_for(symbol_upper)
    if reading is not None:
        payload = reading.as_dict()
        payload["status"] = "live"
        return payload
    options_crowd = _options_crowd(symbol_upper)
    if options_crowd is not None:
        return options_crowd
    return {
        "status": "missing",
        "long_pct": None,
        "short_pct": None,
        "bias": None,
        "source": "Crowd sentiment provider has no reading for this symbol",
        "observed_at": None,
    }


# --- Technical trend reading -------------------------------------------------
# "4H / Daily Chart Trend" is the daily chart compared through a fast and a slow
# simple moving average: SMA(3) against SMA(14). Above → Bullish, below →
# Bearish, equal → Neutral. Two earlier versions of this reading were wrong in
# turn — first a hash of the symbol name (so "Bearish" gold could coexist with
# gold rising), then an EMA pair with a slope term, which is not the reference's
# rule. The current rule is stated in the payload's ``method`` string so the
# number on screen can always be reproduced from the bars.
_TREND_FAST = 3
_TREND_SLOW = 14
_TREND_MIN_BARS = _TREND_SLOW
# Dead zone on the crossover, in percent of the slow average. A spread narrower
# than this flips on the next bar (it is thinner than one typical 4H bar move),
# so it votes Neutral instead of a coin-flip Bullish/Bearish. Symmetric and
# instrument-blind on purpose: trending markets clear it by an order of
# magnitude, ties stop deciding sections by themselves. The spread itself is
# still published, so the operator sees *how tied* the tie is.
_TREND_DEADZONE_PCT = 0.1


def _crossover_verdict_with_deadzone(fast: float | None, slow: float | None) -> tuple[str | None, float]:
    """Crossover verdict with the dead zone; returns (verdict, spread_pct)."""
    spread_pct = ((fast / slow - 1) * 100) if fast is not None and slow else 0.0
    if fast is None or not slow:
        return None, round(spread_pct, 4)
    if abs(spread_pct) < _TREND_DEADZONE_PCT:
        return "Neutral", round(spread_pct, 4)
    return ("Bullish" if fast > slow else "Bearish"), round(spread_pct, 4)
_TREND_VERY = 0.5
_TREND_DIRECTIONAL = 0.15
_PROVIDER_SAMPLE_SOURCES = {"provider", "provider_cache"}
_MARKET_DATA_PROVIDER = "twelvedata"


def _sample_status(symbol: str) -> str | None:
    """Status of the daily-bars sample itself, or None when provider-backed.

    A fixture-seeded sample stays ``fixture`` no matter what the trend computed
    over it claims; provider samples defer to the trend status (same bars).
    """
    try:
        sample = history_store.daily_sample(symbol.upper(), min_rows=20)
    except Exception:  # noqa: BLE001 - unreadable sample means missing, not live
        return "missing"
    source = str((sample or {}).get("source") or "")
    if "fixture" in source:
        return "fixture"
    return None


def _price_provenance(symbol: str) -> str | None:
    """How the stored bars for a symbol were actually obtained, or None.

    A symbol the provider will not serve directly is priced through a named,
    related instrument (see api.provider_registry). The stand-in travels with
    the reading instead of being presented as the instrument itself.
    """
    mapping = mapping_for(symbol, _MARKET_DATA_PROVIDER)
    if mapping is None or not mapping.is_proxy:
        return None
    return mapping.provenance()


def _ema(values: list[float], period: int) -> float:
    multiplier = 2.0 / (period + 1)
    result = values[0]
    for value in values[1:]:
        result = value * multiplier + result * (1 - multiplier)
    return result


def _ema_series(values: list[float], period: int) -> list[float]:
    multiplier = 2.0 / (period + 1)
    series = [values[0]]
    for value in values[1:]:
        series.append(value * multiplier + series[-1] * (1 - multiplier))
    return series


def _sma(values: list[float], period: int) -> float | None:
    """Simple moving average of the last ``period`` closes, or None."""
    if len(values) < period:
        return None
    return sum(values[-period:]) / period


def _closed_bars_4h(records: list[Any], retrieved_at: datetime | None) -> list[Any]:
    """4H records whose session has fully closed (zone-independent).

    A bar covering [open, open+4h) is closed iff open+4h <= fetch time. The
    trailing (forming) session is excluded so a partial print never tips the
    SMA crossover — the vote that flipped twice in an hour on 01/10 came from
    exactly such a bar. When the fetch time is unknown, nothing is dropped.
    """
    if retrieved_at is None:
        return list(records)
    if retrieved_at.tzinfo is None:
        retrieved_at = retrieved_at.replace(tzinfo=UTC)
    kept = [r for r in records
            if getattr(r, "timestamp", None) is not None
            and r.timestamp + timedelta(hours=4) <= retrieved_at]
    return kept if kept else list(records)


def _closed_daily_rows(rows: list[tuple[datetime, Any]]) -> list[tuple[datetime, Any]]:
    """Daily (timestamp, close) rows without the still-forming current day.

    TwelveData daily bars are calendar days; a row stamped today (UTC) is
    mid-session until the day closes. Dropping it lags the daily leg by one
    session intraday but never lets a partial close vote — the reference rows
    it reproduces are printed on complete sessions.
    """
    if not rows:
        return rows
    today = datetime.now(tz=UTC).date()
    last_day = rows[-1][0].date() if getattr(rows[-1][0], "date", None) else None
    if last_day == today and len(rows) > _TREND_MIN_BARS:
        return rows[:-1]
    return rows


def _crossover_verdict(fast: float | None, slow: float | None) -> str | None:
    """Bullish when the fast SMA sits above the slow one, Bearish below.

    Deliberately binary: the reference reading is a crossover, so the verdict
    carries direction only. The distance between the two averages is reported
    separately as ``spread_pct`` — grading "how bullish" is a different claim,
    and no source for that grading exists in the reference snapshot.
    """
    if fast is None or slow is None:
        return None
    if fast > slow:
        return "Bullish"
    if fast < slow:
        return "Bearish"
    return "Neutral"


def _trend_verdict(normalized: float | None) -> str | None:
    if normalized is None:
        return None
    if normalized > _TREND_VERY:
        return "Very Bullish"
    if normalized > _TREND_DIRECTIONAL:
        return "Bullish"
    if normalized < -_TREND_VERY:
        return "Very Bearish"
    if normalized < -_TREND_DIRECTIONAL:
        return "Bearish"
    return "Neutral"


def _technical_signal(asset: dict) -> dict[str, Any]:
    """Trend reading from real daily closes: SMA(3) against SMA(14).

    The reference's "4H / Daily Chart Trend" compares the daily chart's 3- and
    14-period simple moving averages. ``normalized_value`` carries the direction
    on −1…+1 (0 when the two averages are equal) so the score model consumes the
    very same verdict the canvas displays — they can never disagree. A symbol
    with no stored bars returns a missing reading instead of a guessed verdict.
    """
    symbol = asset["symbol"].upper()
    mapping = mapping_for(symbol, _MARKET_DATA_PROVIDER)
    provenance = mapping.provenance() if mapping is not None and mapping.is_proxy else None
    sample = history_store.daily_sample(symbol, min_rows=_TREND_MIN_BARS)
    if sample is None:
        return {
            "signal": None,
            "normalized_value": None,
            "status": "missing",
            "source": "no daily bars stored for this symbol",
            "method": None,
            "proxy": provenance,
        }
    rows = _closed_daily_rows(sample["rows"])
    closes = [float(close) for _, close in rows if close is not None]
    if len(closes) < _TREND_MIN_BARS:
        return {
            "signal": None,
            "normalized_value": None,
            "status": "missing",
            "source": f"daily bars ({len(closes)} rows, need {_TREND_MIN_BARS})",
            "method": None,
            "proxy": provenance,
        }
    fast = _sma(closes, _TREND_FAST)
    slow = _sma(closes, _TREND_SLOW)
    verdict, spread_pct = _crossover_verdict_with_deadzone(fast, slow)
    normalized = 0.0
    if verdict == "Bullish":
        normalized = 1.0
    elif verdict == "Bearish":
        normalized = -1.0
    if mapping is not None and mapping.signal_inversion:
        # A bond-price proxy (TLT/SHY) falls when the yield it stands in for
        # rises: flip direction so the reading describes the yield, not the bond.
        normalized = -normalized
        spread_pct = -round(spread_pct, 4)
        verdict, _ = _crossover_verdict_with_deadzone(slow, fast)
    live = sample["source"] in _PROVIDER_SAMPLE_SOURCES
    priced_via = f" via {provenance}" if provenance else ""
    return {
        "signal": verdict,
        "normalized_value": normalized,
        "status": "live" if live else "fixture",
        "proxy": provenance,
        "source": (
            f"Daily bars ({sample['source']}){priced_via}, "
            f"SMA{_TREND_FAST} vs SMA{_TREND_SLOW} on the daily chart"
        ),
        "method": (
            f"SMA{_TREND_FAST} vs SMA{_TREND_SLOW} of the daily closes: fast above slow → Bullish, "
            f"below → Bearish, equal → Neutral. spread_pct is the distance between the two averages; "
            f"the direction is what the reference grades. This is the daily leg; the row's 4H leg is "
            f"read from the 4H bars and reported as `four_hour`."
            + (f" Priced via {provenance}." if provenance else "")
        ),
        "sma_fast": round(fast, 5) if fast is not None else None,
        "sma_slow": round(slow, 5) if slow is not None else None,
        "spread_pct": round(spread_pct, 4),
        "bars": len(closes),
        "as_of": rows[-1][0].date().isoformat(),
    }


# The reference's technical section scores three legs: its "4H / Daily Chart
# Trend" row carries the 4H leg *and* the daily leg (the same SMA rule on each
# series), and "Seasonality Trend" the third. The GOLD print's Technical score of
# −3 with a Bearish row chip and a Bearish seasonality row is only reachable with
# both the 4H and the daily leg counted, which is why the 4H series is read here.
_FOUR_HOUR_TIMEFRAME = "4H"
_FOUR_HOUR_POINTS = 90


def _four_hour_trend(asset: dict[str, Any]) -> dict[str, Any]:
    """Trend reading of the stored 4H bars: SMA(3) against SMA(14) on 4H closes.

    Cache only: a cold 4H series must not put a provider round-trip inside every
    scorecard view (the cross-asset table would pay 39 of them). The background
    warm-up and the scorecard's own first view fill the slot instead; until then
    the leg is reported missing rather than guessed.
    """
    from api import market_data_service

    symbol = asset["symbol"].upper()
    snapshot = market_data_service.cached_intraday_snapshot(symbol, _FOUR_HOUR_TIMEFRAME, _FOUR_HOUR_POINTS)
    if snapshot is None:
        return {"signal": None, "normalized_value": None, "status": "missing", "bars": 0,
                "source": f"no {_FOUR_HOUR_TIMEFRAME} bars stored for this symbol"}
    # Freshness is judged by OUR clock (retrieved_at), never by provider bar
    # labels: labels have arrived hours ahead of the fetch (zone-mislabeled
    # series), so label age would call fresh data stale and stale data fresh.
    # DATA_SPEC policy: a series goes stale after ~6x its timeframe (24h here).
    try:
        retrieved = snapshot.get("retrieved_at")
        if isinstance(retrieved, str):
            retrieved = datetime.fromisoformat(retrieved)
        if retrieved is not None and retrieved.tzinfo is None:
            retrieved = retrieved.replace(tzinfo=UTC)
        cache_age_hours = ((datetime.now(tz=UTC) - retrieved).total_seconds() / 3600) if retrieved else None
    except (TypeError, ValueError):
        cache_age_hours = None
    if cache_age_hours is not None and cache_age_hours > 24:
        return {"signal": None, "normalized_value": None, "status": "missing", "bars": 0,
                "source": f"{_FOUR_HOUR_TIMEFRAME} cache is {cache_age_hours:.0f}h old (>24h); refusing a stale vote"}
    usable = _closed_bars_4h(snapshot["records"], snapshot.get("retrieved_at"))
    closes = [float(record.close) for record in usable if record.close is not None]
    if len(closes) < _TREND_MIN_BARS:
        return {
            "signal": None, "normalized_value": None, "status": "missing", "bars": len(closes),
            "source": f"{_FOUR_HOUR_TIMEFRAME} bars ({len(closes)} rows, need {_TREND_MIN_BARS})",
        }
    fast = _sma(closes, _TREND_FAST)
    slow = _sma(closes, _TREND_SLOW)
    verdict, spread_pct = _crossover_verdict_with_deadzone(fast, slow)
    normalized = 1.0 if verdict == "Bullish" else -1.0 if verdict == "Bearish" else 0.0
    source = str(snapshot.get("source") or "")
    live = bool(source) and "fixture" not in source.lower()
    last_bar_at = usable[-1].timestamp
    return {
        "signal": verdict,
        "normalized_value": normalized,
        "status": "live" if live else "fixture",
        "bars": len(closes),
        "as_of": last_bar_at.isoformat(),
        "spread_pct": spread_pct,
        "source": (
            f"{_FOUR_HOUR_TIMEFRAME} bars ({source or 'unknown'}), SMA{_TREND_FAST} vs "
            f"SMA{_TREND_SLOW} on the {_FOUR_HOUR_TIMEFRAME} chart"
        ),
    }


def _group_sentiment_norm(rows: list[dict[str, Any]]) -> float | None:
    """Mean of the surprise sentiments of one macro group, on −1..1."""
    mapping = {"Bullish": 1.0, "Neutral": 0.0, "Bearish": -1.0}
    values = [mapping[row["sentiment"]] for row in rows if row.get("sentiment") in mapping]
    if not values:
        return None
    return sum(values) / len(values)


def _summary_verdict_rows(inputs: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Reference ordered verdict list, fed by the same live inputs as the score."""
    values = {
        "technical_signal": inputs["technical"],
        "cot_net": inputs["cot"],
        "eco_growth": inputs["eco_growth"],
        "inflation": inputs["inflation"],
        "jobs_market": inputs["jobs_market"],
        "sentiment": inputs["crowd"],
    }
    return [
        {
            "label": label,
            "value": _summary_value(values[key].get("value")),
            "normalized_value": values[key].get("value"),
            "status": values[key].get("status"),
            "source": values[key].get("source"),
            "verdict": (
                _verdict(_summary_value(values[key].get("value")))["verdict"]
                if values[key].get("value") is not None
                else None
            ),
        }
        for label, key in SUMMARY_VERDICT_ROWS
    ]


# A calendar-month average needs several years before it means anything. With
# fewer, the row reports the shortfall instead of a verdict.
_SEASONALITY_MIN_YEARS = 3
_MONTH_NAMES = {
    name: index
    for index, name in enumerate(
        ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"),
        start=1,
    )
}


def _month_index(seasonality_row: dict[str, Any] | None) -> int:
    """Month number (1-12) from the seasonality row, tolerating names or numbers."""
    if not seasonality_row:
        return datetime.now(tz=UTC).month
    raw = seasonality_row.get("month")
    if isinstance(raw, int) and 1 <= raw <= 12:
        return raw
    if isinstance(raw, str):
        text = raw.strip()
        if text.isdigit() and 1 <= int(text) <= 12:
            return int(text)
        for name, index in _MONTH_NAMES.items():
            if text.lower().startswith(name.lower()):
                return index
    return datetime.now(tz=UTC).month


def _monthly_returns(symbol: str) -> dict[int, list[float]]:
    """Percent return per calendar month, grouped by the years observed."""
    sample = history_store.daily_sample(symbol, min_rows=20)
    if sample is None:
        return {}
    closes: dict[str, list[float]] = {}
    for stamp, close in sample["rows"]:
        if close is None:
            continue
        # Formatted arithmetically: strftime is called ~800x per symbol here and
        # was measurable on the cross-asset table.
        closes.setdefault(f"{stamp.year:04d}-{stamp.month:02d}", []).append(float(close))
    grouped: dict[int, list[float]] = {}
    for month_key, values in closes.items():
        if len(values) < 2 or not values[0]:
            continue
        grouped.setdefault(int(month_key[5:7]), []).append((values[-1] / values[0] - 1) * 100)
    return grouped


def _seasonality_signal(asset: dict, technical: dict[str, Any], seasonality_row: dict[str, Any] | None) -> dict[str, Any]:
    """Reference 'Trend reading / Seasonality' rows.

    Trend reading is the technical trend computed from the daily bars.
    Seasonality averages the same symbol's return in the current calendar month
    across stored years; with fewer than ``_SEASONALITY_MIN_YEARS`` samples the
    row states the shortfall rather than inventing a bias.
    """
    symbol = asset["symbol"].upper()
    provenance = _price_provenance(symbol)
    priced_via = f" — via {provenance}" if provenance else ""
    month_index = _month_index(seasonality_row)
    grouped = _monthly_returns(symbol)
    samples = grouped.get(int(month_index), [])
    avg = round(sum(samples) / len(samples), 2) if samples else None
    if avg is None or len(samples) < _SEASONALITY_MIN_YEARS:
        seasonal_signal = None
        seasonal_norm = None
        seasonality_source = (
            f"{len(samples)} year(s) of daily bars for month {int(month_index):02d}; "
            f"{_SEASONALITY_MIN_YEARS} needed{priced_via}"
        )
    else:
        seasonal_norm = round(math.tanh(avg / 2.0), 3)  # ±2% monthly ≈ full scale
        seasonal_signal = _trend_verdict(seasonal_norm)
        seasonality_source = f"Daily bars, {len(samples)} years for month {int(month_index):02d}{priced_via}"
    # Seasonality status is its own: the sample, not the trend, decides. A live
    # trend over a fixture-backed sample must not launder the average as live.
    sample_status = _sample_status(symbol) or technical["status"]
    return {
        "trend_reading": technical["signal"],
        "trend_normalized": technical["normalized_value"],
        "trend_source": technical["source"],
        "trend_status": technical["status"],
        "seasonality_month": int(month_index),
        "seasonality_signal": seasonal_signal,
        "seasonality_avg_return_pct": avg,
        "seasonality_years": len(samples),
        "seasonality_years_required": _SEASONALITY_MIN_YEARS,
        "seasonality_normalized": seasonal_norm,
        # Two independent readings, so two independent statuses: the trend can be
        # live while the seasonality average still lacks enough years.
        "status": technical["status"],
        "seasonality_status": (
            sample_status if seasonal_signal is not None else "missing"
        ),
        "source": technical["source"],
        "seasonality_source": seasonality_source,
    }


def warm_reference_caches() -> None:
    """Prefetch the reference macro series used by the pack.

    The first scorecard of a session used to pay for every cold FRED round-trip
    inside the request (ten seconds or more before the canvas could render).
    Warming the same caches once at API start moves that cost off the request
    path; a failure here is already degraded per row by ``_fetch_series_safe``
    and must never stop the process from booting.
    """
    if not macro_service.macro_provider_enabled():
        return
    try:
        _live_reference_macro_rows()
    except Exception:  # pragma: no cover - warm-up is best effort
        pass


def get_scorecard_pack(symbol: str) -> dict:
    """Full reference-Asset-Scorecard payload for one symbol."""
    normalized = symbol.strip().upper()
    asset = next((item for item in ASSETS if item["symbol"].upper() == normalized), None)
    if asset is None:
        raise KeyError(normalized)

    overview = build_asset_overview(asset)
    # Keep the reference payload shape, but use the current approved market
    # snapshot when the live provider is configured; otherwise the quote remains
    # explicitly labeled as the rolling development fixture.
    try:
        from api import market_data_service
        # The worker owns provider collection. Requests use last-good only,
        # preserving the labeled catalog fallback when the store is empty.
        snapshot = market_data_service.cached_snapshot(normalized, "ohlcv", timeframe="1D", points=90)
        if snapshot is not None:
            overview = {**overview, "quote": market_data_service.render_quote(asset, snapshot)}
        # The reference's technical row includes a 4H leg prefilled by the worker.
    except Exception:
        # A provider failure must not make the scorecard disappear; the catalog
        # fixture is the documented fallback.
        pass
    macro = _macro_groups(asset)
    seasonality_row = _current_seasonality_row(normalized)
    cot = _cot_pack(normalized)
    technical = _technical_signal(asset)
    technical["four_hour"] = _four_hour_trend(asset)
    crowd = _crowd_sentiment(normalized)
    inputs = _live_score_inputs(technical, cot, macro, crowd)
    split = _score_split(inputs)
    seasonal = _seasonality_signal(asset, technical, seasonality_row)
    # Reference arithmetic on top of the same on-screen readings: section scores are
    # sums of ±1 marks and the EdgeFinder score is their sum (the prints' 2 and 4).
    # Coverage, provenance and the normalized composite stay as they were.
    reference = _reference_marks(asset, macro, cot, crowd, technical, seasonal)
    split.update({
        "technical": reference["technical"],
        "sentiment": reference["sentiment"],
        "eco": reference["macro"],
        "macro": reference["macro"],
        "total": reference["total"],
        "verdict": {
            "verdict": reference["verdict"],
            "verdict_index": VERDICT_LABELS.index(reference["verdict"]),
        },
        "reference_scale": tuple(reference["scale"]),
        "marks": reference["marks"],
        "missing_legs": reference["missing_legs"],
    })
    total = split["total"]
    verdict = {"verdict": reference["verdict"], "verdict_index": VERDICT_LABELS.index(reference["verdict"])}

    # The reference selector is a filter over the whole instrument universe, so
    # every catalog symbol is offered — not the four same-class neighbours an
    # earlier revision showed, which made 34 of 39 assets unreachable from the
    # page even though the API serves all of them.
    display = [asset["symbol"], *(row["symbol"] for row in ASSETS if row["symbol"] != asset["symbol"])]

    quote_observed = overview["quote"]["observed_at"]
    try:
        observed_day = datetime.fromisoformat(quote_observed.replace("Z", "+00:00")).astimezone(UTC)
        date_value = observed_day.strftime("%b %d")
    except ValueError:
        date_value = "Sep 07"

    summary_rows = _summary_verdict_rows(inputs)
    # The group chips of the reference are the summary verdicts: point each row's
    # verdict at the reference mark of its own section, so the chip on screen and
    # the number in the score split are the same reading.
    for row in summary_rows:
        score = reference["sections"].get(row["label"])
        if score is not None:
            # Section rows are chips, not gauge hits: they use the sum's own
            # scale, which is what makes the chip directional for ±1/±2.
            row["verdict"] = _section_verdict(score)
    macro["groups"] = macro.get("groups") or []
    macro_scope = _asset_macro_context(asset)
    scope_currencies = [leg["currency"] for leg in macro_scope["legs"]]
    country_value = (
        ", ".join(scope_currencies)
        if macro_scope["quote_currency"]
        else "USD, EUR, JPY"
    )

    return {
        "symbol": asset["symbol"],
        "name": asset["name"],
        "asset_class": asset["asset_class"],
        "display_symbols": display,
        "quote": overview["quote"],
        "symbol_selector": {
            "label": f"Symbol: {asset['symbol']}",
            "count": len(display),
            "symbols": display,
        },
        "date_widget": {
            "label": "Date",
            "value": date_value,
            "data_last_updated": quote_observed,
            "status": overview["quote"]["status"],
        },
        "macro_groups": macro,
        "score_split": split,
        # Reference card arithmetic, exposed so the Forex Scorecard canvas can
        # print the same small integers the reference gauges carry (−3 COT, −3
        # technical, 0 sentiment …) instead of the ±12-normalised summary value.
        # `sections` holds the six card marks (Technicals, Institutional
        # activity, Economic growth, Inflation, Jobs market, Crowd sentiment
        # signal); `fx` names the pair-only decomposition (COT gauge, crowd-only
        # sentiment, six-card total) and is null outside a currency pair.
        "reference_sections": reference["sections"],
        "reference_fx": reference["fx"],
        "cot": cot,
        "crowd_sentiment": crowd,
        "technical_signal": technical,
        "seasonality_signal": seasonal,
        "sources": {
            "macro": "FRED (series per row) + ForexFactory community calendar feed (consensus/actual)",
            "positioning": cot.get("source"),
            "crowd": crowd.get("source"),
            "trend": technical.get("source"),
            "seasonality": seasonal.get("seasonality_source"),
            "calendar_window": _CALENDAR.window(),
            "crowd_status": _SENTIMENT.status(),
        },
        "summary_verdict": {
            "rows": summary_rows,
            "scale": [-12, 12],
            "country_selector": {
                "label": "Country",
                "value": country_value,
                "count": len(scope_currencies) or 1,
            },
        },
        "total_score": {
            "total": total,
            "scale": [-12, 12],
            "verdict": verdict["verdict"],
            "verdict_index": verdict["verdict_index"],
            "verdict_labels": VERDICT_LABELS,
            "model_version": MODEL_VERSION,
        },
        "status": overview["quote"]["status"],
        "retrieved_at": fixture_now().isoformat(),        "method_note": (
            "Reference-layout scorecard. Macro rows are live FRED series or rows explicitly marked as "
            "development fixtures; rows whose series stopped publishing carry an age and a stale flag. "
            "surprise is strictly actual − forecast, so it stays empty while no consensus source is "
            "configured — the Bullish/Bearish mark is driven by change_vs_previous (the move against the "
            "previous release of the same series), which the payload names as such. Quote is Twelve Data "
            "(last good snapshot). Positioning is CFTC public reports. Score split, component scores and "
            "the summary verdict rows come from the edgefinder-v0 factor model, whose market factors are "
            "still development fixtures; crowd sentiment stays missing until an approved source exists."
        ),
    }


# --- Top Setups (pages/ … Top Setups ….html) ---------------------------------
#
# The reference canvas is one cross-asset ranking table: an "Output" block of
# three columns (Symbol, Bias, Score), then fourteen factor columns grouped as
# Technical (Trend, Seasonality), Sentiment (COT, Crowd Sentiment), Economic
# Growth & Consumer Strength, Inflation and Jobs Market. Every factor cell is a
# small integer mark on the reference's −2…+2 scale, filled solid blue for a
# positive mark, grey for zero and solid red for a negative one.
#
# Column captions and their order are taken verbatim from the canvas. Each mark
# is derived from the very reading the Asset Scorecard shows for that symbol, so
# the ranking never disagrees with the scorecard it ranks.

TOP_SETUP_GROUPS: list[tuple[str, list[tuple[str, str]]]] = [
    ("Output", [("symbol", "Symbol"), ("bias", "Bias"), ("score", "Score")]),
    ("Technical", [("trend", "Trend"), ("seasonality", "Seasonality")]),
    ("Sentiment", [("cot", "COT"), ("crowd", "Crowd Sentiment")]),
    (
        "Economic Growth & Consumer Strength",
        [("gdp", "GDP"), ("mpmi", "mPMI"), ("spmi", "sPMI"), ("retail", "Retail Sales"), ("cnsmr", "Cnsmr Conf")],
    ),
    (
        "Inflation",
        [("cpi", "CPI YoY"), ("ppi", "PPI YoY"), ("pce", "PCE YoY"), ("rates", "Interest Rates")],
    ),
    (
        "Jobs Market",
        [("nfp", "NFP"), ("urate", "Unemploy. Rate"), ("claims", "Unemploy. Claims"), ("adp", "ADP"), ("jolts", "JOLTS")],
    ),
]

# Factor column key -> the macro row label it reads. The reference captions are
# abbreviated; the labels are the scorecard payload's own.
TOP_SETUP_MACRO_LABEL = {
    "gdp": "GDP Growth QoQ",
    "mpmi": "Manufacturing PMIS",
    "spmi": "Services PMIS",
    "retail": "Retail Sales MoM",
    "cnsmr": "Consumer Confidence",
    "cpi": "CPI YoY",
    "ppi": "PPI YoY",
    "pce": "PCE YoY",
    # The reference's Interest Rates column is the 2yr-yield reading (the same row
    # whose scorecard form prints as a sentence), not the policy rate.
    "rates": "2 Yr Yield (21 day SMA)",
    "nfp": "Non-Farm Payroll",
    "urate": "Unemployment Rate %",
    "claims": "Weekly Jobless Claims",
    "adp": "ADP Employment Change",
    "jolts": "JOLTS Job Openings",
}

_VERDICT_MARK = {"Very Bullish": 2, "Bullish": 1, "Neutral": 0, "Bearish": -1, "Very Bearish": -2}

_MARK_TONE_NOTE = (
    "Mark is the reference −2…+2 scale: a reading's own 5-level verdict (Very Bullish +2 … "
    "Very Bearish −2). Blue = positive, grey = zero, red = negative, as on the reference canvas."
)


def _verdict_mark(word: str | None) -> int | None:
    """Reference mark for one reading's own verdict word; None when it has none."""
    if word is None:
        return None
    return _VERDICT_MARK.get(word)


def _mark_tone(mark: int | None) -> str:
    if mark is None:
        return "missing"
    if mark > 0:
        return "bull"
    if mark < 0:
        return "bear"
    return "neutral"


def _cot_mark(cot: dict[str, Any]) -> int | None:
    """Non-commercial book split (a 100% split, not the open-interest share)."""
    long_share = cot.get("long_share_pct")
    short_share = cot.get("short_share_pct")
    if long_share is None or short_share is None:
        return None
    net = long_share - short_share
    if net >= 60:
        return 2
    if net >= 20:
        return 1
    if net <= -60:
        return -2
    if net <= -20:
        return -1
    return 0


def _crowd_mark(crowd: dict[str, Any]) -> int | None:
    """Retail positioning mark; the payload's bias is already contrarian."""
    bias = crowd.get("bias")
    if bias not in ("Bullish", "Bearish", "Neutral"):
        return None
    spread = abs((crowd.get("long_pct") or 0) - (crowd.get("short_pct") or 0))
    magnitude = 2 if spread >= 70 else 1
    if bias == "Bullish":
        return magnitude
    if bias == "Bearish":
        return -magnitude
    return 0


def _macro_mark(row: dict[str, Any] | None) -> int | None:
    """Macro factor mark from the row's own Bullish/Bearish/Neutral sentiment.

    The payload derives that word from `mark_basis` (a real surprise when the
    release is published, otherwise the change against the previous release).
    The magnitude beyond the sign is the data-model phase: the payload does not
    carry a per-series volatility normalization yet, so the factor columns here
    print ±1 / 0 instead of inventing a ±2 band.
    """
    if row is None:
        return None
    return _verdict_mark(row.get("sentiment"))


def _top_setup_columns() -> list[dict[str, Any]]:
    columns: list[dict[str, Any]] = []
    for group, items in TOP_SETUP_GROUPS:
        for key, label in items:
            columns.append({"key": key, "label": label, "group": group})
    return columns


_TOP_SETUPS_CACHE: dict[str, dict[str, Any]] = {}
_TOP_SETUPS_TTL_SECONDS = 3600.0


def _top_setups_cache_get(key: str) -> Any | None:
    import time as _time
    entry = _TOP_SETUPS_CACHE.get(key)
    if entry is not None and entry.get("at") is not None and entry.get("payload") is not None:
        if _time.time() - float(entry["at"]) < _TOP_SETUPS_TTL_SECONDS:
            return entry["payload"]
    return None


def _top_setups_cache_set(key: str, payload: Any) -> None:
    import time as _time
    _TOP_SETUPS_CACHE[key] = {"at": _time.time(), "payload": payload}
    if len(_TOP_SETUPS_CACHE) > 24:
        oldest = min(_TOP_SETUPS_CACHE, key=lambda item: _TOP_SETUPS_CACHE[item]["at"])
        _TOP_SETUPS_CACHE.pop(oldest, None)


def _top_setups_persisted(key: str) -> Any | None:
    """The detached worker's last table, even if old, beats blocking a GET."""
    from pathlib import Path
    from data import history as _history
    try:
        import json as _json
        path = Path(_history._DAILY_DIR).parent / "top_setups.json"
        stored = _json.loads(path.read_text(encoding="utf-8"))
        if stored.get("key") == key:
            return stored["payload"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def get_top_setups(limit: int = 100, offset: int = 0, symbols: str = "", *, refresh: bool = False) -> dict[str, Any]:
    """Cross-asset Top Setups ranking, one row per catalog instrument.

    E1: 1h cache + pagination (limit/offset) + symbols filter. The detached
    worker persists the full table; if absent a request composes it once. Built from the same
    payload the Asset Scorecard renders, so a symbol's row always matches.
    """
    # E1: full-table cache key includes provider mode; pagination slices after sort.
    import time as _time
    wanted = {s.strip().upper() for s in str(symbols or "").split(",") if s.strip()} or None
    cache_key = f"live={macro_service.macro_provider_enabled()}|symbols={','.join(sorted(wanted)) if wanted else 'ALL'}"
    full = None if refresh else _top_setups_cache_get(cache_key)
    if full is None and not symbols:
        full = None if refresh else _top_setups_persisted(cache_key)
        if full is not None:
            _top_setups_cache_set(cache_key, full)
    cache_hit = full is not None
    if full is None:
        # Live mode reads the reference macro block once and shares it across rows;
        # fixture mode keeps the per-asset labeled groups the rest of the app uses.
        if macro_service.macro_provider_enabled():
            base_rows = _live_reference_macro_rows()
            shared_macro = {"status": "live", "rows": base_rows}
        else:
            shared_macro = None
        rows: list[dict[str, Any]] = []
        missing: list[dict[str, str]] = []
        universe = [a for a in ASSETS if wanted is None or str(a.get("symbol", "")).upper() in wanted]
        for asset in universe:
            try:
                if shared_macro is not None:
                    directed_rows, direction = _apply_macro_direction(asset, shared_macro["rows"], fx_rule="matrix")
                    macro = {**shared_macro, "rows": directed_rows, "direction_basis": direction["basis"], "macro_scope": _asset_macro_context(asset)}
                    by_label = {row["label"]: row for row in directed_rows}
                else:
                    macro = _macro_groups(asset)
                    by_label = {row["label"]: row for row in macro["rows"]}
                rows.append(_top_setup_row(asset, macro, by_label))
            except Exception as exc:  # noqa: BLE001 - one symbol must not break the table
                logger.warning("top setups: %s skipped: %s", asset["symbol"], exc)
                missing.append({"symbol": asset["symbol"], "reason": str(exc)})
                continue
        rows.sort(key=lambda row: -(row["score"] if row["score"] is not None else -999))
        full = {"rows": rows, "status": "live" if shared_macro is not None else "fixture",
                "cached_at": _time.time(), "universe": len(universe), "missing": missing}
        _top_setups_cache_set(cache_key, full)
    rows = full["rows"]
    page = rows[offset:offset + limit]
    return {
        "groups": [{"label": group, "span": len(items)} for group, items in TOP_SETUP_GROUPS],
        "columns": _top_setup_columns(),
        "rows": page,
        "count": len(page),
        "total": len(rows),
        "offset": offset,
        "limit": limit,
        "partial": bool(full.get("missing")),
        "missing": full.get("missing", []),
        "cached": cache_hit,
        "computed_at": datetime.fromtimestamp(full["cached_at"], timezone.utc),
        "stale": _time.time() - float(full["cached_at"]) >= _TOP_SETUPS_TTL_SECONDS,
        "catalog_count": len(ASSETS),
        "model_version": MODEL_VERSION,
        "scale": [-2, 2],
        "mark_note": _MARK_TONE_NOTE,
        "sources": {
            "Trend": "Daily bars (provider), SMA3 vs SMA14 crossover on the daily chart",
            "Seasonality": "Daily bars, current calendar month across stored years",
            "COT": "CFTC public reports",
            "Crowd Sentiment": "FXSSI retail positioning (contrarian)",
            "Macro factor columns": "FRED series + ForexFactory calendar consensus, shared by every row",
        },
        "macro_scope_note": (
            "Macro factors are asset-specific. USD-denominated instruments use the approved US release "
            "rows; FX pairs use base-minus-quote currency exposure and approved local regional series "
            "where available. Unsupported or unavailable local data remains No data and is never replaced "
            "with a US reading."
        ),
        "status": full["status"],
    }


def _top_setup_row(asset: dict, macro: dict[str, Any], macro_by_label: dict[str, Any]) -> dict[str, Any]:
    """One ranking row, from the same readings the Asset Scorecard renders.

    Built directly from the scoring primitives rather than by assembling a full
    scorecard pack per symbol: the pack recomputes the macro block per call,
    which dominated this table at 39 symbols.
    """
    symbol = asset["symbol"].upper()
    technical = _technical_signal(asset)
    seasonality = _seasonality_signal(asset, technical, _current_seasonality_row(symbol))
    cot = _cot_pack(symbol)
    crowd = _crowd_sentiment(symbol)
    # The compact reference's own arithmetic (prints/NEW prints/TOPSETUPS-compact*.png):
    # Score = Technical + Sentiment + ECO, each an integer sum of ±1 readings —
    # AUDNZD 3 + 1 + 8 = 12, EURAUD −3 −3 −6 = −12, and so on for every row.
    # Reusing the scorecard's `_reference_marks` means a ranking row and the
    # scorecard it ranks are derived from the very same primitives, so they can
    # never disagree; the previous normalized ±12 composite is gone from this table
    # because it matched neither print.
    reference = _reference_marks(asset, macro, cot, crowd, technical, seasonality)
    technical_score = reference["technical"]
    sentiment_score = reference["sentiment"]
    eco_score = reference["macro"]
    score = reference["total"]
    bias = reference["verdict"] if score is not None else None

    cells: dict[str, Any] = {}

    def put(key: str, mark: int | None, note: str) -> None:
        cells[key] = {"value": mark, "tone": _mark_tone(mark), "note": note}

    # Every cell is read from the marks `_reference_marks` just returned — the
    # very numbers the Score sums. Both prints prove that identity: JP-YEN
    # 2 −1 +1 +1 +5 = 8 and EURUSD −2 −1 −2 −1 −2 = −8, one column per score
    # input. Recomputing a cell with a second helper (the previous mix of
    # `_verdict_mark` / `_cot_mark` / `_crowd_mark` / `_top_setup_macro_mark`)
    # let a row print 0 on an inverse indicator while the score counted −1, and
    # let an FX row leave seven macro cells empty while the score counted their
    # dollar leg: the matrix and its own Score disagreed.
    tech_marks = reference["marks"]["technical"]
    sent_marks = reference["marks"]["sentiment"]
    daily_trend = tech_marks.get("4H / Daily Chart Trend")
    four_hour_trend = tech_marks.get("4H chart trend")

    put(
        "trend",
        _sum_marks({"Daily chart trend": daily_trend, "4H chart trend": four_hour_trend}),
        "Trend: "
        + " · ".join(
            f"{leg} {mark:+d}"
            for leg, mark in (("4H", four_hour_trend), ("Daily", daily_trend))
            if mark is not None
        )
        + f" — {technical.get('source') or 'no daily bars stored'}"
        + ("" if four_hour_trend is not None else "; 4H bars not stored, so that leg casts no mark"),
    )
    put(
        "seasonality",
        tech_marks.get("Seasonality Trend"),
        f"Seasonality: {seasonality.get('seasonality_signal') or 'No data'} — "
        f"{seasonality.get('seasonality_source') or 'daily bars required'}",
    )
    put(
        "cot",
        _sum_marks({
            "COT - Net Positioning": sent_marks.get("COT - Net Positioning"),
            "COT - Latest Change": sent_marks.get("COT - Latest Change"),
        }),
        f"COT {cot.get('contract') or 'no mapping'}: long {cot.get('long_share_pct')}% / "
        f"short {cot.get('short_share_pct')}% (net {sent_marks.get('COT - Net Positioning')} + "
        f"weekly change {sent_marks.get('COT - Latest Change')})",
    )
    put(
        "crowd",
        sent_marks.get("Crowd sentiment signal"),
        f"Crowd: {crowd.get('long_pct')}% long / {crowd.get('short_pct')}% short — "
        f"contrarian bias {crowd.get('bias') or 'unavailable'}",
    )

    for key, label in TOP_SETUP_MACRO_LABEL.items():
        row = macro_by_label.get(label)
        if row is None:
            put(key, None, f"{label}: no live macro reading")
            continue
        put(key, row.get("reference_mark"), _top_setup_macro_note(asset, label, row))

    return {
        "symbol": asset["symbol"],
        "name": asset["name"],
        "asset_class": asset["asset_class"],
        # Other names this instrument goes by (US30 → DOW, DJI, …), so the table's
        # own filter finds a row typed as "Dow Jones". See api/aliases.py.
        "aliases": list(asset.get("aliases", ())),
        "bias": bias,
        "score": score,
        # The three component sums the compact page breaks the Score into.
        "technical_score": technical_score,
        "sentiment_score": sentiment_score,
        "eco_score": eco_score,
        "cells": cells,
        "macro_scope": macro.get("macro_scope") or _asset_macro_context(asset),
        "status": "live" if score is not None else "missing",
    }
