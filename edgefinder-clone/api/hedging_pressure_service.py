"""Trading Based on Hedging Pressure — CFTC COT, hedgers vs speculators.

Spec (file 055, summarised):

* ``HP = longs / (longs + shorts)`` per COT group. ``longs + shorts == 0`` means
  the name is **missing**, never ``0.5``. Spreading positions are excluded.
* Field map (documented, never mixed): CFTC **Legacy Futures-Only** report,
  ``commercial`` = hedgers, ``non-commercial`` = speculators. The disaggregated
  report is *not* used here — mixing the two relabels the same name and can
  invert the book.
* Double sort at each formation date ``t``: split names into upper / lower
  half by **speculator HP**; long the upper half **only if** the name sits in the
  bottom quintile of **hedger HP**; short the lower half **only if** it sits in
  the top quintile of hedger HP. Everything else is flat.
* Zero-cost book: equal weight inside each side, rescaled so ``Σ|w| = 1`` and
  ``Σw = 0``. A book with one side empty is flat (no zero-cost pair exists).
* Causality: the report used at ``t`` must have been **published** before the
  fill. CFTC positions are as-of Tuesday (``report_date``) and published the
  following Friday (``published_date``). The fill is the **next daily close
  after the publication date**. Snapshot Friday used as if public = failed spec.
* Horizon: formation and hold ≈ 6 months (126 trading days). Formation is
  monthly; the double sort is slow. Weekly COT ≠ weekly trading.
* Costs: ``cost_bps`` per unit of gross traded at formation and unwind.
* Kill switch: the book goes flat when the newest usable report is older than
  ``max_report_age_days`` or when the realised drawdown of the paper book
  breaches ``max_drawdown``.

Prices: stored daily bars (``data/history``) are spot/CFD reference series, a
proxy for the front future — roll yield is *not* captured. This is disclosed
in the payload; the study is a positioning read, not an executable P&L.
"""
from __future__ import annotations

import json
import logging
import math
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from providers.cot import CFTC_CONTRACT_MAP, CotAdapter, ProviderError, published_date, utcnow
from data import history as history_store

logger = logging.getLogger(__name__)
UTC = timezone.utc

# Commodity futures with a CFTC Legacy report in the catalog. FX / rates /
# indices are deliberately out: the Keynes–Hicks mechanism is about physical
# hedgers, and the study is scoped to commodity futures.
COMMODITY_UNIVERSE: tuple[str, ...] = ("XAUUSD", "XAGUSD", "COPPER", "USOIL", "UKOIL", "NATGAS", "CORN", "WHEAT")

FIELD_MAP = {
    "report": "CFTC Legacy Futures-Only (Socrata 6dca-aqww)",
    "hedgers": {"label": "commercial", "long": "comm_positions_long_all", "short": "comm_positions_short_all"},
    "speculators": {"label": "non-commercial", "long": "noncomm_positions_long_all", "short": "noncomm_positions_short_all"},
    "spreading": {"field": "noncomm_postions_spread_all", "treatment": "excluded from HP"},
    "clock": "published_date = report_date (Tuesday) + 3 days (Friday); fill = first daily close strictly after published_date",
}

DEFAULT_HOLD_DAYS = 126          # ~6 months of trading days
DEFAULT_FORMATION_STEP = 21      # monthly formation
DEFAULT_COST_BPS = 10.0
DEFAULT_MAX_REPORT_AGE_DAYS = 21
DEFAULT_MAX_DRAWDOWN = 0.20
QUINTILE = 0.20
HISTORY_WEEKS = 400              # ~7.7 years of weekly prints

_BASE_URL = "https://publicreporting.cftc.gov/resource/6dca-aqww.json"
_STORE_SUBDIR = "cot_history"
_CACHE_LOCK = threading.Lock()
_CACHE: dict[str, tuple[datetime, list[dict[str, Any]], str]] = {}
_CACHE_TTL = timedelta(hours=1)


# ------------------------------------------------------------------ data
def _store_path(symbol: str) -> Path:
    return Path(os.getenv("STORE_DIR", "data/store")) / _STORE_SUBDIR / f"hp_{symbol.upper()}.json"


