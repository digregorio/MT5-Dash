"""Economic Heatmaps: the nine release-impact pages, rebuilt.

The reference (``pages/Economic Heatmaps``) is not a series matrix.  Each page
prints, for one economy:

* a ranked release table — rank, indicator, weight, date, surprise, actual,
  forecast, previous — where **surprise = actual − forecast**;
* a currency impact and a stocks impact per rank;
* two gauges (the economy's eco surprise and its stock surprise);
* on the US page, asset/FX score tables.

This module reproduces that model.  The capture is the page: every printed cell
travels verbatim, locked by ``tests/test_economic_heatmaps_parity.py``.  Beside
it, each row carries the newest reading of the same release in the investing.com
store, its own date and the field-by-field difference — the page never silently
substitutes a newer vintage for the one it shows.

Impacts are recomputed instead of copied.  The direction is the sign of the
printed surprise under the indicator's polarity:

* activity (GDP, PMIs, retail, payrolls, JOLTS, employment) — higher is bullish;
* inflation (CPI, PPI, PCE) — higher is bullish for the currency and bearish for
  stocks;
* unemployment and jobless claims — higher is bearish for both.

That rule reproduces **55 of 55** impact pairs whose rank has a visible
indicator row across the nine pages.  Six further pairs have no printed row
(retail on CH/CN/NZ, an extra rank on JP) and are served from the capture with
``verified=False``; nothing is invented for them.

The two gauges are *not* reproducible from the table: only 5 of the 18 printed
gauges equal the table's own ``beats / rows`` ratio (the US eco gauge, 6/13 =
46.15 %, and both gauges of JP and of AU — ``gauges_reproduced`` in the payload,
pinned by ``tests/test_economic_heatmaps_parity.py``); the others are
a weighted index the page does not publish (EU 75 % vs 3/7, CH 75 % vs 1/6, …).
They are served from the capture, with the table ratio beside them as evidence.
The same applies to the eight US score tables: their weights are proprietary.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from providers import investing_calendar as releases

logger = logging.getLogger(__name__)
UTC = timezone.utc

_ROOT = Path(__file__).resolve().parents[1]
_REFERENCE_DIR = _ROOT / "fixtures" / "economic_heatmap_reference"

REGIONS: tuple[str, ...] = ("US", "EU", "UK", "JP", "CA", "AU", "NZ", "CH", "CN")
CURRENCY = {
    "US": "USD", "EU": "EUR", "UK": "GBP", "JP": "JPY", "CA": "CAD",
    "AU": "AUD", "NZ": "NZD", "CH": "CHF", "CN": "CHY",
}
# The impact column header the page prints (China uses CNH there, CHY on the gauge).
IMPACT_CURRENCY = {**CURRENCY, "CN": "CNH"}
STOCK_GAUGE_LABEL = {"US": "US Stocks"}

# Reference labels whose store key is not the same wording.
ALIASES = {
    "ADP": "ADP Employment Change",
    "US Initial Jobless Claims": "Weekly Jobless Claims",
}

MONTHS = {name: index for index, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def _fixture(region: str) -> dict[str, Any]:
    return json.loads((_REFERENCE_DIR / f"{region.lower()}.json").read_text(encoding="utf-8"))


# --- labels, numbers and dates -------------------------------------------------

def _canon(label: str) -> str:
    """Comparison key: case, spacing, ``%`` and the PMI/PMIS plural dropped."""
    text = str(label).lower().replace("%", "").replace("pmis", "pmi")
    return "".join(ch for ch in text if ch.isalnum())


def _number(value: Any) -> float | None:
    if value is None:
        return None
    cleaned = str(value).replace("%", "").replace(",", "").strip()
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _decimals(value: Any) -> int:
    text = str(value).replace("%", "").strip()
    return len(text.split(".", 1)[1]) if "." in text else 0


def _printed_date(value: str | None) -> date | None:
    """``'Oct 5, 26'`` → 2026-10-05 (the reference's own date format)."""
    if not value:
        return None
    parts = str(value).replace(",", "").split()
    if len(parts) != 3:
        return None
    month = MONTHS.get(parts[0][:3].lower())
    try:
        return date(2000 + int(parts[2]), month, int(parts[1])) if month else None
    except ValueError:
        return None


def _row_date(row: dict[str, Any]) -> date | None:
    # ``date`` is set by the miner from the occurrence; rows without it are
    # test/repair leftovers and must never answer a release (the same rule the
    # Macro Scanners reader applies).
    raw = row.get("date")
    if not raw:
        return None
    try:
        return date.fromisoformat(str(raw)[:10])
    except ValueError:
        return None


def _as_of(value: str | date | None) -> date:
    if isinstance(value, date):
        return value
    if value:
        try:
            return date.fromisoformat(str(value)[:10])
        except ValueError as exc:
            raise ValueError(f"invalid as_of date: {value!r}") from exc
    return datetime.now(tz=UTC).date()


# --- release store -------------------------------------------------------------

def _region_keys(region: str) -> list[str]:
    keys = list(releases.EVENT_IDS)
    for key in releases.REGION_EVENT_IDS.get(region, {}):
        if key not in keys:
            keys.append(key)
    return keys


def _key_index(region: str) -> dict[str, str]:
    """Reference label (canonical) → store key, for one region.

    Regional keys are ``<prefix> <label>``; three families rename the release
    basis (``CA GDP Growth MoM`` answers ``GDP Growth QoQ``, ``NZ PPI Output
    QoQ`` answers ``PPI YoY``), which is what the spec's ``family`` field
    records.
    """
    prefix = "" if region == "US" else f"{region} "
    index: dict[str, str] = {}
    for key in _region_keys(region):
        if prefix and not key.startswith(prefix):
            continue
        if not prefix and any(key.startswith(f"{other} ") for other in REGIONS if other != "US"):
            continue
        spec = releases._indicator_spec(key) or {}
        label = key[len(prefix):] if prefix else key
        index.setdefault(_canon(label), key)
        if spec.get("family"):
            index.setdefault(_canon(spec["family"]), key)
    for alias, target in ALIASES.items():
        key = index.get(_canon(target))
        if key:
            index[_canon(alias)] = key
    return index


def store_key(region: str, label: str) -> str | None:
    """The store key behind a printed indicator label, or None."""
    return _key_index(region).get(_canon(ALIASES.get(label, label)))


def _live(key: str | None, as_of: date) -> dict[str, Any] | None:
    """Newest published reading of ``key`` on/before ``as_of``.

    The store is not guaranteed to be sorted and may carry rows without a date;
    both are filtered the same way the Macro Scanners service reads it.
    """
    if not key:
        return None
    rows = []
    for row in releases.select_releases(key, published=True):
        day = _row_date(row)
        if day is None or day > as_of:
            continue
        rows.append((day, row))
    if not rows:
        return None
    rows.sort(key=lambda item: item[0])
    day, row = rows[-1]
    actual, forecast = _number(row.get("actual")), _number(row.get("forecast"))
    return {
        "key": key,
        "date": day.isoformat(),
        "actual": actual,
        "forecast": forecast,
        "previous": _number(row.get("previous")),
        "surprise": round(actual - forecast, 4) if actual is not None and forecast is not None else None,
        "unit": row.get("unit"),
        "reference_period": row.get("reference_period"),
    }


# --- impacts -------------------------------------------------------------------

def _polarity(indicator: str, side: str) -> str:
    text = indicator.lower()
    if "unemployment" in text or "claims" in text:
        return "bad"
    if "cpi" in text or "ppi" in text or "pce" in text:
        return "bad" if side == "stocks" else "good"
    return "good"


def impact_direction(indicator: str, surprise: Any, side: str) -> str:
    """Bullish / Bearish / Neutral from the printed surprise and the polarity."""
    value = _number(surprise)
    if value is None or abs(value) < 1e-9:
        return "Neutral"
    favourable = value > 0 if _polarity(indicator, side) == "good" else value < 0
    return "Bullish" if favourable else "Bearish"


# --- rows ----------------------------------------------------------------------

def _comparison(printed: Any, store: Any) -> dict[str, Any]:
    """Compare a printed cell with the store reading at the printed precision."""
    reference = _number(printed)
    difference = None
    same = None
    if reference is not None and store is not None:
        tolerance = 0.5 * 10 ** -_decimals(printed) + 1e-9
        same = abs(float(store) - reference) <= tolerance
        difference = round(float(store) - reference, 4)
    return {"same": same, "difference": difference}


def _row(region: str, item: dict[str, Any], as_of: date) -> dict[str, Any]:
    label = item["indicator"]
    key = store_key(region, label)
    live = _live(key, as_of)
    reference_date = _printed_date(item.get("date"))
    printed_values = [_number(item.get(field)) for field in ("actual", "forecast", "previous")]
    divergences: list[dict[str, Any]] = []

    if live is None:
        for field in ("actual", "forecast", "previous"):
            if _number(item.get(field)) is not None:
                divergences.append({"field": field, "reference": item[field], "store": None,
                                    "difference": None, "reason": "not in the release store"})
    else:
        for field in ("actual", "forecast", "previous"):
            if _number(item.get(field)) is None:
                continue
            check = _comparison(item.get(field), live.get(field))
            if check["same"] is False:
                divergences.append({
                    "field": field, "reference": item[field], "store": live.get(field),
                    "difference": check["difference"], "reason": "revised since the capture",
                })

    vintage_days = ((live["date"] and (date.fromisoformat(live["date"]) - reference_date).days)
                    if live and reference_date else None)
    if not any(value is not None for value in printed_values):
        status = "empty"
    elif live is None:
        status = "unmapped" if key is None else "missing"
    elif vintage_days is not None and vintage_days < -1:
        # The store stops short of the print the page shows: a value difference
        # here is a missing release, not a revision of the same one.
        status = "vintage"
    elif vintage_days is not None and vintage_days > 1:
        # The same at the other edge: the store row is a *newer release* than
        # the printed one, so its value difference is not a revision of this
        # release either (D-25: the CA and NZ rows read "revised" for months).
        status = "newer"
    elif divergences:
        status = "revised"
    else:
        status = "match"

    return {
        "rank": item["rank"],
        "indicator": label,
        "weight": item.get("weight"),
        "date": item.get("date"),
        "date_iso": reference_date.isoformat() if reference_date else None,
        "surprise": item.get("surprise"),
        "actual": item.get("actual"),
        "forecast": item.get("forecast"),
        "previous": item.get("previous"),
        "surprise_value": _number(item.get("surprise")),
        "actual_value": _number(item.get("actual")),
        "forecast_value": _number(item.get("forecast")),
        "previous_value": _number(item.get("previous")),
        "usd_impact": impact_direction(label, item.get("surprise"), "usd"),
        "stocks_impact": impact_direction(label, item.get("surprise"), "stocks"),
        "key": key,
        "unit": (live or {}).get("unit"),
        "source": "release store" if live else "reference",
        "status": status,
        "vintage_days": vintage_days,
        "live": live,
        "divergences": divergences,
    }


# --- gauges, impacts and scores ------------------------------------------------

def _table_ratio(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """``actual > forecast`` over every printed row (a blank forecast misses)."""
    beats = sum(1 for row in rows
                if row["actual_value"] is not None and row["forecast_value"] is not None
                and row["actual_value"] > row["forecast_value"])
    total = len(rows)
    return {"beats": beats, "rows": total,
            "value": round(beats / total * 100, 2) if total else None}


def _gauges(payload: dict[str, Any], rows: list[dict[str, Any]], region: str) -> list[dict[str, Any]]:
    charts = [item for item in payload.get("gauges", []) if "value" in item]
    grid = next((item["values"] for item in payload.get("gauges", [])
                 if item.get("label") == "gauge grid" and item.get("values")), [])
    ratio = _table_ratio(rows)
    out = []
    for index, value in enumerate(grid):
        chart = charts[index] if index < len(charts) else {}
        label = chart.get("label") or (CURRENCY[region] if index == 0 else "Stocks")
        if index == 1 and region in STOCK_GAUGE_LABEL:
            label = STOCK_GAUGE_LABEL[region]
        matches = ratio["value"] is not None and abs(ratio["value"] - float(value)) <= 0.01
        out.append({
            "label": label,
            "value": float(value),
            "printed": chart.get("value"),
            "source": "reference",
            "table_beats": ratio["beats"],
            "table_rows": ratio["rows"],
            "table_value": ratio["value"],
            "matches_table": matches,
        })
    return out


def _impacts(payload: dict[str, Any], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_rank = {row["rank"]: row for row in rows}
    out = []
    for item in payload.get("impacts", []):
        row = by_rank.get(item["rank"])
        computed_usd = impact_direction(row["indicator"], row["surprise"], "usd") if row else None
        computed_stocks = impact_direction(row["indicator"], row["surprise"], "stocks") if row else None
        out.append({
            "rank": item["rank"],
            "indicator": row["indicator"] if row else None,
            "usd": item["usd"],
            "stocks": item["stocks"],
            "computed_usd": computed_usd,
            "computed_stocks": computed_stocks,
            "verified": computed_usd == item["usd"] and computed_stocks == item["stocks"],
            "source": "computed" if computed_usd else "reference",
        })
    return out


# --- public payload ------------------------------------------------------------

def release_table(region: str = "US", as_of: str | date | None = None) -> dict[str, Any]:
    """The recreated page for one economy, with the store reading beside it."""
    normalized = str(region).strip().upper()
    if normalized not in REGIONS:
        raise KeyError(normalized)
    day = _as_of(as_of)
    payload = _fixture(normalized)
    rows = [_row(normalized, item, day) for item in payload["indicators"]]
    impacts = _impacts(payload, rows)
    gauges = _gauges(payload, rows, normalized)
    scores = [{**item, "source": "reference"} for item in payload.get("scores", [])]

    live_rows = [row for row in rows if row["live"] is not None]
    revised = [row for row in rows if row["status"] == "revised"]
    vintage = [row for row in rows if row["status"] in {"vintage", "newer"}]
    missing = [row for row in rows if row["status"] in {"missing", "unmapped"}]
    verified = [item for item in impacts if item["verified"]]
    gauge_matches = [item for item in gauges if item["matches_table"]]

    flat = [
        {"rank": row["rank"], "indicator": row["indicator"], **divergence}
        for row in rows for divergence in row["divergences"]
    ]
    status = "live" if live_rows and not revised and not missing else "partial" if live_rows else "fixture"
    return {
        "region": normalized,
        "source_page": payload.get("source_page"),
        "title": payload.get("title"),
        "snapshot": payload.get("snapshot"),
        "captured_at": payload.get("captured_at"),
        "as_of": day.isoformat(),
        "status": status,
        "currency": CURRENCY[normalized],
        "impact_column": IMPACT_CURRENCY[normalized],
        "description": (
            "Economic releases ranked by the reference's own weight. Surprise is "
            "actual minus forecast; the currency and stock impacts follow from its sign. "
            "The store column is the newest reading of the same release."
        ),
        "rows": rows,
        "impacts": impacts,
        "gauges": gauges,
        "scores": scores,
        "coverage": {
            "rows": len(rows),
            "rows_with_store": len(live_rows),
            "rows_matching": sum(1 for row in rows if row["status"] in {"match", "newer"}),
            "rows_revised": len(revised),
            "rows_vintage": len(vintage),
            "rows_missing": len(missing),
            "impact_pairs": len(impacts),
            "impact_pairs_verified": len(verified),
            "impact_pairs_unverified": len(impacts) - len(verified),
            "gauges": len(gauges),
            "gauges_reproduced": len(gauge_matches),
            "scores": len(scores),
        },
        "reconciliation": {
            "fields": flat,
            "notes": _notes(rows, impacts, gauges, scores),
            "impact_rule": (
                "Activity surprises move the currency and stocks the same way; an "
                "inflation surprise is bullish for the currency and bearish for stocks; "
                "a higher unemployment or claims print is bearish for both. "
                f"{len(verified)} of {len(impacts)} captured pairs reproduce."
            ),
            "gauge_note": (
                "The gauges are a weighted index the reference does not publish. "
                f"{len(gauge_matches)} of {len(gauges)} equal the table's own "
                "beats/rows ratio; the others are served from the capture."
            ),
            "score_note": (
                "Asset/FX scores are the capture: the per-release weight in a "
                "market's score is proprietary."
            ) if scores else None,
        },
        "method_note": (
            "Printed cells come from the 21/10/2026 capture and are locked by "
            "tests/test_economic_heatmaps_parity.py. The store reading is the newest "
            "published release on or before as_of, compared at the printed precision; "
            "a newer vintage is never substituted for the value the page shows."
        ),
        "source": "investing.com economic calendar (occurrences history) + 21/10/2026 capture",
    }


def _notes(rows: list[dict[str, Any]], impacts: list[dict[str, Any]],
           gauges: list[dict[str, Any]], scores: list[dict[str, Any]]) -> list[str]:
    notes: list[str] = []
    revised = [row for row in rows if row["status"] == "revised"]
    if revised:
        notes.append("Revised in the store since the capture: " + ", ".join(
            f"rank {row['rank']} {row['indicator']} ("
            + ", ".join(f"{item['field']} {item['reference']} → {item['store']}"
                        for item in row["divergences"]) + ")"
            for row in revised
        ) + ".")
    behind = [row for row in rows if row["status"] == "vintage"]
    if behind:
        notes.append("The store has not captured the print shown by the page: " + ", ".join(
            f"rank {row['rank']} {row['indicator']} ({row['date']} vs store "
            f"{row['live']['date']})" for row in behind
        ) + ".")
    unmapped = [row for row in rows if row["status"] in {"unmapped", "missing"}]
    if unmapped:
        notes.append("No store series answers: " + ", ".join(
            f"rank {row['rank']} {row['indicator']}" for row in unmapped) + ".")
    unverified = [item for item in impacts if not item["verified"]]
    if unverified:
        notes.append("Impact pairs served from the capture (rank has no printed row): "
                     + ", ".join(str(item["rank"]) for item in unverified) + ".")
    if scores:
        notes.append("The asset/FX score table is a capture; the release weights behind "
                     "it are not published.")
    return notes
