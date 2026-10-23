"""Crowd Sentiment pages: Retail Sentiment, Retail Sent. History and AAII.

The reference matrix has six *Crowd Sentiment* pages; three are built on the
retail book rather than on options or COT:

* **Retail Sentiment** — one row per instrument, 100 % stacked Long/Short with
  the reference's *Contrarian Signal* stripe (red at 60 %+ long, blue at 40 %-,
  grey between — recovered from the snapshot, see
  ``fixtures/crowd_reference/retail_sentiment.json``).
* **Retail Sent. History** — the same book for one instrument per session,
  with the price line and the net positioning bars.
* **AAII Sentiment** — the weekly AAII survey (Bullish / Neutral / Bearish).

Data sources, in the order the service trusts them:

1. **FXSSI Current Ratio** (keyless, live) for the seven FX pairs of the
   reference universe. The reference's own FX rows reproduce FXSSI to the
   integer — its 21/10/2026 print is NZDUSD 74, EURUSD 69, USDCHF 62,
   USDJPY 54, GBPUSD 44, USDCAD 36 — which is what identifies the source.
2. **The reference snapshot** for the instruments FXSSI does not publish
   (indices, metals, commodities). Those rows travel with
   ``source="reference"`` and the snapshot stamp, so a frozen number is never
   mistaken for a live one. The snapshot's metals are futures books: its GOLD
   row reads 8.91 % long while FXSSI's spot XAUUSD reads 66 % long, so the two
   are *not* interchangeable and the clone never substitutes one for the other.
3. **AAII's public pages** for the survey — the same numbers the reference
   plots (verified week by week, 29/06 → 12/10/2026).

Nothing is interpolated, backfilled or invented: an instrument without a source
is reported as such, and a series that has no observation for a session has no
point for it.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from providers.aaii import AaiiAdapter
from providers.cot import ProviderError
from providers.sentiment import (
    CONTRARIAN_BAND_PCT,
    CrowdSentimentAdapter,
    contrarian_bias as _contrarian_bias,
    contrarian_signal,
    shared_adapter,
)

logger = logging.getLogger(__name__)
UTC = timezone.utc

_ROOT = Path(__file__).resolve().parents[1]
_REFERENCE_DIR = _ROOT / "fixtures" / "crowd_reference"
_STORE_DIR = Path("data/store") / "crowd_history"

# The reference page's own universe and grouping (filter chip: "Category : Major
# Currency Pairs, Metals, Indices, Commodities"), in the reference's row order.
RETAIL_UNIVERSE: tuple[dict[str, str], ...] = (
    {"symbol": "CHINA50", "category": "Indices"},
    {"symbol": "NIKKEI", "category": "Indices"},
    {"symbol": "UK100", "category": "Indices"},
    {"symbol": "Iron Ore", "category": "Commodities"},
    {"symbol": "USOIL", "category": "Commodities"},
    {"symbol": "NZDUSD", "category": "Major Currency Pairs"},
    {"symbol": "COPPER", "category": "Commodities"},
    {"symbol": "EURUSD", "category": "Major Currency Pairs"},
    {"symbol": "USDCHF", "category": "Major Currency Pairs"},
    {"symbol": "DAX", "category": "Indices"},
    {"symbol": "USDJPY", "category": "Major Currency Pairs"},
    {"symbol": "NASDAQ", "category": "Indices"},
    {"symbol": "AUDUSD", "category": "Major Currency Pairs"},
    {"symbol": "GBPUSD", "category": "Major Currency Pairs"},
    {"symbol": "USDCAD", "category": "Major Currency Pairs"},
    {"symbol": "RUSSELL", "category": "Indices"},
    {"symbol": "SILVER", "category": "Metals"},
    {"symbol": "DOW", "category": "Indices"},
    {"symbol": "SPX500", "category": "Indices"},
    {"symbol": "GOLD", "category": "Metals"},
)

# The one instrument the reference snapshot carries a history for.
REFERENCE_HISTORY_SYMBOL = "EURUSD"

# Instruments the keyless retail feed publishes under the same name.
LIVE_RETAIL_SYMBOLS = {
    "NZDUSD", "EURUSD", "USDCHF", "USDJPY", "AUDUSD", "GBPUSD", "USDCAD",
}

# The Contrarian Signal stripe, measured off the snapshot: 9 red rows are all
# >= 62 % long, 6 blue rows all <= 36 %, 5 grey rows 44..58 % — the band edges
# sit at the reference's own theme colours, at 60/40. The rule itself lives in
# providers.sentiment (one rule for every page that reads a crowd book).
SIGNAL_BAND = CONTRARIAN_BAND_PCT

RETAIL_SOURCE = "FXSSI Current Ratio"
REFERENCE_SOURCE = "Reference dashboard snapshot (21/10/2026 16:03)"
AAII_SOURCE = "AAII Investor Sentiment Survey"

_AAII: AaiiAdapter | None = None


def reset_crowd_state() -> None:
    """Test hook: drop the cached books (the retail adapter is shared)."""
    global _AAII
    shared_adapter().reset()
    _AAII = None


def _retail_adapter() -> CrowdSentimentAdapter:
    # The same instance the Top Setups table and the scorecards read: one book,
    # one cache, one observation time for a pair on every page.
    return shared_adapter()


def _aaii_adapter() -> AaiiAdapter:
    global _AAII
    if _AAII is None:
        _AAII = AaiiAdapter()
    return _AAII


# --- reference fixtures -------------------------------------------------------

def _reference(name: str) -> dict[str, Any]:
    with (_REFERENCE_DIR / f"{name}.json").open(encoding="utf-8") as handle:
        return json.load(handle)


def signal_for(long_pct: float | None) -> str | None:
    """The stripe colour of the reference's *Contrarian Signal* column."""
    return contrarian_signal(long_pct)


