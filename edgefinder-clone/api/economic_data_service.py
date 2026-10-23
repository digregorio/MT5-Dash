"""Economic Data pages (menu snapshot 21/10/2026).

The reference's ``Economic Data`` group carries 25 Looker pages in six sections.
Each snapshot exports its headline table (or a currency cross-section) as text
inside the HTML, plus the rest of the page as chart SVG with no readable values.
This module serves exactly what the snapshots print:

- ``table``/``store`` pages: the captured rows cell by cell (dates from the
  printed axis, parsed once in ``scripts/extract_economic_data_reference.py``);
- ``cross`` pages: the 10-currency housing table;
- ``notes`` pages: the page's own explanation, with the chart declared as not
  reproduced instead of invented.

Live data is an overlay, never a replacement: when a matching release series
exists in the store, the page keeps the captured table and adds a dated live
series plus a reconciliation of the captured latest print against the store
(``match`` / ``revised``). The captured numbers are never
silently rewritten by a newer release — that is the difference between this page
and the live release pages.

ADP is deliberately a ``store`` page: its snapshot shares the NFP date axis
(Jan 10 vs the ADP release on Jan 8), so axis-paired dates would be wrong.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any

from providers import investing_calendar

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "economic_data_reference"

SECTION_ORDER = (
    "Economic Growth Data",
    "Inflation Data",
    "Labor Market Data",
    "Interest Rates Data",
    "US Housing Data",
    "Market Spreads",
)

# Divergence notes for what the clone does not reproduce. Keys are slugs.
NOT_REPRODUCED = {
    "gdp-growth-forecast": "The five quarterly bars (Q3 2026 - Q3 2027) are decoded from the export's chart SVG and locked by test; the drawing itself is not reconstructed and no licensed forecast series refreshes the numbers.",
    "balance-of-trade": "The five quarterly bars (Q3 2026 - Q3 2027, all below zero) are decoded from the export's chart SVG and locked by test; the drawing itself is not reconstructed and no live trade-balance series is mapped.",
    "interest-rate-projections": "The 20 quarterly bars and the 8 lines (four currencies over five quarters, drawn twice) are decoded from the export's chart SVG and locked by test; the drawing itself is not reconstructed and no policy-path consensus feed is mapped.",
    "yield-curve": "The export's accessibility table publishes the plotted spread (9,205 daily rows since Jan 1990 plus a 1,921-row view) and both are served verbatim as the captured tables; the rows carry no dates of their own (the axis prints 53 date labels), the chart drawing is not reconstructed, and no licensed yield-curve feed refreshes the series.",
    "btc-gold-ratio": "The export's accessibility table publishes the moving-average series (113 rows over the printed Jul 1 - Oct 21, 2026 window, dated row by row) and it is served verbatim as the captured table; the ratio itself is charted against spot with no printed values, and the chart drawing is not reconstructed.",
    "credit-spreads": "The export's accessibility tables publish the four HYG/TLT series (252 rows; 969 of 1,008 cells filled) and a 365-row ratio average, both served verbatim as the captured tables; the rows carry no dates of their own, the chart drawing is not reconstructed, and no licensed credit-spread feed is configured.",
}

NUMBER = re.compile(r"^-?[\d,]+(?:\.\d+)?\s*(?:%|[kKmMbB])?$")


def _load(slug: str) -> dict[str, Any]:
    path = FIXTURES / f"{slug}.json"
    if not path.exists():
        raise KeyError(slug)
    return json.loads(path.read_text(encoding="utf-8"))


def _slugs() -> list[str]:
    return sorted(path.stem for path in FIXTURES.glob("*.json"))


def _number(text: str) -> float | None:
    """The printed number in its printed unit (``256k`` -> 256, ``3.7%`` -> 3.7).

    The store also keeps the value in that unit (``256`` + ``K``), so scaling by
    the suffix here would compare 256 000 against 256.
    """
    cleaned = str(text).replace("%", "").replace(",", "").strip()
    if cleaned[-1:].lower() in {"k", "m", "b"}:
        cleaned = cleaned[:-1]
    if not cleaned or cleaned in {"—", "-"}:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _iso(value: str | None) -> str | None:
    if not value:
        return None
    for pattern in ("%b %d, %Y", "%b %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value.strip(), pattern).date().isoformat()
        except ValueError:
            continue
    return None


def _release_doc(key: str) -> dict[str, Any] | None:
    # Via the store module, so the frozen snapshot (D-27) answers here too.
    path = investing_calendar.RELEASES_DIR / f"{key}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _row_date(row: dict[str, Any]) -> str:
    """The store's release day (older rows only carry ``occurrence_time``)."""
    if row.get("date"):
        return row["date"]
    stamp = str(row.get("occurrence_time") or "")
    return stamp[:10] or ""