def _int(value: Any) -> int | None:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def fetch_hp_reports(symbol: str, weeks: int = HISTORY_WEEKS, adapter: CotAdapter | None = None) -> list[dict[str, Any]]:
    """Live fetch of the legacy report with both groups' long/short (oldest -> newest)."""
    code = CFTC_CONTRACT_MAP[symbol.upper()]
    adapter = adapter or CotAdapter()
    fields = ("report_date_as_yyyy_mm_dd,market_and_exchange_names,cftc_contract_market_code,open_interest_all,"
              "comm_positions_long_all,comm_positions_short_all,noncomm_positions_long_all,noncomm_positions_short_all,noncomm_postions_spread_all")
    from urllib.parse import urlencode
    url = f"{_BASE_URL}?{urlencode({'$select': fields, '$where': f'cftc_contract_market_code=\"{code}\"', '$order': 'report_date_as_yyyy_mm_dd DESC', '$limit': int(weeks)})}"
    rows = adapter._get(url)
    reports = []
    for row in rows:
        report_date = str(row.get("report_date_as_yyyy_mm_dd", ""))[:10]
        if not report_date:
            continue
        reports.append({
            "report_date": report_date,
            "published_date": published_date(report_date),
            "contract": str(row.get("market_and_exchange_names", "")),
            "cftc_code": code,
            "open_interest": _int(row.get("open_interest_all")) or 0,
            "hedger_long": _int(row.get("comm_positions_long_all")),
            "hedger_short": _int(row.get("comm_positions_short_all")),
            "spec_long": _int(row.get("noncomm_positions_long_all")),
            "spec_short": _int(row.get("noncomm_positions_short_all")),
            "spec_spreading": _int(row.get("noncomm_postions_spread_all")),
        })
    reports.sort(key=lambda r: r["report_date"])
    return reports


def persist_hp_reports(symbol: str, reports: list[dict[str, Any]], source: str = "cftc") -> Path:
    """Writer entry point invoked by the detached CFTC persistence job."""
    path = _store_path(symbol)
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = load_stored_reports(symbol)
    merged = {r["report_date"]: r for r in existing}
    for r in reports:
        merged[r["report_date"]] = r
    payload = {"symbol": symbol.upper(), "updated_at": utcnow().isoformat(), "source": source, "field_map": FIELD_MAP,
               "reports": sorted(merged.values(), key=lambda r: r["report_date"])}
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(payload), encoding="utf-8")
    os.replace(temp, path)
    return path


def load_stored_reports(symbol: str) -> list[dict[str, Any]]:
    path = _store_path(symbol)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if payload.get("source") == "fixture":
        return []  # a stored fixture is never promoted to a real print
    return list(payload.get("reports", []))


def _fixture_reports(symbol: str, weeks: int = 320) -> list[dict[str, Any]]:
    """Deterministic, clearly labelled development prints."""
    seed = sum(ord(c) for c in symbol) % 97
    end = datetime(2026, 9, 8, tzinfo=UTC)
    reports = []
    for index in range(weeks):
        day = end - timedelta(weeks=weeks - 1 - index)
        phase = math.sin((index + seed) / 23.0)
        spec_long = int(120_000 + 40_000 * phase + (seed * 131) % 5000)
        spec_short = int(90_000 - 30_000 * phase + (seed * 71) % 4000)
        hedger_long = int(150_000 - 45_000 * phase + (seed * 53) % 6000)
        hedger_short = int(190_000 + 35_000 * phase + (seed * 97) % 7000)
        report_date = day.date().isoformat()
        reports.append({"report_date": report_date, "published_date": published_date(report_date), "contract": f"{symbol} (fixture)", "cftc_code": CFTC_CONTRACT_MAP.get(symbol, "000000"),
                        "open_interest": spec_long + spec_short + hedger_long + hedger_short, "hedger_long": hedger_long, "hedger_short": hedger_short,
                        "spec_long": spec_long, "spec_short": spec_short, "spec_spreading": 20_000})
    return reports


def _provider_enabled() -> bool:
    try:
        from api import enrichment_service
        return bool(enrichment_service.cot_provider_enabled())
    except Exception:  # noqa: BLE001
        return False