def contrarian_bias(long_pct: float | None) -> str | None:
    return _contrarian_bias(long_pct)


# --- Retail Sentiment ---------------------------------------------------------

def _live_readings() -> tuple[dict[str, Any], str | None]:
    """FXSSI readings keyed by symbol; ``(readings, error_code)``."""
    try:
        return _retail_adapter().readings(), None
    except ProviderError as exc:
        logger.warning("crowd board unavailable: %s", exc)
        return {}, exc.code
    except Exception as exc:  # noqa: BLE001 - a provider failure must not break the page
        logger.warning("crowd board unavailable: %s", exc)
        return {}, "sentiment_unavailable"


def _retail_rows() -> tuple[list[dict[str, Any]], str | None, dict[str, Any]]:
    """The 20 Retail Sentiment rows exactly as the page serves them.

    One resolution for every consumer: the seven FX pairs read FXSSI live, the
    other thirteen keep the capture (their books are futures/CFD books FXSSI
    does not publish). ``crowd_reading`` returns these same rows, so the Top
    Setups crowd column and both scorecards print the book this page prints.
    """
    reference = _reference("retail_sentiment")
    by_symbol = {row["symbol"]: row for row in reference["rows"]}
    live, error = _live_readings()
    rows = []
    for item in RETAIL_UNIVERSE:
        frozen = by_symbol.get(item["symbol"])
        if frozen is None:  # a universe entry the snapshot does not carry
            continue
        reading = live.get(item["symbol"]) if item["symbol"] in LIVE_RETAIL_SYMBOLS else None
        if reading is not None and reading.long_pct is not None:
            long_pct, short_pct = reading.long_pct, reading.short_pct
            source, observed_at = RETAIL_SOURCE, reading.observed_at
        else:
            long_pct, short_pct = frozen["long_pct"], frozen["short_pct"]
            source, observed_at = REFERENCE_SOURCE, reference["snapshot"]
        rows.append({
            "symbol": item["symbol"],
            "category": item["category"],
            "long_pct": long_pct,
            "short_pct": short_pct,
            "signal": signal_for(long_pct),
            "bias": contrarian_bias(long_pct),
            "source": source,
            "observed_at": observed_at,
        })
    return rows, error, reference