def _published(key: str, as_of: str | None) -> list[dict[str, Any]]:
    doc = _release_doc(key)
    if not doc:
        return []
    cutoff = as_of or date.today().isoformat()
    rows = [row for row in doc.get("releases", [])
            if row.get("actual") is not None and _row_date(row) <= cutoff]
    rows.sort(key=_row_date)
    return rows


def _next_release(key: str, as_of: str | None) -> dict[str, Any] | None:
    doc = _release_doc(key)
    if not doc:
        return None
    cutoff = as_of or date.today().isoformat()
    upcoming = [row for row in doc.get("releases", [])
                if row.get("actual") is None and _row_date(row) > cutoff]
    return upcoming[0] if upcoming else None


def _live_point(row: dict[str, Any]) -> dict[str, Any]:
    actual = row.get("actual")
    forecast = row.get("forecast")
    return {
        "date": _row_date(row),
        "reference_period": row.get("reference_period") or "",
        "actual": actual,
        "forecast": forecast,
        "previous": row.get("previous"),
        "surprise": None if actual is None or forecast is None else round(actual - forecast, 4),
        "unit": row.get("unit") or "",
        "status": row.get("status") or "live",
    }


def _live_payload(key: str | None, as_of: str | None, limit: int = 24) -> dict[str, Any] | None:
    if not key:
        return None
    released = _published(key, as_of)
    if not released and _release_doc(key) is None:
        return None
    points = [_live_point(row) for row in released[-limit:]]
    upcoming = _next_release(key, as_of)
    return {
        "key": key,
        "points": points,
        "latest": points[-1] if points else None,
        "next": _live_point(upcoming) if upcoming else None,
        "source": "release store",
        "published_count": len(released),
    }


def _headline(table: dict[str, Any]) -> dict[str, Any] | None:
    """The last captured row that carries at least actual + forecast.

    Trailing rows are often the upcoming release (one forecast value only) or a
    target column, so the scan walks backwards instead of taking ``rows[-1]``.
    """
    if not table:
        return None
    for row in reversed(table["rows"]):
        numbers = [_number(value) for value in row["values"]]
        if sum(value is not None for value in numbers) >= 2:
            return {
                "date": row.get("date"),
                "values": row["values"],
                "numbers": numbers,
                "columns": table["columns"],
            }
    return None


def _match_headline(headline: dict[str, Any] | None, live: dict[str, Any] | None) -> dict[str, Any] | None:
    """Pair the captured row's printed values with a store release.

    Neither the column order nor a single date is trusted blindly: the captured
    values are matched against the release's actual/forecast, and the pair with
    the most equal fields wins (date proximity breaks ties). GDP, PCE and PPI
    print the forecast first (their chart tables split the actual across
    Missed / Beat / As-expected columns that follow "Forecast"), and the
    extractor labels them so; matching by value keeps any page whose order is
    not known from being reported as a revision.
    """
    if not headline or not live or not live.get("points"):
        return None
    numbers = [value for value in headline["numbers"] if value is not None]
    if len(numbers) < 2:
        return None
    captured_iso = _iso(headline.get("date"))
    numeric = [(index, value) for index, value in enumerate(numbers) if value is not None]
    best: dict[str, Any] | None = None
    for release in live["points"][-24:]:
        # Try every assignment of actual/forecast to two distinct printed
        # values: GDP/PCE/PPI print forecast before actual, while a revised
        # print has no equal value at all. The assignment with the most equals
        # wins, and the standard order (actual first) breaks ties.
        assignments = [(index, other) for index, _ in numeric for other, _ in numeric
                       if index != other]
        if release.get("actual") is None or release.get("forecast") is None:
            assignments = [(index, index) for index, _ in numeric]
        local: tuple | None = None
        for actual_index, forecast_index in assignments:
            fields = []
            for field, index, value in (("actual", actual_index, release.get("actual")),
                                        ("forecast", forecast_index, release.get("forecast"))):
                if value is None:
                    continue
                printed = numbers[index]
                fields.append({
                    "field": field,
                    "printed": headline["values"][index],
                    "live": value,
                    "match": printed is not None
                             and abs(printed - float(value)) <= max(0.011, abs(float(value)) * 1e-4),
                })
            score = sum(1 for item in fields if item["match"])
            standard = actual_index == 0 and forecast_index == 1
            candidate = (score, standard, fields)
            if local is None or candidate[:2] > local[:2]:
                local = candidate
        if local is None:
            continue
        score, standard, fields = local
        same_day = captured_iso is not None and release["date"] == captured_iso
        nearby = captured_iso is not None and abs(
            (date.fromisoformat(release["date"]) - date.fromisoformat(captured_iso)).days) <= 14
        # A captured date is only trusted when it exists; proximity outranks
        # value matches because a revised print can match an older release.
        rank = (nearby, same_day, score, standard, release["date"])
        if best is None or rank > best["rank"]:
            best = {"rank": rank, "release": release, "fields": fields}
    if best is None:
        return None
    score = best["rank"][2]
    compared = len(best["fields"])
    # A release without a forecast can still match on actual alone; only a
    # mismatch among the fields that exist makes it a revision.
    status = "match" if compared and score == compared else "revised"
    return {
        "status": status,
        "captured_date": headline.get("date"),
        "live_date": best["release"]["date"],
        "fields": best["fields"],
    }