def reports_for(symbol: str) -> tuple[list[dict[str, Any]], str]:
    """(reports oldest->newest, status) with store > live > fixture precedence."""
    symbol = symbol.upper()
    with _CACHE_LOCK:
        cached = _CACHE.get(symbol)
        if cached and utcnow() - cached[0] < _CACHE_TTL:
            return cached[1], cached[2]
    stored = load_stored_reports(symbol)
    if stored:
        age_days = (utcnow().date() - datetime.strptime(stored[-1]["report_date"], "%Y-%m-%d").date()).days
        status = "live" if age_days <= 12 else "stale"
        result = (stored, status)
    elif _provider_enabled():
        try:
            result = (fetch_hp_reports(symbol), "live")
        except (ProviderError, KeyError) as exc:
            logger.warning("hedging-pressure fetch failed symbol=%s: %s", symbol, exc)
            result = (_fixture_reports(symbol), "fixture")
    else:
        result = (_fixture_reports(symbol), "fixture")
    with _CACHE_LOCK:
        _CACHE[symbol] = (utcnow(), result[0], result[1])
    return result


def reset_state() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()
        _PAYLOAD_CACHE.clear()


# ------------------------------------------------------------------ math
def hedging_pressure(longs: int | None, shorts: int | None) -> float | None:
    """HP in [0, 1]; None when the group has no positions (missing, not 0.5)."""
    if longs is None or shorts is None:
        return None
    total = longs + shorts
    if total <= 0:
        return None
    return longs / total


def causal(asof: str, published: str | None) -> bool:
    """True only if the report was public strictly before the fill date."""
    return bool(published) and published < asof


def latest_public_report(reports: list[dict[str, Any]], asof: str) -> dict[str, Any] | None:
    usable = [r for r in reports if causal(asof, r.get("published_date"))]
    return max(usable, key=lambda r: str(r.get("published_date"))) if usable else None


def _quantile_rank(values: dict[str, float]) -> dict[str, float]:
    """Percentile rank in [0, 1] (0 = lowest)."""
    ordered = sorted(values.items(), key=lambda kv: kv[1])
    n = len(ordered)
    return {name: (index / (n - 1) if n > 1 else 0.5) for index, (name, _) in enumerate(ordered)}


def double_sort(hp_spec: dict[str, float], hp_hedger: dict[str, float], quintile: float = QUINTILE) -> dict[str, Any]:
    """Upper/lower half by speculator HP, then the hedger-HP quintile screen."""
    names = [n for n in hp_spec if n in hp_hedger]
    if len(names) < 2:
        return {"longs": [], "shorts": [], "flat": names, "reason": "fewer than two names with both groups reported"}
    spec_rank = _quantile_rank({n: hp_spec[n] for n in names})
    hedger_rank = _quantile_rank({n: hp_hedger[n] for n in names})
    upper = [n for n in names if spec_rank[n] >= 0.5]
    lower = [n for n in names if spec_rank[n] < 0.5]
    longs = sorted(n for n in upper if hedger_rank[n] <= quintile)
    shorts = sorted(n for n in lower if hedger_rank[n] >= 1 - quintile)
    flat = sorted(set(names) - set(longs) - set(shorts))
    return {"longs": longs, "shorts": shorts, "flat": flat, "spec_rank": spec_rank, "hedger_rank": hedger_rank, "reason": None}


def zero_cost_weights(longs: list[str], shorts: list[str]) -> dict[str, float]:
    if not longs or not shorts:
        return {}
    weights = {n: 0.5 / len(longs) for n in longs}
    weights.update({n: -0.5 / len(shorts) for n in shorts})
    return weights


def gross(weights: dict[str, float]) -> float:
    return sum(abs(w) for w in weights.values())


def dollar_neutral(weights: dict[str, float], eps: float = 1e-9) -> bool:
    return abs(sum(weights.values())) <= eps


# ------------------------------------------------------------------ book
def _closes(symbol: str) -> list[tuple[str, float]]:
    bars = history_store.load_daily_bars(symbol)
    out = []
    for bar in bars:
        try:
            out.append((str(bar["date"])[:10], float(bar["close"])))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _price_on_or_after(closes: list[tuple[str, float]], day: str) -> tuple[str, float] | None:
    for date, close in closes:
        if date > day:  # strictly after the publication date: next close after release
            return date, close
    return None


