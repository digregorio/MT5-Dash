"""Seasonality Scanners pages (captured 21/10/2026).

Two Looker reports sit under the reference's ``Seasonality Scanners`` group:

* **Monthly Seasonality** — a 12-row table (``This year`` / ``10 Year Avg`` /
  ``Last five years``) for the selected symbol, plus the 52-week curve;
* **Annual Seasonality** — titled "Full Year Seasonality"; it prints no annual
  aggregate, only the full-year weekly curves (week-over-week and cumulative).

Both pages print their numbers: the table cells are DOM text and each chart
carries an accessibility ``<table>``.  ``scripts/extract_seasonality_reference.py``
freezes those values; this module serves them unchanged and adds a live overlay
computed from the stored daily bars for the same symbol.  The overlay is
additive: the captured number is never replaced, and a difference is reported as
``match`` / ``differs`` / ``missing`` per row.

The reference's own averages are computed by Looker over completed calendar
years (2016–2025 at capture); the overlay uses the same frame over the stored
daily bars.  The printed name is resolved through the alias table first
(``SPX500`` is stored as ``US500``), and when the resolved symbol has no sample
the overlay says so instead of substituting another asset.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import config
from api import aliases
from api.provider_registry import mapping_for
from data import history as history_store

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "seasonality_reference"

PAGES = (
    ("monthly-seasonality", "Monthly Seasonality"),
    ("annual-seasonality", "Annual Seasonality"),
)

# The reference averages whole completed years: its "10 Year Avg" covers
# 2016–2025 and "Last five years" covers 2021–2025, while "This year" is the
# in-progress 2026 column.  The overlay uses the same frame — the ten completed
# years before the capture — so the numbers answer the same question.
SPAN_YEARS = 10
# Ten years of daily bars is what the reference's "10 Year Avg" needs; below
# that the computed average is not the same statistic, so it is not compared.
MIN_YEARS = 3
TOLERANCE = 0.005  # the print rounds to two decimals; half a unit is a match

NOT_REPRODUCED = (
    "The Looker charts are not redrawn to scale: the monthly bars and the weekly "
    "dual-axis line are presented as the printed value tables plus a lightweight "
    "chart built from those same printed values.",
    "The YTD price path is the 2026 path only (43 printed closes); it is capture, "
    "not a live series, so no comparison is attempted for it.",
)

MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)


def _load(slug: str) -> dict[str, Any]:
    path = FIXTURES / f"{slug}.json"
    if not path.exists():
        raise KeyError(slug)
    return json.loads(path.read_text(encoding="utf-8"))


def _slugs() -> list[str]:
    return [slug for slug, _ in PAGES]


def _title(slug: str) -> str:
    return next(title for key, title in PAGES if key == slug)


# --- live overlay ---------------------------------------------------------------


def _missing(symbol: str, reason: str) -> dict[str, Any]:
    return {"symbol": symbol, "status": "missing", "source": None, "reason": reason}


def _window(last_year: int, span: int = SPAN_YEARS) -> dict[str, int]:
    return {"start": last_year - span + 1, "end": last_year, "years": span}


def _store_summary(symbol: str, sample: dict[str, Any]) -> dict[str, Any]:
    """The bars the overlay actually read, so "no sample" is never guessed."""
    rows = sample["rows"]
    return {
        "symbol": symbol,
        "source": sample.get("source"),
        "bars": len(rows),
        "first": rows[0][0].date().isoformat(),
        "last": rows[-1][0].date().isoformat(),
    }


def _last_completed_year(sample: dict[str, Any]) -> int:
    """The last year whose December close is on disk, so its returns are final."""
    last = sample["rows"][-1][0]
    return last.year if last.month == 12 else last.year - 1


def resolve_symbol(printed: str) -> dict[str, Any]:
    """Resolve the printed name to the symbol the store actually uses.

    The reference prints "SPX500"; the store keeps the same market under its
    catalogue symbol (US500), and the alias table is what knows that. Passing
    the printed string straight to ``daily_sample`` is what made the first
    overlay report a missing sample for a series that was on disk.
    """
    canonical = printed.strip().upper()
    resolved = aliases.resolve(canonical) or canonical
    mapping = mapping_for(resolved, config.MARKET_DATA_PROVIDER)
    return {
        "printed_symbol": canonical,
        "symbol": resolved,
        "alias_of": canonical if resolved != canonical else None,
        "provenance": mapping.provenance() if mapping else resolved,
        "is_proxy": bool(mapping and mapping.is_proxy),
    }


def monthly_from_sample(symbol: str, last_year: int | None = None,
                       span: int = SPAN_YEARS) -> dict[str, Any]:
    """Average month-over-month return per calendar month from stored daily bars.

    A month's return is ``last close of month / last close of previous month - 1``
    (the reference's monthly seasonality); months whose predecessor is absent are
    dropped rather than bridged across a gap.  Only the ``span`` completed years
    ending at ``last_year`` (default: the last complete year in the sample) enter
    the average — the reference prints the same frame, not every bar on disk.
    """
    sample = history_store.daily_sample(symbol, min_rows=60)
    if not sample:
        return _missing(symbol, f"no stored daily sample for {symbol}")
    last_year = _last_completed_year(sample) if last_year is None else last_year
    window = _window(last_year, span)
    observed = sorted({(timestamp.year, timestamp.month) for timestamp, _ in sample["rows"]})
    # One canonical month-over-month implementation (`data.history.monthly_returns`),
    # shared with the seasonality report and the scorecard row: the same month
    # must not print two averages.
    buckets: dict[int, list[float]] = {month: [] for month in range(1, 13)}
    for (year, month), value in history_store.monthly_returns(sample["rows"]).items():
        if window["start"] <= year <= window["end"]:
            buckets[month].append(value)
    rows = []
    for month in range(1, 13):
        values = buckets[month]
        rows.append({
            "month": MONTHS[month - 1],
            "avg_pct": round(sum(values) / len(values), 2) if values else None,
            "samples": len(values),
        })
    years = len({year for year, _ in observed if window["start"] <= year <= window["end"]})
    if years < MIN_YEARS:
        return {
            "symbol": symbol, "status": "missing", "source": sample.get("source"),
            "reason": f"only {years} year(s) of stored daily bars for {symbol} inside "
                      f"{window['start']}–{window['end']}; "
                      f"{MIN_YEARS} are needed for a monthly average",
            "window": window, "store": _store_summary(symbol, sample), "rows": rows,
        }
    return {"symbol": symbol, "status": "live", "source": sample.get("source"),
            "years": years, "window": window, "store": _store_summary(symbol, sample),
            "rows": rows}


def weekly_from_sample(symbol: str, last_year: int | None = None,
                       span: int = SPAN_YEARS) -> dict[str, Any]:
    """Average week-over-week return per ISO week number from stored daily bars."""
    sample = history_store.daily_sample(symbol, min_rows=60)
    if not sample:
        return _missing(symbol, f"no stored daily sample for {symbol}")
    last_year = _last_completed_year(sample) if last_year is None else last_year
    window = _window(last_year, span)
    closes: dict[tuple[int, int], float] = {}
    for timestamp, close in sample["rows"]:
        iso = timestamp.isocalendar()
        closes[(iso[0], iso[1])] = float(close)
    ordered = sorted(closes)
    buckets: dict[int, list[float]] = {week: [] for week in range(1, 53)}
    for previous, current in zip(ordered, ordered[1:]):
        gap = (current[0] - previous[0]) * 52 + (current[1] - previous[1])
        if gap == 1 and current[1] <= 52 and window["start"] <= current[0] <= window["end"]:
            buckets[current[1]].append((closes[current] / closes[previous] - 1) * 100)
    rows = []
    cumulative = 0.0
    for week in range(1, 53):
        values = buckets[week]
        change = round(sum(values) / len(values), 2) if values else None
        if change is not None:
            cumulative += change
        rows.append({
            "week": week,
            "change_pct": change,
            "cumulative_pct": round(cumulative, 2) if change is not None else None,
            "samples": len(values),
        })
    years = len({year for year, _ in ordered if window["start"] <= year <= window["end"]})
    if years < MIN_YEARS:
        return {
            "symbol": symbol, "status": "missing", "source": sample.get("source"),
            "reason": f"only {years} year(s) of stored daily bars for {symbol} inside "
                      f"{window['start']}–{window['end']}; "
                      f"{MIN_YEARS} are needed for a weekly average",
            "window": window, "store": _store_summary(symbol, sample), "rows": rows,
        }
    return {"symbol": symbol, "status": "live", "source": sample.get("source"),
            "years": years, "window": window, "store": _store_summary(symbol, sample),
            "rows": rows}


def _compare(captured: float | None, live: float | None) -> str:
    if captured is None:
        return "printed-null"
    if live is None:
        return "missing"
    return "match" if abs(captured - live) <= TOLERANCE else "differs"


def _reconcile(rows: list[dict[str, Any]]) -> dict[str, Any]:
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return {"counts": counts, "differences": [row for row in rows if row["status"] == "differs"]}


def _expected(slug: str) -> str:
    return ("The captured table is the reference; the overlay recomputes the same "
            "statistic from stored daily bars for the same symbol."
            if slug == "monthly-seasonality" else
            "The captured 52-week curves are the reference; the overlay recomputes "
            "the weekly average from stored daily bars for the same symbol.")


def _store_note(resolved: dict[str, Any], live: dict[str, Any]) -> str:
    """Name the bars behind the overlay, or the exact reason there are none."""
    store = live.get("store")
    window = live.get("window")
    if not store:
        return f"Store: {live.get('reason')}."
    note = (f"Store: {store['symbol']}"
            + (f" (printed as {resolved['alias_of']})" if resolved.get("alias_of") else "")
            + (f" · proxy: {resolved['provenance']}" if resolved.get("is_proxy") else "")
            + f" · {store['bars']} daily bars · {store['first']} → {store['last']}")
    if window:
        note += (f" · window {window['start']}–{window['end']} "
                 f"({window['years']} completed years; {live.get('years')} usable)")
    return note + "."


def get_page(slug: str) -> dict[str, Any]:
    fixture = _load(slug)
    printed = (fixture.get("asset") or {}).get("value") or ""
    resolved = resolve_symbol(printed) if printed else {
        "printed_symbol": "", "symbol": "", "alias_of": None,
        "provenance": "", "is_proxy": False,
    }
    symbol = resolved["symbol"]
    # The reference's averages stop at the last completed year; "This year" is
    # the in-progress column, which is why it is not part of the average.
    last_year = datetime.fromisoformat(fixture["captured_at"]).year - 1
    monthly = (monthly_from_sample(symbol, last_year=last_year) if symbol
               else _missing("", "no printed symbol"))
    weekly = (weekly_from_sample(symbol, last_year=last_year) if symbol
              else _missing("", "no printed symbol"))
    if symbol and monthly["status"] == "missing" and resolved["alias_of"]:
        monthly["reason"] = (f"no stored daily sample for {symbol} "
                             f"(printed as {resolved['alias_of']})")
        weekly["reason"] = monthly["reason"]

    if slug == "monthly-seasonality":
        month_rows = []
        for row in fixture["monthly"]["rows"]:
            live = next((item for item in monthly.get("rows", [])
                         if item["month"] == row["month"]), None)
            month_rows.append({
                "month": row["month"],
                "captured_ten_year_avg_pct": row["ten_year_avg_pct"],
                "captured_five_year_avg_pct": row["five_year_avg_pct"],
                "live_avg_pct": live["avg_pct"] if live else None,
                "live_years": live["samples"] if live else 0,
                "expected_years": SPAN_YEARS,
                "status": _compare(row["ten_year_avg_pct"], live["avg_pct"] if live else None)
                if monthly["status"] == "live" else "missing",
            })
        weekly_rows = []
        for row in fixture["weekly"]["rows"]:
            live = next((item for item in weekly.get("rows", [])
                         if item["week"] == row["week"]), None)
            weekly_rows.append({
                "week": row["week"],
                "captured_value_pct": row["value_pct"],
                "live_cumulative_pct": live["cumulative_pct"] if live else None,
                "status": _compare(row["value_pct"], live["cumulative_pct"] if live else None)
                if weekly["status"] == "live" else "missing",
            })
        fixture["reconciliation"] = {
            "monthly": _reconcile(month_rows),
            "weekly": _reconcile(weekly_rows),
        }
        fixture["monthly_live"] = month_rows
        fixture["weekly_live"] = weekly_rows
        # A month whose average used fewer years than the window is named, not
        # smoothed over: the store's first bar bounds how far back it can go.
        short = {row["month"]: row["live_years"] for row in month_rows
                 if 0 < row["live_years"] < SPAN_YEARS}
        parts = "; ".join(
            f"{', '.join(name for name, n in short.items() if n == count)}: "
            f"{count} of {SPAN_YEARS}"
            for count in sorted(set(short.values()))
        )
        fixture["coverage_note"] = (
            (f"The store begins on {monthly['store']['first']}, so the window is "
             f"not fully on disk — {parts}. The reference's own ten-year window "
             f"starts one year earlier (2016–2025).")
            if short else None
        )
        fixture["series_note"] = (
            "The monthly export labels its weekly series \"10 Year Avg (Weekly "
            "Performance)\" but the printed values are the cumulative curve "
            "(0.16, 0.71, 0.83 …), identical to the annual page's \"10 Year Avg "
            "Performance\": the overlay compares it as cumulative."
        )
    else:
        change_rows = []
        cumulative_rows = []
        for captured, target in ((fixture["weekly_change"]["rows"], change_rows),
                                 (fixture["weekly_cumulative"]["rows"], cumulative_rows)):
            for row in captured:
                live = next((item for item in weekly.get("rows", [])
                             if item["week"] == row["week"]), None)
                target.append({
                    "week": row["week"],
                    "captured_value_pct": row["value_pct"],
                    "live_value_pct": (live["change_pct"] if target is change_rows
                                       else live["cumulative_pct"]) if live else None,
                    "status": _compare(row["value_pct"],
                                       (live["change_pct"] if target is change_rows
                                        else live["cumulative_pct"]) if live else None)
                    if weekly["status"] == "live" else "missing",
                })
        fixture["reconciliation"] = {
            "weekly_change": _reconcile(change_rows),
            "weekly_cumulative": _reconcile(cumulative_rows),
        }
        fixture["weekly_change_live"] = change_rows
        fixture["weekly_cumulative_live"] = cumulative_rows
        short_weeks = [row for row in weekly.get("rows", [])
                       if 0 < row["samples"] < SPAN_YEARS]
        counts = sorted({row["samples"] for row in short_weeks})
        fixture["coverage_note"] = (
            (f"The store begins on {weekly['store']['first']}, so weeks "
             f"{short_weeks[0]['week']}–{short_weeks[-1]['week']} cover "
             f"{counts[0]}" + (f"–{counts[-1]}" if len(counts) > 1 else "") +
             f" of the {SPAN_YEARS} years in the window; the rest is complete. "
             f"The reference's own window starts one year earlier (2016–2025).")
            if short_weeks else None
        )
        fixture["series_note"] = (
            "The page prints two 52-week curves (week-over-week and cumulative) and "
            "the 2026 YTD closes for the first 43 weeks; it prints no annual or "
            "monthly aggregate, so none is added here."
        )

    live_status = "partial" if monthly["status"] == "live" or weekly["status"] == "live" else "reference"
    fixture.update({
        "as_of": fixture["captured_at"][:10],
        "status": live_status,
        "live": {**resolved, "monthly": monthly, "weekly": weekly},
        "store_note": _store_note(resolved, monthly),
        "expected": _expected(slug),
        "method_note": (
            "Captured values are the reference and are never rewritten. The live "
            "overlay averages month-over-month (or week-over-week) returns from "
            f"the stored daily bars for the same symbol, over the {SPAN_YEARS} "
            "completed years before the capture (the reference's own frame: 2016–2025) "
            f"; below {MIN_YEARS} usable years nothing is compared, and the per-row "
            "\"years\" count is the sample the average actually used."
        ),
        "not_reproduced": list(NOT_REPRODUCED),
    })
    return fixture


def index() -> dict[str, Any]:
    pages = []
    for slug, title in PAGES:
        fixture = _load(slug)
        pages.append({
            "slug": slug,
            "title": title,
            "section": fixture["section"],
            "kind": fixture["kind"],
            "header": fixture["header"],
            "captured_at": fixture["captured_at"],
            "asset": fixture.get("asset"),
            "data_updated": fixture.get("data_updated"),
            "rows": (len(fixture["monthly"]["rows"]) if fixture["kind"] == "monthly"
                     else len(fixture["weekly_change"]["rows"])),
            "source": fixture["source"],
        })
    return {"pages": pages, "count": len(pages),
            "captured_at": min(page["captured_at"] for page in pages),
            "source": "pages/Seasonility Scanners/"}
