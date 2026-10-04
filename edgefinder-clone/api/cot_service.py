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
    Net % Change        (net − previous net) / |previous net|, the page's sort key
    Net Position        long − short
    Open Interest       the contract's open interest
    Δ Open Interest     change in open interest against the previous week

Nothing here is a vendor number: every cell is either read from the CFTC row or
derived from two adjacent rows of the same contract. A contract the week's
report does not carry is reported as missing with its reason, never filled from
a sibling contract (the rule that earlier turned ``GOLD`` into ``XAUUSD``).
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Any

import config
from core.protocols import ProviderError
from providers.cot import (
    REFERENCE_COT_CODES,
    REFERENCE_COT_NAMES,
    CotAdapter,
    published_date,
)

logger = logging.getLogger(__name__)
UTC = timezone.utc

# The reference charts plot ~13 weeks (Jun 22 → Sep 2 on the Trends page) and
# the Data History page reaches back far enough for a monthly/quarterly view.
_TREND_WEEKS = 13
_HISTORY_WEEKS = 104

# CFTC publishes Friday ~15:30 ET for positions as of the preceding Tuesday.
_CFTC_PUBLISH_UTC = (21, 30)  # 15:30 ET ≈ 19:30/20:30 UTC; the exact hour only
#                               labels "next update", it never gates a value.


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


def _series(weeks: int = _HISTORY_WEEKS) -> dict[str, list[dict[str, Any]]]:
    """All reference contracts, newest first, cached for the TTL."""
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


def _next_update(report_date: str | None) -> dict[str, Any]:
    """When the CFTC is due to publish the next report (Friday after the week)."""
    if not report_date:
        return {"at": None, "hours_remaining": None}
    try:
        stamp = datetime.strptime(report_date[:10], "%Y-%m-%d").replace(tzinfo=UTC)
    except ValueError:
        return {"at": None, "hours_remaining": None}
    # Positions are as of Tuesday; the report lands the following Friday.
    days_ahead = (4 - stamp.weekday()) % 7  # Friday == 4
    days_ahead = days_ahead if days_ahead > 3 else days_ahead + 7
    publish = (stamp + timedelta(days=days_ahead)).replace(
        hour=_CFTC_PUBLISH_UTC[0], minute=_CFTC_PUBLISH_UTC[1], second=0, microsecond=0
    )
    remaining = round((publish - datetime.now(tz=UTC)).total_seconds() / 3600, 2)
    return {"at": publish.isoformat(), "hours_remaining": max(0.0, remaining)}