def _canonical(symbol: str) -> str:
    from api import aliases

    upper = str(symbol or "").strip().upper()
    return aliases.resolve(upper) or upper


def crowd_reading(symbol: str) -> dict[str, Any] | None:
    """The one retail-crowd reading of an instrument, as every page prints it.

    The reference's Top Setups crowd column is its Retail Sentiment book under
    the same 60/40 contrarian band (16 of the 19 shared rows on the 22/10 06:18
    matrix, 17 on 20/10 23:41 — indices, metals and FX alike), so the clone
    reads one source for both: a row of the Retail Sentiment page when the
    instrument is on it (FX live, the rest captured and labelled), otherwise
    the FXSSI book for the pair (crosses), otherwise nothing.
    """
    canonical = _canonical(symbol)
    rows, _, _ = _retail_rows()
    row = next((item for item in rows if _canonical(item["symbol"]) == canonical), None)
    if row is not None:
        return {
            "symbol": canonical,
            "page_symbol": row["symbol"],
            "long_pct": row["long_pct"],
            "short_pct": row["short_pct"],
            "bias": row["bias"],
            "signal": row["signal"],
            "source": row["source"],
            "observed_at": row["observed_at"],
            # The capture rows are labelled reference prints ("fixture" in the
            # contract's vocabulary, like every other captured value).
            "status": "live" if row["source"] == RETAIL_SOURCE else "fixture",
            "method_note": _CROWD_METHOD,
        }
    reading = _live_readings()[0].get(canonical)
    if reading is None or reading.long_pct is None:
        return None
    payload = reading.as_dict()
    payload.update({"symbol": canonical, "page_symbol": None, "status": "live",
                    "method_note": _CROWD_METHOD})
    return payload


_CROWD_METHOD = (
    "Retail long/short book; the bias is the contrarian signal of the reference's "
    "Retail Sentiment stripe (60 % long or more reads Bearish, 40 % or less Bullish, "
    "Neutral between). Instruments on the Retail Sentiment page read that page's row "
    "(FX live from FXSSI, the rest the 21/10 capture); other pairs read FXSSI."
)


def retail_sentiment() -> dict[str, Any]:
    """The reference's 20 instruments, live where a source exists.

    The row order follows the page: descending by the long share (the snapshot's
    own sort — CHINA50 96 % first, GOLD 8.9 % last), recomputed on the served
    numbers so a live row can move.
    """
    rows, error, reference = _retail_rows()
    rows.sort(key=lambda row: (-(row["long_pct"] or 0), row["symbol"]))
    live_rows = [row for row in rows if row["source"] == RETAIL_SOURCE]
    return {
        "status": "live" if live_rows else "reference",
        "title": "Retail Sentiment",
        "filter": "Category : Major Currency Pairs, Metals, Indices, Commodities",
        "rows": rows,
        "signal_thresholds": {"red": SIGNAL_BAND, "blue": 100 - SIGNAL_BAND},
        "coverage": {
            "rows": len(rows),
            "live": len(live_rows),
            "reference": len(rows) - len(live_rows),
            "live_source": RETAIL_SOURCE,
            "reference_snapshot": reference["snapshot"],
            "live_symbols": [row["symbol"] for row in live_rows],
            "unavailable": [
                {"symbol": item["symbol"], "reason": "no approved multi-asset retail feed"}
                for item in RETAIL_UNIVERSE
                if item["symbol"] not in LIVE_RETAIL_SYMBOLS
            ],
        },
        "warnings": [error] if error else [],
        "note": reference["note"],
        "note_stamp": reference["note_stamp"],
        "geometry": reference["geometry"],
        "source_note": (
            "Retail long/short book per instrument. The stripe is the reference's "
            "contrarian signal: 60 %+ long reads bearish (red), 40 %- reads bullish "
            "(blue), the middle is neutral (grey)."
        ),
    }