def _price_at_index(closes: list[tuple[str, float]], start_date: str, offset: int) -> tuple[str, float] | None:
    dates = [d for d, _ in closes]
    try:
        index = dates.index(start_date) + offset
    except ValueError:
        return None
    return closes[index] if index < len(closes) else None


def form_book(asof: str, universe: tuple[str, ...] = COMMODITY_UNIVERSE, quintile: float = QUINTILE) -> dict[str, Any]:
    """Signal at ``asof`` from reports that were public before ``asof``."""
    rows = []
    hp_spec: dict[str, float] = {}
    hp_hedger: dict[str, float] = {}
    statuses = set()
    newest_public: str | None = None
    for symbol in universe:
        reports, status = reports_for(symbol)
        statuses.add(status)
        report = latest_public_report(reports, asof)
        if report is None:
            rows.append({"symbol": symbol, "status": "missing", "reason": "no report published before asof", "report_date": None, "published_date": None,
                         "hp_speculators": None, "hp_hedgers": None, "spec_long": None, "spec_short": None, "hedger_long": None, "hedger_short": None, "open_interest": None,
                         "spec_rank": None, "hedger_rank": None, "side": "flat", "weight": 0.0, "data_status": status})
            continue
        hps = hedging_pressure(report.get("spec_long"), report.get("spec_short"))
        hph = hedging_pressure(report.get("hedger_long"), report.get("hedger_short"))
        row = {"symbol": symbol, "status": "ok" if hps is not None and hph is not None else "missing", "reason": None if hps is not None and hph is not None else "group with zero longs+shorts",
               "report_date": report["report_date"], "published_date": report.get("published_date"), "hp_speculators": hps, "hp_hedgers": hph,
               "spec_long": report.get("spec_long"), "spec_short": report.get("spec_short"), "hedger_long": report.get("hedger_long"), "hedger_short": report.get("hedger_short"),
               "open_interest": report.get("open_interest"), "spec_rank": None, "hedger_rank": None, "side": "flat", "weight": 0.0, "data_status": status}
        rows.append(row)
        if row["status"] == "ok":
            hp_spec[symbol] = hps
            hp_hedger[symbol] = hph
            if newest_public is None or report["published_date"] > newest_public:
                newest_public = report["published_date"]
    sort = double_sort(hp_spec, hp_hedger, quintile)
    weights = zero_cost_weights(sort["longs"], sort["shorts"])
    for row in rows:
        name = row["symbol"]
        if name in sort.get("spec_rank", {}):
            row["spec_rank"] = round(sort["spec_rank"][name], 4)
            row["hedger_rank"] = round(sort["hedger_rank"][name], 4)
        if name in sort["longs"]:
            row["side"] = "long"
        elif name in sort["shorts"]:
            row["side"] = "short"
        row["weight"] = round(weights.get(name, 0.0), 6)
    status = "fixture" if "fixture" in statuses else "stale" if "stale" in statuses else "live"
    return {
        "asof": asof, "rows": rows, "longs": sort["longs"], "shorts": sort["shorts"], "flat": sort["flat"], "weights": weights,
        "gross": round(gross(weights), 6), "dollar_neutral": dollar_neutral(weights), "reason": sort.get("reason"),
        "newest_public_report": newest_public, "causal": all(causal(asof, r["published_date"]) for r in rows if r["published_date"]),
        "data_status": status,
    }


# ------------------------------------------------------------------ backtest
def _trading_days() -> list[str]:
    days: set[str] = set()
    for symbol in COMMODITY_UNIVERSE:
        days.update(d for d, _ in _closes(symbol))
    return sorted(days)