def get_cot_board() -> dict[str, Any]:
    """The Latest COT Report page: every reference contract, one row each."""
    rows = _board_rows()
    report_date = _latest_report_date(rows)
    available = sum(1 for row in rows if row["status"] == "live")
    return {
        "page": "latest-cot-report",
        "status": "live" if available == len(rows) else ("partial" if available else "missing"),
        "source": "CFTC Commitments of Traders — Legacy Futures-Only, noncommercial positions",
        "report_date": report_date,
        "last_update": report_date,
        "next_update": _next_update(report_date),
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


def _change(net_now: int | None, net_before: int | None) -> float | None:
    if net_now is None or net_before in (None, 0):
        return None
    return round((net_now - net_before) / abs(net_before) * 100, 2)


def get_cot_velocity() -> dict[str, Any]:
    """COT Velocity: weekly / monthly / quarterly change in net positioning.

    The reference draws the same 23 contracts three times — as a weekly, a
    monthly (4 weeks) and a quarterly (13 weeks) percentage change of the net
    position — and orders each panel by its own change.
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
        net = reports[0]["noncommercial_net"]
        rows.append({
            "symbol": name,
            "status": "live",
            "report_date": reports[0]["report_date"],
            "weekly_change": _change(net, reports[1]["noncommercial_net"] if len(reports) > 1 else None),
            "monthly_change": _change(net, reports[4]["noncommercial_net"] if len(reports) > 4 else None),
            "quarterly_change": _change(net, reports[13]["noncommercial_net"] if len(reports) > 13 else None),
        })
    report_date = _latest_report_date(rows)
    panels = []
    for key, label in (
        ("weekly_change", "Weekly change"),
        ("monthly_change", "Monthly change"),
        ("quarterly_change", "Quarterly change"),
    ):
        ordered = sorted(
            (row for row in rows if row.get(key) is not None),
            key=lambda row: row[key],
            reverse=True,
        )
        panels.append({
            "key": key,
            "label": label,
            "values": [{"symbol": row["symbol"], "value": row[key]} for row in ordered],
        })
    return {
        "page": "cot-velocity",
        "status": "live" if rows else "missing",
        "source": "CFTC Commitments of Traders — Legacy Futures-Only, noncommercial net",
        "report_date": report_date,
        "last_update": report_date,
        "next_update": _next_update(report_date),
        "panels": panels,
        "rows": rows,
    }


def get_cot_trends(symbols: list[str] | None = None, weeks: int = _TREND_WEEKS) -> dict[str, Any]:
    """COT Trends: Long % over time for the selected contracts.

    The reference chart title is literally "COT Trends (Long % over time)" and
    its default selection is the 7 contracts its filter carries, so the default
    here is the same set.
    """
    selected = [name for name in (symbols or []) if name in REFERENCE_COT_CODES] or list(_DEFAULT_TREND_SYMBOLS)
    weeks = max(4, min(int(weeks), _HISTORY_WEEKS))
    series = _series()
    contracts = []
    for name in selected:
        reports = series.get(REFERENCE_COT_CODES.get(name, ""), [])
        points = []
        for report in reports[:weeks]:
            long_ = report["noncommercial_long"]
            short = report["noncommercial_short"]
            total = long_ + short
            points.append({
                "date": report["report_date"],
                "long_pct": round(long_ / total * 100, 2) if total else None,
                "net": report["noncommercial_net"],
            })
        points.reverse()  # oldest → newest, the chart's x order
        contracts.append({
            "symbol": name,
            "status": "live" if points else "missing",
            "points": points,
        })
    report_date = max(
        (point["date"] for contract in contracts for point in contract["points"]),
        default=None,
    )
    return {
        "page": "cot-trends",
        "status": "live" if any(contract["points"] for contract in contracts) else "missing",
        "source": "CFTC Commitments of Traders — Legacy Futures-Only, noncommercial long share",
        "metric": "Long % over time",
        "report_date": report_date,
        "last_update": report_date,
        "next_update": _next_update(report_date),
        "available": list(REFERENCE_COT_NAMES),
        "selected": selected,
        "contracts": contracts,
    }


# The reference filter's own selection: USD, EUR, GBP, JPY, Gold, SPX, NASDAQ.
_DEFAULT_TREND_SYMBOLS: tuple[str, ...] = ("Gold", "USD", "NASDAQ", "EUR", "SPX", "JPY", "GBP")


def get_cot_history(symbol: str = "USD", weeks: int = _HISTORY_WEEKS) -> dict[str, Any]:
    """COT Data History: one contract's weekly long / short / long%% series."""
    if symbol not in REFERENCE_COT_CODES:
        raise KeyError(symbol)
    weeks = max(4, min(int(weeks), _HISTORY_WEEKS))
    series = _series()
    reports = series.get(REFERENCE_COT_CODES[symbol], [])[:weeks]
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
    # The reference header stamps "Last Update" with the publication Friday
    # (print: 2026-09-11 4:12:02 for the 2026-09-08 report), not the week date.
    last_published = points[-1]["published_date"] if points else None
    return {
        "page": "cot-history",
        "status": "live" if points else "missing",
        "source": "CFTC Commitments of Traders — Legacy Futures-Only",
        "symbol": symbol,
        "available": list(REFERENCE_COT_NAMES),
        "weeks": len(points),
        "report_date": report_date,
        "last_update": last_published or report_date,
        "next_update": _next_update(report_date),
        "points": points,
    }
