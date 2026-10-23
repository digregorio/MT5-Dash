"""COT board service — the four reference COT pages, computed from one source.

Reverse-engineered from ``pages/ … Latest COT Report / COT Data History / COT
Trends / COT Velocity ….html``. The reference pages are all views of *one*
dataset: the CFTC Commitments of Traders report, one row per futures contract
per week, with the same eleven columns on every page.

The reference's instrument set is fixed and specific (``NZD``, ``NASDAQ``,
``Gold``, ``US10T`` …) — see ``providers.cot.REFERENCE_COT_INSTRUMENTS`` for the
contract code behind each name and the verification that pins the mapping.

Column derivations (confirmed against the reference snapshot's exact values):

    Long Contracts      noncommercial long, the week's report
    Short Contracts     noncommercial short
    Δ Long Contracts    change in long against the previous week
    Δ Short Contracts   change in short against the previous week
    Long %              long / (long + short), the reference's own share
    Short %             short / (long + short)
    Net % Change        move of the long share, in p.p. (the page's sort key)
    Net Position        long − short
    Open Interest       the contract's open interest
    Δ Open Interest     change in open interest against the previous week

Net % Change is *not* the percentage move of the net contract count: the
reference print for NIKKEI (net 2,684 → 2,708) reads +10.91%, which is exactly
its long share moving 54.71% → 65.62%. The net-based figure is kept under
``net_pct_change_of_net`` so nothing is silently redefined.

Nothing here is a vendor number: every cell is either read from the CFTC row or
derived from two adjacent rows of the same contract. A contract the week's
report does not carry is reported as missing with its reason, never filled from
a sibling contract (the rule that earlier turned ``GOLD`` into ``XAUUSD``).
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from threading import Lock
from typing import Any

import config
from core.protocols import ProviderError
from providers.cot import (
    REFERENCE_COT_CODES,
    REFERENCE_COT_NAMES,
    CotAdapter,
    publication_stamp,
    published_date,
)

logger = logging.getLogger(__name__)
UTC = timezone.utc

# The reference Trends chart plots 12 weekly points (Jul 31 → Oct 16 2026) and
# the Data History chart is filtered from Apr 1 2025, which is 80 points.
_TREND_WEEKS = 12
_HISTORY_WEEKS = 104
HISTORY_START = date(2025, 4, 1)

# COT Velocity windows, in weekly reports. 1 / 4 / 11 are measured, not assumed:
# the decoded panels fit the long-share delta at those lags with a mean error of
# 0.04 / 0.16 / 0.09 p.p. (pixel resolution of the reference charts). The
# "quarterly" panel is 11 reports, not 13 — 13 misses by 2.4 p.p. on average.
WEEKLY_LAG = 1
MONTHLY_LAG = 4
QUARTERLY_LAG = 11

# The reference's own series colours, one per Trends contract
# (`docs/COT_PARITY_PLAN.md` §3). Fixed by contract, so a selection change never
# recolours the lines.
TREND_COLORS = {
    "Gold": "#ffb300",
    "USD": "#ffccbc",
    "NASDAQ": "#ffecb3",
    "JPY": "#c8e6c9",
    "EUR": "#5c6bc0",
    "SPX": "#e1bee7",
    "GBP": "#e57373",
}
TREND_LEGEND_ORDER = tuple(TREND_COLORS)

# The paragraph the reference prints above the Latest COT Report table.
BOARD_NOTE = (
    "This data comes from the commitment of traders report filed weekly by the "
    "CFTC. We specifically use the non-commercial positions found in the legacy "
    "report filed, as we believe these are the most useful to traders. The "
    "non-commercial positions include that of large trading speculators. Note: we "
    "ignore the commercial positions as they are not specifically speculating on "
    "future prices, but instead often using the markets as a hedge."
)


def _adapter() -> CotAdapter:
    return CotAdapter(retry_attempts=config.RETRY_ATTEMPTS)


class _BoardCache:
    """The board changes once a week, so a short TTL removes the network cost.

    Every board page needs the same series; without this the Latest COT Report,
    Velocity and Trends pages would each re-download 23 contracts.
    """

    def __init__(self, ttl_seconds: int = 3600) -> None:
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

    def clear(self) -> None:
        with self._lock:
            self._store.clear()


_CACHE = _BoardCache()
_BOARD_KEY = "reference-board"


def reset_cot_board_state() -> None:
    """Test hook: forget the cached board."""
    _CACHE.clear()
    _LAST_ERROR.clear()


_LAST_ERROR: dict[str, str] = {}


# One frozen board for the suite (``fixtures/cot_reference/cftc_rows.json``,
# the ``scripts/snapshot_cot_rows.py`` output — the ``fetch_series`` shape),
# the CFTC counterpart of the frozen crowd/options books: CFTC publishes weekly
# (Fridays 15:30 ET) and the fetch is keyless, so no blanked key kept the suite
# offline — the 20/10 report landed 23/10 19:30 UTC and moved the COT marks the
# AS and Top Setups pins read (D-53) between two runs. The harnesses that
# MEASURE the live feed (``scripts/audit_asset_scorecard_parity.py``) do not
# call this freeze.
_FROZEN_SERIES: dict[str, list[dict[str, Any]]] | None = None


def freeze_cot_series(snapshot: dict) -> None:
    """Make every board read serve the snapshot's rows (hermetic tests).

    ``snapshot`` is the ``cftc_rows.json`` shape (``by_code``: the Legacy
    Futures-Only rows of the reference's own report week), which is exactly
    what ``CotAdapter.fetch_series`` returns, so a frozen board and a live one
    cannot disagree on a field — only on vintage, which is the point. A test
    that drives its own series monkeypatches ``_series`` over this
    (``tests/test_cot_board.py``).
    """
    global _FROZEN_SERIES
    _FROZEN_SERIES = {
        str(code): [dict(row) for row in rows]
        for code, rows in (snapshot.get("by_code") or {}).items()
    }


def _series(weeks: int = _HISTORY_WEEKS) -> dict[str, list[dict[str, Any]]]:
    """All reference contracts, newest first, cached for the TTL."""
    if _FROZEN_SERIES is not None:
        return {code: rows[: max(1, int(weeks))] for code, rows in _FROZEN_SERIES.items()}
    cached = _CACHE.get(_BOARD_KEY)
    if cached is not None:
        return cached
    try:
        series = _adapter().fetch_series(list(REFERENCE_COT_CODES.values()), weeks=weeks)
        _LAST_ERROR.clear()
    except ProviderError as exc:
        _LAST_ERROR["reason"] = exc.code
        logger.warning("cot board fetch failed code=%s", exc.code)
        return {}
    _CACHE.set(_BOARD_KEY, series)
    return series


def _row(name: str, reports: list[dict[str, Any]]) -> dict[str, Any]:
    """One reference table row for a contract, or an explicit missing row."""
    if not reports:
        return {
            "symbol": name,
            "cftc_code": REFERENCE_COT_CODES.get(name),
            "status": "missing",
            "missing_reason": REFERENCE_COT_CODES.get(name) or "no CFTC contract mapping",
            "report_date": None,
            "published_date": None,
            "long_contracts": None,
            "short_contracts": None,
            "delta_long": None,
            "delta_short": None,
            "long_pct": None,
            "short_pct": None,
            "net_pct_change": None,
            "net_pct_change_of_net": None,
            "net_position": None,
            "open_interest": None,
            "delta_open_interest": None,
        }
    latest = reports[0]
    previous = reports[1] if len(reports) > 1 else None
    long_ = latest["noncommercial_long"]
    short = latest["noncommercial_short"]
    total = long_ + short
    net = long_ - short
    previous_net = previous["noncommercial_net"] if previous else None
    # Net % Change in the reference is the move in the *long share* of the
    # non-commercial book, in percentage points — not the % move of the net.
    # Verified on the COT Data History print: AUD long% 43.68 vs 42.64 → row
    # shows +1.04%; NZD long% 56.78 vs 36.90 → +19.87%. The net-based figure is
    # kept under its own name so nothing is silently redefined.
    previous_total = (previous["noncommercial_long"] + previous["noncommercial_short"]) if previous else 0
    long_share = round(long_ / total * 100, 2) if total else None
    previous_long_share = (
        round(previous["noncommercial_long"] / previous_total * 100, 2) if previous_total else None
    )
    return {
        "symbol": name,
        "cftc_code": latest.get("cftc_code") or REFERENCE_COT_CODES.get(name),
        "contract": latest["contract"],
        "status": "live",
        "missing_reason": None,
        "report_date": latest["report_date"],
        "published_date": published_date(latest["report_date"]),
        "long_contracts": long_,
        "short_contracts": short,
        "delta_long": long_ - previous["noncommercial_long"] if previous else None,
        "delta_short": short - previous["noncommercial_short"] if previous else None,
        "long_pct": long_share,
        "short_pct": round(short / total * 100, 2) if total else None,
        "net_pct_change": (
            round(long_ / total * 100 - previous["noncommercial_long"] / previous_total * 100, 2)
            if long_share is not None and previous_long_share is not None
            else None
        ),
        "net_pct_change_of_net": (
            round((net - previous_net) / abs(previous_net) * 100, 2)
            if previous_net not in (None, 0)
            else None
        ),
        "net_position": net,
        "open_interest": latest["open_interest"],
        "delta_open_interest": (
            latest["open_interest"] - previous["open_interest"] if previous else None
        ),
    }


def _board_rows() -> list[dict[str, Any]]:
    series = _series()
    rows = [_row(name, series.get(REFERENCE_COT_CODES.get(name, ""), [])) for name in REFERENCE_COT_NAMES]
    # The reference sorts by Net % Change, descending; contracts without a
    # previous week to compare against are listed last instead of at zero.
    rows.sort(
        key=lambda row: (row["net_pct_change"] is not None, row["net_pct_change"] or 0.0),
        reverse=True,
    )
    return rows


def _latest_report_date(rows: list[dict[str, Any]]) -> str | None:
    dates = [row["report_date"] for row in rows if row.get("report_date")]
    return max(dates) if dates else None


def _publication_instant(report_date: str | None) -> datetime | None:
    """The reference's data stamp: publication Friday at 16:10:31 ET."""
    stamp = publication_stamp(published_date(report_date) if report_date else None)
    if not stamp:
        return None
    return datetime.fromisoformat(stamp)


def _next_update(report_date: str | None) -> dict[str, Any]:
    """Countdown to the following week's publication stamp.

    The reference pairs "Last Update 2026-10-16 4:10:31" with "Next update
    64:30:46" on a page captured 2026-10-21 05:40 UTC: 2026-10-23 20:10 UTC is
    exactly seven days after the stamp, so the countdown targets the same
    16:10 ET instant one week later.
    """
    published = _publication_instant(report_date)
    if published is None:
        return {"at": None, "hours_remaining": None}
    publish = published + timedelta(days=7)
    remaining = round((publish - datetime.now(tz=UTC)).total_seconds() / 3600, 2)
    return {
        "at": publish.isoformat(),
        "hours_remaining": max(0.0, remaining),
        "last_update": published.isoformat(),
    }


def _board_chart(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The reference's Long/Short chart, ordered by Long % ascending.

    The board table is sorted by Net % Change; the chart above it is ordered by
    the long share instead (GBP 22.62% first, Gold 86.76% last on the snapshot),
    so the two orderings are computed separately rather than one reusing the
    other's row order.

    The chart is a **100 % stacked** bar per contract, not a grouped absolute
    chart: every bar is exactly 356 px tall (the plot height) and the blue long
    block is ``long_pct`` percent of it. US10T is the tallest *short* block, not
    the tallest bar — there is no contract-count axis to scale.
    """
    ordered = sorted(
        (row for row in rows if row["long_contracts"] is not None),
        key=lambda row: row["long_pct"] if row["long_pct"] is not None else 0.0,
    )
    return {
        "series": [
            {"key": "long_contracts", "label": "Long", "color": "#3f48cc"},
            {"key": "short_contracts", "label": "Short", "color": "#ee6262"},
        ],
        "rows": [
            {"symbol": row["symbol"], "long": row["long_contracts"], "short": row["short_contracts"],
             "long_pct": row["long_pct"], "short_pct": row["short_pct"]}
            for row in ordered
        ],
    }


def _axis_ceiling(value: float, step: int = 10_000) -> int:
    """Round a contract count up to the next axis step (60K for a 52K book)."""
    if not value or value <= 0:
        return step
    return int(-(-value // step) * step)


def get_cot_board() -> dict[str, Any]:
    """The Latest COT Report page: every reference contract, one row each."""
    rows = _board_rows()
    report_date = _latest_report_date(rows)
    available = sum(1 for row in rows if row["status"] == "live")
    stamps = _next_update(report_date)
    return {
        "page": "latest-cot-report",
        "status": "live" if available == len(rows) else ("partial" if available else "missing"),
        "source": "CFTC Commitments of Traders — Legacy Futures-Only, noncommercial positions",
        "title": "Latest COT Report (Non-Commercial)",
        "note": BOARD_NOTE,
        "report_date": report_date,
        "last_update": stamps["last_update"],
        "next_update": stamps,
        "chart": _board_chart(rows),
        "columns": [
            {"key": "symbol", "label": "Symbol", "align": "center", "tone": "sign-net-pct"},
            {"key": "long_contracts", "label": "Long Contracts", "align": "center", "tone": "blue-relative", "scale_max": "column"},
            {"key": "short_contracts", "label": "Short Contracts", "align": "center", "tone": "red-relative", "scale_max": "column"},
            {"key": "delta_long", "label": "Δ Long Contracts", "align": "center", "tone": "blue-minmax", "scale_max": "column"},
            {"key": "delta_short", "label": "Δ Short Contracts", "align": "center", "tone": "red-minmax", "scale_max": "column"},
            {"key": "long_pct", "label": "Long %", "align": "center", "tone": "blue-relative", "scale_max": "column", "unit": "%"},
            {"key": "short_pct", "label": "Short %", "align": "center", "tone": "red-relative", "scale_max": "column", "unit": "%"},
            {"key": "net_pct_change", "label": "Net % Change", "align": "center", "tone": "sign-pct5", "unit": "%"},
            {"key": "net_position", "label": "Net Position", "align": "center", "tone": "sign-solid"},
            {"key": "open_interest", "label": "Open Interest", "align": "center", "tone": "blue-absolute", "scale_max": 1000000},
            {"key": "delta_open_interest", "label": "Δ Open Interest", "align": "center", "tone": "blue-absolute", "scale_max": 100000},
        ],
        "rows": rows,
        "coverage": {
            "contracts": len(rows),
            "live": available,
            "missing": len(rows) - available,
            "reason": _LAST_ERROR.get("reason"),
        },
    }


def _long_share(reports: list[dict[str, Any]], lag: int) -> float | None:
    """Long share of the non-commercial book, ``lag`` reports back."""
    if len(reports) <= lag:
        return None
    report = reports[lag]
    total = report["noncommercial_long"] + report["noncommercial_short"]
    return report["noncommercial_long"] / total * 100 if total else None


def _share_change(reports: list[dict[str, Any]], lag: int) -> float | None:
    """Move of the long share over ``lag`` reports, in percentage points.

    This is the panel's metric, measured from the reference SVGs: the weekly
    panel's NIKKEI bar is 10.91% and the monthly/quarterly panels fit lags 4 and
    11 at pixel resolution. The net-contract percentage move is a different,
    much larger number (NIKKEI +232.69%) and is not what the page plots.
    """
    now = _long_share(reports, 0)
    before = _long_share(reports, lag)
    if now is None or before is None:
        return None
    return round(now - before, 2)


def nice_ticks(minimum: float, maximum: float, target: int = 5) -> list[float]:
    """Axis ticks in the reference's style (``-10%, -5%, 0%, 5%, 10%, 15%``).

    Looker picks a 1/2/5×10^k step that covers the data in ~5 intervals and
    then snaps the ends outwards, which is what the three velocity panels show:
    weekly −10…15 step 5, monthly −40…10 step 10, quarterly −20…30 step 10.
    """
    span = max(float(maximum) - float(minimum), 1e-9)
    raw = span / max(1, target)
    magnitude = 10 ** int(_floor_log10(raw))
    step = next(mult * magnitude for mult in (1, 2, 5, 10) if mult * magnitude >= raw)
    start = step * int(minimum // step)
    end = step * int(-(-maximum // step))
    if end <= start:
        end = start + step
    count = int(round((end - start) / step))
    return [round(start + step * index, 4) for index in range(count + 1)]


def _floor_log10(value: float) -> float:
    import math

    return math.floor(math.log10(value)) if value > 0 else 0


def get_cot_velocity() -> dict[str, Any]:
    """COT Velocity: weekly / monthly (4 reports) / quarterly (11 reports).

    The reference draws the same 23 contracts three times as the movement of the
    long share of the book, in percentage points, and orders each panel by its
    own change. Each panel is a single colour — `#ef6261` weekly, `#bdbdbd`
    monthly, `#669df6` quarterly — with the symbol on the horizontal axis of a
    horizontal bar chart, so the panel carries its colour and axis.
    """
    series = _series()
    rows: list[dict[str, Any]] = []
    for name in REFERENCE_COT_NAMES:
        reports = series.get(REFERENCE_COT_CODES.get(name, ""), [])
        if not reports:
            rows.append({
                "symbol": name, "status": "missing",
                "weekly_change": None, "monthly_change": None, "quarterly_change": None,
            })
            continue
        rows.append({
            "symbol": name,
            "status": "live",
            "report_date": reports[0]["report_date"],
            "weekly_change": _share_change(reports, WEEKLY_LAG),
            "monthly_change": _share_change(reports, MONTHLY_LAG),
            "quarterly_change": _share_change(reports, QUARTERLY_LAG),
        })
    report_date = _latest_report_date(rows)
    stamps = _next_update(report_date)
    panels = []
    for key, label, color in (
        ("weekly_change", "Weekly change", "#ef6261"),
        ("monthly_change", "Monthly change", "#bdbdbd"),
        ("quarterly_change", "Quarterly change", "#669df6"),
    ):
        ordered = sorted(
            (row for row in rows if row.get(key) is not None),
            key=lambda row: row[key],
            reverse=True,
        )
        values = [row[key] for row in ordered]
        panels.append({
            "key": key,
            "label": label,
            "color": color,
            "unit": "p.p.",
            "ticks": nice_ticks(min(values), max(values)) if values else [],
            "values": [{"symbol": row["symbol"], "value": row[key]} for row in ordered],
        })
    return {
        "page": "cot-velocity",
        "status": "live" if rows else "missing",
        "source": "CFTC Commitments of Traders — Legacy Futures-Only, noncommercial long share",
        "title": "COT Velocity",
        "report_date": report_date,
        "last_update": stamps["last_update"],
        "next_update": stamps,
        "panels": panels,
        "rows": rows,
    }


def get_cot_trends(symbols: list[str] | None = None, weeks: int = _TREND_WEEKS) -> dict[str, Any]:
    """COT Trends: Long % over time for the selected contracts.

    The reference chart title is literally "COT Trends (Long % over time)"; it
    plots 12 weekly points (31/07 → 16/10 on the snapshot) for the 7 contracts
    its filter carries. The legend order is the chart's series order (Gold, USD,
    NASDAQ, JPY, EUR, SPX, GBP), which is *not* the order the filter lists them
    in — so the series order is fixed here instead of following the selection.
    """
    selected = [name for name in (symbols or []) if name in REFERENCE_COT_CODES] or list(_DEFAULT_TREND_SYMBOLS)
    weeks = max(4, min(int(weeks), _HISTORY_WEEKS))
    series = _series()
    order = [name for name in TREND_LEGEND_ORDER if name in selected]
    order += [name for name in selected if name not in order]
    contracts = []
    for name in order:
        reports = series.get(REFERENCE_COT_CODES.get(name, ""), [])
        points = []
        for report in reports[:weeks]:
            long_ = report["noncommercial_long"]
            short = report["noncommercial_short"]
            total = long_ + short
            points.append({
                "date": report["report_date"],
                "published_date": published_date(report["report_date"]),
                "long_pct": round(long_ / total * 100, 2) if total else None,
                "net": report["noncommercial_net"],
            })
        points.reverse()  # oldest → newest, the chart's x order
        contracts.append({
            "symbol": name,
            "status": "live" if points else "missing",
            "color": TREND_COLORS.get(name),
            "points": points,
        })
    report_date = max(
        (point["date"] for contract in contracts for point in contract["points"]),
        default=None,
    )
    stamps = _next_update(report_date)
    return {
        "page": "cot-trends",
        "status": "live" if any(contract["points"] for contract in contracts) else "missing",
        "source": "CFTC Commitments of Traders — Legacy Futures-Only, noncommercial long share",
        "title": "COT Trends (Long % over time)",
        "metric": "Long % over time",
        "weeks": weeks,
        "report_date": report_date,
        "last_update": stamps["last_update"],
        "next_update": stamps,
        "available": list(REFERENCE_COT_NAMES),
        "selected": selected,
        "contracts": contracts,
    }


# The reference filter's own selection: USD, EUR, GBP, JPY, Gold, SPX, NASDAQ.
_DEFAULT_TREND_SYMBOLS: tuple[str, ...] = ("Gold", "USD", "NASDAQ", "EUR", "SPX", "JPY", "GBP")


def get_cot_history(symbol: str = "USD", weeks: int = _HISTORY_WEEKS) -> dict[str, Any]:
    """COT Data History: one contract's weekly long / short / long%% series.

    The reference page filters its chart from **Apr 1, 2025** (the capture plots
    4/4/25 → 10/16/26, 80 weekly points), so the clone starts at the first
    publication on or after that date instead of returning a flat 2-year tail.
    The table below the chart shows the same rows, newest first.
    """
    if symbol not in REFERENCE_COT_CODES:
        raise KeyError(symbol)
    weeks = max(4, min(int(weeks), _HISTORY_WEEKS))
    series = _series()
    reports = [
        report for report in series.get(REFERENCE_COT_CODES[symbol], [])
        if (published_date(report["report_date"]) or report["report_date"]) >= HISTORY_START.isoformat()
    ][:weeks]
    points = []
    for report in reversed(reports):  # oldest → newest
        long_ = report["noncommercial_long"]
        short = report["noncommercial_short"]
        total = long_ + short
        points.append({
            "date": report["report_date"],
            "published_date": published_date(report["report_date"]),
            "long_contracts": long_,
            "short_contracts": short,
            "delta_long": None,
            "delta_short": None,
            "long_pct": round(long_ / total * 100, 2) if total else None,
            "short_pct": round(short / total * 100, 2) if total else None,
            "net_change": None,
            "open_interest": report["open_interest"],
            "net_position": report["noncommercial_net"],
        })
    # Week-over-week deltas are computed oldest → newest so every row carries
    # its own Δ Long / Δ Short / Net Change % (long-share p.p.), the reference
    # table's three derived columns.
    for index, point in enumerate(points):
        if index == 0:
            continue
        before = points[index - 1]
        point["delta_long"] = point["long_contracts"] - before["long_contracts"]
        point["delta_short"] = point["short_contracts"] - before["short_contracts"]
        if point["long_pct"] is not None and before["long_pct"] is not None:
            # Rounded once from the unrounded shares, like the reference (NZD
            # 26,110/45,988 − 11,300/30,621 = 19.87, not 56.78−36.90 = 19.88).
            total_before = before["long_contracts"] + before["short_contracts"]
            point["net_change"] = round(
                point["long_contracts"] / (point["long_contracts"] + point["short_contracts"]) * 100
                - before["long_contracts"] / total_before * 100,
                2,
            )
    report_date = points[-1]["date"] if points else None
    # The reference header stamps "Last Update" with the publication Friday at
    # 16:10:31 ET (print: 2026-10-16 4:10:31 for the 2026-10-13 report).
    stamps = _next_update(report_date)
    peak = max((point["long_contracts"] + point["short_contracts"]) for point in points) if points else 0
    return {
        "page": "cot-history",
        "status": "live" if points else "missing",
        "source": "CFTC Commitments of Traders — Legacy Futures-Only",
        "title": "COT Data History",
        "symbol": symbol,
        "available": list(REFERENCE_COT_NAMES),
        "weeks": len(points),
        "window": {
            "start": points[0]["published_date"] if points else None,
            "end": points[-1]["published_date"] if points else None,
            "filter_start": HISTORY_START.isoformat(),
            "filter_end": "2026-12-31",
        },
        "chart": {
            "axis_max_contracts": _axis_ceiling(peak),
            "share_axis": [0, 25, 50, 75, 100],
            "series": [
                {"key": "long_contracts", "label": "Long Positions", "color": "#3f48cc"},
                {"key": "short_contracts", "label": "Short Positions", "color": "#ee6262"},
                {"key": "long_pct", "label": "Long %", "color": "#ffff00"},
            ],
        },
        "report_date": report_date,
        "last_update": stamps["last_update"],
        "next_update": stamps,
        "points": points,
    }