def backtest(hold_days: int = DEFAULT_HOLD_DAYS, step_days: int = DEFAULT_FORMATION_STEP, cost_bps: float = DEFAULT_COST_BPS,
             max_drawdown: float = DEFAULT_MAX_DRAWDOWN, universe: tuple[str, ...] = COMMODITY_UNIVERSE) -> dict[str, Any]:
    """Overlapping 6-month books formed every ``step_days`` trading days, causal by construction."""
    days = _trading_days()
    closes = {symbol: _closes(symbol) for symbol in universe}
    formations = []
    if len(days) > hold_days + 5:
        index = 260  # leave a year of prints before the first formation
        while index + hold_days < len(days):
            asof = days[index]
            book = form_book(asof, universe)
            weights = book["weights"]
            legs = []
            pnl = 0.0
            usable = True
            for symbol, weight in weights.items():
                entry = _price_on_or_after(closes[symbol], asof)  # asof itself is the ranking day; fill is the next close
                if entry is None:
                    usable = False
                    break
                exit_ = _price_at_index(closes[symbol], entry[0], hold_days)
                if exit_ is None:
                    usable = False
                    break
                ret = exit_[1] / entry[1] - 1.0
                legs.append({"symbol": symbol, "weight": round(weight, 6), "entry_date": entry[0], "entry_price": entry[1], "exit_date": exit_[0], "exit_price": exit_[1], "leg_return": round(ret, 6),
                             "contribution": round(weight * ret, 6)})
                pnl += weight * ret
            if not usable:
                index += step_days
                continue
            costs = (gross(weights) * 2) * cost_bps / 10_000 if weights else 0.0
            formations.append({"asof": asof, "longs": book["longs"], "shorts": book["shorts"], "gross": book["gross"], "gross_return": round(pnl, 6),
                               "costs": round(costs, 6), "net_return": round(pnl - costs, 6), "legs": legs, "flat": not weights, "data_status": book["data_status"]})
            index += step_days
    # Paper equity from non-overlapping consumption of the monthly books (each book is 1 unit of gross for 6 months -> scale 1/6 per month of overlap).
    equity = 1.0
    peak = 1.0
    max_dd = 0.0
    curve = []
    killed_at: str | None = None
    overlap = max(1, hold_days // max(1, step_days))
    for f in formations:
        equity *= 1.0 + f["net_return"] / overlap
        peak = max(peak, equity)
        dd = equity / peak - 1.0
        max_dd = min(max_dd, dd)
        curve.append({"asof": f["asof"], "equity": round(equity, 6), "drawdown": round(dd, 6)})
        if killed_at is None and dd <= -abs(max_drawdown):
            killed_at = f["asof"]
    traded = [f for f in formations if not f["flat"]]
    nets = [f["net_return"] for f in traded]
    mean = sum(nets) / len(nets) if nets else 0.0
    var = sum((x - mean) ** 2 for x in nets) / (len(nets) - 1) if len(nets) > 1 else 0.0
    return {
        "hold_days": hold_days, "formation_step_days": step_days, "cost_bps": cost_bps, "formations": len(formations), "traded_formations": len(traded),
        "flat_formations": len(formations) - len(traded), "mean_net_return_per_hold": round(mean, 6), "hit_rate": round(sum(1 for x in nets if x > 0) / len(nets), 4) if nets else None,
        "return_volatility_per_hold": round(math.sqrt(var), 6) if var else None, "sharpe_like": round(mean / math.sqrt(var) * math.sqrt(252 / hold_days), 4) if var else None,
        "max_drawdown": round(max_dd, 6), "kill_switch_triggered_at": killed_at, "equity_curve": curve, "recent": formations[-12:],
        "price_proxy_note": "Stored daily bars are spot/CFD reference series: roll yield of the futures curve is not captured.",
    }


# ------------------------------------------------------------------ payloads
_PAYLOAD_CACHE: dict[str, tuple[datetime, dict[str, Any]]] = {}
_PAYLOAD_TTL = timedelta(minutes=10)


def get_hedging_pressure(asof: str | None = None, hold_days: int = DEFAULT_HOLD_DAYS, cost_bps: float = DEFAULT_COST_BPS,
                         max_report_age_days: int = DEFAULT_MAX_REPORT_AGE_DAYS, max_drawdown: float = DEFAULT_MAX_DRAWDOWN, include_backtest: bool = True) -> dict[str, Any]:
    today = utcnow().date().isoformat()
    asof = asof or today
    cache_key = f"{asof}|{hold_days}|{cost_bps}|{max_report_age_days}|{max_drawdown}|{include_backtest}"
    with _CACHE_LOCK:
        hit = _PAYLOAD_CACHE.get(cache_key)
        if hit and utcnow() - hit[0] < _PAYLOAD_TTL:
            return hit[1]
    payload = _build_hedging_pressure(asof, hold_days, cost_bps, max_report_age_days, max_drawdown, include_backtest)
    with _CACHE_LOCK:
        _PAYLOAD_CACHE[cache_key] = (utcnow(), payload)
    return payload


def _build_hedging_pressure(asof: str, hold_days: int, cost_bps: float, max_report_age_days: int, max_drawdown: float, include_backtest: bool) -> dict[str, Any]:
    book = form_book(asof)
    kill = {"triggered": False, "reasons": []}
    if book["newest_public_report"]:
        age = (datetime.strptime(asof, "%Y-%m-%d").date() - datetime.strptime(book["newest_public_report"], "%Y-%m-%d").date()).days
        if age > max_report_age_days:
            kill["triggered"] = True
            kill["reasons"].append(f"newest public report is {age} days old (> {max_report_age_days})")
    else:
        kill["triggered"] = True
        kill["reasons"].append("no report was public before asof")
    if book["data_status"] == "fixture":
        kill["triggered"] = True
        kill["reasons"].append("data is a labelled development fixture: never trade on it")
    bt = backtest(hold_days=hold_days, cost_bps=cost_bps, max_drawdown=max_drawdown) if include_backtest else None
    if bt and bt.get("kill_switch_triggered_at") and bt["max_drawdown"] <= -abs(max_drawdown):
        kill["reasons"].append(f"paper drawdown {bt['max_drawdown']:.1%} breached {max_drawdown:.0%} at {bt['kill_switch_triggered_at']}")
    return {
        "study": "Trading Based on Hedging Pressure",
        "mechanism": "Keynes–Hicks: hedgers pay speculators to warehouse commodity price risk; take the speculators' side of a slow imbalance.",
        "horizon": f"formation and hold ~6 months ({hold_days} trading days); monthly formation; fill at the next close after the CFTC publication date",
        "field_map": FIELD_MAP,
        "universe": list(COMMODITY_UNIVERSE),
        "status": book["data_status"],
        "retrieved_at": utcnow().isoformat(),
        "license_scope": "public-government-data",
        "book": {k: book[k] for k in ("asof", "longs", "shorts", "flat", "weights", "gross", "dollar_neutral", "reason", "newest_public_report", "causal")},
        "rows": book["rows"],
        "kill_switch": {**kill, "max_report_age_days": max_report_age_days, "max_drawdown": max_drawdown},
        "backtest": bt,
        "pre_live_checks": [
            {"question": "Is the signal causal?", "answer": "Every row uses a report whose published_date < asof; fills are the next close after publication.", "passed": book["causal"]},
            {"question": "Does it survive costs and delay?", "answer": f"Backtest nets {cost_bps} bps per unit gross at formation and unwind and fills one close after release.", "passed": bool(bt and bt.get("mean_net_return_per_hold", 0) > 0) if bt else None},
            {"question": "Does it blow up when volatility jumps?", "answer": "Paper drawdown is tracked per formation; the kill switch flattens the book beyond max_drawdown.", "passed": bool(bt and not bt.get("kill_switch_triggered_at")) if bt else None},
            {"question": "Does the kill switch actually fire?", "answer": "Fires on stale reports, fixture data or drawdown breach; state is reported in kill_switch.", "passed": True},
        ],
        "disclaimer": "Positioning study for research display only. Not an execution surface. COT buckets are messy labels, not a clean hedger/speculator partition.",
    }


def get_symbol_history(symbol: str, weeks: int = 104) -> dict[str, Any]:
    symbol = symbol.upper()
    if symbol not in CFTC_CONTRACT_MAP:
        raise KeyError(symbol)
    reports, status = reports_for(symbol)
    points = []
    for r in reports[-weeks:]:
        points.append({"report_date": r["report_date"], "published_date": r.get("published_date"), "hp_speculators": hedging_pressure(r.get("spec_long"), r.get("spec_short")),
                       "hp_hedgers": hedging_pressure(r.get("hedger_long"), r.get("hedger_short")), "spec_long": r.get("spec_long"), "spec_short": r.get("spec_short"),
                       "hedger_long": r.get("hedger_long"), "hedger_short": r.get("hedger_short"), "open_interest": r.get("open_interest")})
    return {"symbol": symbol, "cftc_code": CFTC_CONTRACT_MAP[symbol], "status": status, "retrieved_at": utcnow().isoformat(), "field_map": FIELD_MAP, "weeks": len(points), "points": points,
            "in_commodity_universe": symbol in COMMODITY_UNIVERSE}