# --- Retail Sent. History -----------------------------------------------------

def _store_path(symbol: str) -> Path:
    return _STORE_DIR / f"{symbol.replace('/', '_').upper()}.json"


def _load_store(symbol: str) -> dict[str, Any]:
    path = _store_path(symbol)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(payload, dict) and isinstance(payload.get("points"), list):
            return payload
    except (OSError, json.JSONDecodeError):
        pass
    return {"symbol": symbol.upper(), "points": [], "seeded_from": None}


def _save_store(symbol: str, payload: dict[str, Any]) -> None:
    path = _store_path(symbol)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError as exc:  # pragma: no cover - a failing disk must not break a page
        logger.warning("crowd history write failed for %s: %s", symbol, exc)


def seed_reference_history(symbol: str = "EURUSD") -> dict[str, Any]:
    """Load the reference window into the append-only store, once.

    The reference is the only historical print available for this book (the
    keyless feed publishes today's ratio only), so it seeds the store exactly as
    captured, once. Later sessions are appended from the live reading; a live
    reading observed on a seeded session's own date replaces that session
    (``append_live_point`` keeps one point per session), and the point is then
    labelled with the live source.
    """
    reference = _reference("retail_history")
    payload = _load_store(symbol)
    if payload["points"]:
        return payload
    payload = {
        "symbol": symbol.upper(),
        "seeded_from": reference["snapshot"],
        "seeded_symbol": reference["symbol"],
        "points": [
            {
                "date": point["date"],
                "long_pct": point["long_pct"],
                "short_pct": point["short_pct"],
                "price": point.get("price"),
                "source": REFERENCE_SOURCE,
            }
            for point in reference["points"]
        ],
    }
    _save_store(symbol, payload)
    return payload


def _observed_session(reading) -> str | None:
    """The session a reading belongs to, from the feed's own stamp.

    A reading observed on the capture's last session must land on that session;
    stamping it with the wall clock would invent a session that has not traded.
    """
    stamp = getattr(reading, "observed_at", None)
    if not stamp:
        return None
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return None


def append_live_point(symbol: str, reading, today: datetime | None = None) -> bool:
    """Record the reading's live book for ``symbol`` (idempotent per session)."""
    if reading is None or reading.long_pct is None or reading.short_pct is None:
        return False
    payload = _load_store(symbol)
    day = _observed_session(reading) or (today or datetime.now(tz=UTC)).date().isoformat()
    points = [point for point in payload["points"] if point.get("date") != day]
    points.append({
        "date": day,
        "long_pct": round(reading.long_pct, 2),
        "short_pct": round(reading.short_pct, 2),
        "price": None,
        "source": RETAIL_SOURCE,
    })
    points.sort(key=lambda point: point["date"])
    payload["points"] = points
    _save_store(symbol, payload)
    return True


def _price_series(symbol: str, dates: list[str]) -> dict[str, float]:
    """Session closes for the price line (stored daily bars, exact dates only)."""
    try:
        from data import history as history_store

        bars = history_store.load_daily_bars(symbol.upper(), limit=400) or []
    except Exception:  # noqa: BLE001 - a store read must never break a page
        return {}
    wanted = set(dates)
    return {
        str(bar.get("date"))[:10]: float(bar["close"])
        for bar in bars
        if bar.get("close") and str(bar.get("date"))[:10] in wanted
    }