def _match_single(table: dict[str, Any] | None, live: dict[str, Any] | None) -> dict[str, Any] | None:
    """Single-series pages (Interest Rates) compare their one printed column."""
    if not table or len(table.get("columns", [])) != 1 or not live or not live.get("points"):
        return None
    row = next((item for item in reversed(table["rows"])
                if _number(item["values"][0]) is not None), None)
    if row is None:
        return None
    printed = _number(row["values"][0])
    latest = live["points"][-1]
    delta = None if latest.get("actual") is None else round(printed - float(latest["actual"]), 4)
    return {
        "status": "match" if delta is not None and abs(delta) <= 0.011 else "revised",
        "captured_date": row.get("date"),
        "live_date": latest["date"],
        "fields": [{
            "field": table["columns"][0],
            "printed": row["values"][0],
            "live": latest.get("actual"),
            "match": delta is not None and abs(delta) <= 0.011,
        }],
    }


def _page_row(slug: str) -> dict[str, Any]:
    payload = _load(slug)
    return {
        "slug": slug,
        "title": payload["title"],
        "section": payload["section"],
        "kind": payload["kind"],
        "placeholder": payload["placeholder"],
        "snapshot": payload["snapshot"],
    }


def index() -> dict[str, Any]:
    pages = [_page_row(slug) for slug in _slugs()]
    sections = []
    for section in SECTION_ORDER:
        members = [page for page in pages if page["section"] == section]
        if members:
            sections.append({"section": section, "pages": members})
    return {
        "sections": sections,
        "pages": pages,
        "counts": {
            "pages": len(pages),
            "with_table": sum(1 for page in pages if _load(page["slug"])["table"]),
            "cross_section": sum(1 for page in pages if _load(page["slug"])["cross_section"]),
            # The drawing-only pages: they serve notes plus the values decoded
            # from their chart (kind "notes", "svg" since the decode), never a
            # captured table.
            "notes_only": sum(1 for page in pages if page["kind"] in {"notes", "svg"}),
            "placeholders": sum(1 for page in pages if page["placeholder"]),
        },
    }


def get_page(slug: str, as_of: str | None = None) -> dict[str, Any]:
    payload = _load(slug)
    live = _live_payload(payload.get("store_key"), as_of)
    reconciliation = (_match_headline(_headline(payload.get("table")), live)
                      or _match_single(payload.get("table"), live))

    captured = {
        "snapshot": payload["snapshot"],
        "captured_at": payload.get("captured_at"),
        "source_page": payload["source_page"],
    }
    table = payload.get("table")
    if table is not None:
        table = {
            "columns": table["columns"],
            "dated": table["dated"],
            "window": table.get("window"),
            "rows": table["rows"],
            "headline": _headline(table),
        }
    coverage = {
        "rows": len(table["rows"]) if table else 0,
        "dated_rows": sum(1 for row in table["rows"] if row["date"]) if table else 0,
        "live_points": len(live["points"]) if live else 0,
        "live_source": live["key"] if live else None,
        "reconciliation": reconciliation["status"] if reconciliation else "reference",
    }

    if reconciliation:
        status = "partial"
    elif live:
        status = "live"
    else:
        status = "reference"

    return {
        "slug": slug,
        "section": payload["section"],
        "title": payload["title"],
        "kind": payload["kind"],
        "placeholder": payload["placeholder"],
        "status": status,
        "captured": captured,
        "table": table,
        "cross_section": payload.get("cross_section"),
        # Every accessibility table the export publishes for the page (the
        # chart's own data, verbatim) and the date labels its x axis prints.
        "chart_tables": payload.get("chart_tables"),
        "axis_labels": payload.get("axis_labels"),
        # The drawing-only pages (D-26): bars and lines decoded from the chart
        # SVG, where the export publishes no table at all.
        "svg_charts": payload.get("svg_charts"),
        "notes": [note for note in payload.get("notes", [])
                  if not note.startswith("EdgeFinder Free Week")],
        "live": live,
        "reconciliation": reconciliation,
        "coverage": coverage,
        "not_reproduced": NOT_REPRODUCED.get(slug),
        "as_of": as_of or date.today().isoformat(),
    }