def retail_history(symbol: str = "EURUSD", sessions: int = 60) -> dict[str, Any]:
    """The retail book session by session, with the price line.

    ``net_pct`` is the page's own metric: Long % − Short %.
    """
    symbol = symbol.strip().upper()
    if symbol not in LIVE_RETAIL_SYMBOLS:
        raise KeyError(symbol)
    # Only EURUSD has a reference capture; the other pairs start empty and grow
    # from their own first observation (never seeded with EURUSD's book).
    if symbol == REFERENCE_HISTORY_SYMBOL:
        seed_reference_history(symbol)
    reading = _live_readings()[0].get(symbol)
    if reading is not None:
        append_live_point(symbol, reading)
    payload = _load_store(symbol)
    if not payload["points"]:
        raise KeyError(symbol)
    points = payload["points"][-max(1, int(sessions)):]
    dates = [point["date"] for point in points]
    prices = _price_series(symbol, dates)
    rows = []
    for point in points:
        price = prices.get(point["date"], point.get("price"))
        rows.append({
            "date": point["date"],
            "long_pct": point["long_pct"],
            "short_pct": point["short_pct"],
            "net_pct": round(point["long_pct"] - point["short_pct"], 2),
            "price": price,
            "price_source": "stored daily bars" if point["date"] in prices else (
                "reference snapshot" if point.get("price") is not None else None
            ),
            "source": point.get("source"),
        })
    reference = _reference("retail_history")
    return {
        "status": "live" if any(row["source"] == RETAIL_SOURCE for row in rows) else "reference",
        "title": "Historical Retail Sentiment",
        "symbol": symbol,
        "points": rows,
        "seeded_from": payload.get("seeded_from"),
        "sessions": len(rows),
        "coverage": {
            "live_sessions": sum(1 for row in rows if row["source"] == RETAIL_SOURCE),
            "reference_sessions": sum(1 for row in rows if row["source"] == REFERENCE_SOURCE),
            "price_sessions": sum(1 for row in rows if row["price"] is not None),
        },
        "symbols": sorted(LIVE_RETAIL_SYMBOLS | {"EURUSD"}),
        "geometry": reference["geometry"],
        "legend": reference["legend"],
        "lower_legend": reference["lower_legend"],
        "source_note": (
            "One point per session. The window is seeded with the reference capture "
            "(24/08 → 21/10/2026) and grows with each live FXSSI reading; a session "
            "without an observation stays empty rather than being interpolated."
        ),
    }


# --- AAII Sentiment -----------------------------------------------------------

def aaii_sentiment(weeks: int = 26) -> dict[str, Any]:
    """The weekly AAII survey, oldest week first (the page's x axis)."""
    payload = _aaii_adapter().survey()
    rows = sorted(payload["weeks"], key=lambda row: row["week_start"])[-max(1, int(weeks)):]
    reference = _reference("aaii")
    for row in rows:
        row["spread"] = round(row["bullish"] - row["bearish"], 1)
    current = payload.get("current")
    if current is not None:
        current = {**current, "spread": round(current["bullish"] - current["bearish"], 1)}
    return {
        "status": payload["status"],
        "title": reference["title"],
        "description": reference["description"],
        "weeks": rows,
        "current": current,
        "averages": (current or {}).get("averages") or reference["averages"],
        "source": AAII_SOURCE,
        "origin": payload.get("origin"),
        "retrieved_at": payload.get("retrieved_at"),
        "method_note": payload["method_note"],
        "geometry": reference["geometry"],
        "colour_legend": [
            {"key": "bullish", "label": "Bullish", "colour": "#3f48cc"},
            {"key": "neutral", "label": "Neutral", "colour": "#d1d1d1"},
            {"key": "bearish", "label": "Bearish", "colour": "#ee6262"},
        ],
    }


def reference_snapshot(name: str) -> dict[str, Any]:
    """The frozen reference payload for a page (parity tests and offline use)."""
    return _reference(name)


def retail_reference_window(symbol: str = "EURUSD", days: int = 60) -> dict[str, Any]:
    """The reference capture alone, without touching the store (tests)."""
    reference = _reference("retail_history")
    points = reference["points"][-max(1, int(days)):]
    return {
        "symbol": reference["symbol"],
        "snapshot": reference["snapshot"],
        "points": [
            {
                "date": point["date"],
                "long_pct": point["long_pct"],
                "short_pct": point["short_pct"],
                "net_pct": round(point["long_pct"] - point["short_pct"], 2),
                "price": point.get("price"),
            }
            for point in points
        ],
    }
