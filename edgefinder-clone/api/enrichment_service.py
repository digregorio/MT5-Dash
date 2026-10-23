"""Phase 5 composition layer: history, seasonality, positioning, derived views.

Fixture-first everywhere: COT is the first enrichment module with a real free
provider (CFTC public data — no key); everything else serves deterministic
labeled fixtures until its approved source is connected. No module ever
invents a value: missing stays missing (DATA_SPEC §4).
"""
from __future__ import annotations

import json
import logging
import math
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock

import config
from data import history as history_store
from providers.cot import DISAGG_REPORT_NAME, CFTC_CONTRACT_MAP, CotAdapter, DisaggregatedCotAdapter, ProviderError, fill_net_change_pct

logger = logging.getLogger(__name__)
UTC = timezone.utc

_FIXTURE_RETRIEVED_AT = datetime(2026, 9, 7, 14, 30, tzinfo=UTC)

_COT: CotAdapter | None = None
_COT_PROBE_OK: bool | None = None

# CFTC publishes weekly; an hour of cache keeps a cross-asset read from paying
# one round-trip per mapped contract on every render.
_COT_TTL_SECONDS = 3600
_COT_CACHE: dict[str, tuple[datetime, dict]] = {}
_COT_LOCK = Lock()
_DISAGG: DisaggregatedCotAdapter | None = None
_DISAGG_PROBE_OK: bool | None = None

# Real-yield inputs live in the approved macro catalog (Phase 4).
NOMINAL_SERIES = "DGS10"
BREAKEVEN_SERIES = "T10YIE"

# Carry-scanner universe: canonical symbols with an explicit carry decomposition
# (US policy rate minus local policy rate). Rates are labeled fixture values
# until an approved rates source is connected; the decomposition is derived.
CARRY_UNIVERSE: dict[str, dict[str, float | str]] = {
    "AUDUSD": {"policy_rate": 3.85, "us_rate": 4.125},
    "USDJPY": {"policy_rate": 0.50, "us_rate": 4.125},
    "EURUSD": {"policy_rate": 2.15, "us_rate": 4.125},
    "GBPUSD": {"policy_rate": 4.00, "us_rate": 4.125},
    "USDCAD": {"policy_rate": 2.25, "us_rate": 4.125},
    "NZDUSD": {"policy_rate": 3.25, "us_rate": 4.125},
    "USDCHF": {"policy_rate": 0.00, "us_rate": 4.125},
    "XAUUSD": {"policy_rate": 0.00, "us_rate": 4.125},
}


def cot_provider_enabled() -> bool:
    """COT is enabled when the CFTC public endpoint answers for the mapped contract."""
    return _cot_adapter() is not None


def _cot_adapter() -> CotAdapter | None:
    """Build the COT adapter once, gated by one cheap availability probe.

    The probe result is cached for the process lifetime: the CFTC dataset is
    weekly, so re-probing every request would only burn latency.
    """
    global _COT, _COT_PROBE_OK
    if _COT is not None:
        return _COT
    if _COT_PROBE_OK is False:
        return None
    try:
        _probe_cftc("XAUUSD")
        _COT_PROBE_OK = True
        _COT = CotAdapter(retry_attempts=config.RETRY_ATTEMPTS)
        return _COT
    except ProviderError as exc:
        logger.warning("cot provider unavailable: %s", exc.code)
        _COT_PROBE_OK = False
        return None


def _probe_cftc(symbol: str) -> None:
    from providers.cot import probe_cot_availability

    code = CFTC_CONTRACT_MAP[symbol]
    payload = probe_cot_availability(code)
    if not payload:
        raise ProviderError("empty_result", "CFTC probe returned no rows")


def reset_cot_state() -> None:
    """Test hook: forget cached probe/adapter state and cached reports."""
    global _COT, _COT_PROBE_OK, _DISAGG, _DISAGG_PROBE_OK
    _COT = None
    _COT_PROBE_OK = None
    _DISAGG = None
    _DISAGG_PROBE_OK = None
    with _COT_LOCK:
        _COT_CACHE.clear()


def _disagg_adapter() -> DisaggregatedCotAdapter | None:
    """Same probe-gated lazy build as the Legacy adapter, for its own dataset."""
    global _DISAGG, _DISAGG_PROBE_OK
    if _DISAGG is not None:
        return _DISAGG
    if _DISAGG_PROBE_OK is False:
        return None
    try:
        from providers.cot import probe_disaggregated_availability

        probe_disaggregated_availability(CFTC_CONTRACT_MAP["XAUUSD"])
        _DISAGG_PROBE_OK = True
        _DISAGG = DisaggregatedCotAdapter(retry_attempts=config.RETRY_ATTEMPTS)
        return _DISAGG
    except ProviderError as exc:
        logger.warning("cot disaggregated unavailable: %s", exc.code)
        _DISAGG_PROBE_OK = False
        return None


# --- COT Disaggregated (managed money) -----------------------------------------

def get_cot_disaggregated(symbol: str, report_count: int = 26) -> dict:
    """Disaggregated report with its own explicit source label, fixture fallback."""
    symbol_upper = symbol.upper()
    if symbol_upper not in CFTC_CONTRACT_MAP:
        raise KeyError(symbol_upper)
    adapter = _disagg_adapter()
    if adapter is not None:
        try:
            payload = adapter.fetch(symbol_upper, report_count=report_count)
            payload.update({
                "status": "live",
                "mapping_confirmed": True,
                "mapping_note": None,
                "license_scope": "public-government-data",
            })
            return payload
        except ProviderError as exc:
            logger.warning("cot disaggregated fetch failed symbol=%s code=%s", symbol_upper, exc.code)
    return _fixture_cot_disaggregated(symbol_upper, report_count)


def _fixture_cot_disaggregated(symbol: str, report_count: int) -> dict:
    """Labeled fixture for the Disaggregated report (same shape as live)."""
    seed = sum(ord(char) * (index + 5) for index, char in enumerate(symbol))
    open_interest, mm_long_base, mm_short_base = 480_000, 140_000, 30_000
    reports: list[dict] = []
    end = datetime.now(tz=UTC).replace(hour=16, minute=0, second=0, microsecond=0)
    if end > datetime.now(tz=UTC):
        end -= timedelta(days=1)
    while end.weekday() >= 5:
        end -= timedelta(days=1)
    for index in range(report_count):
        mm_long = mm_long_base + ((seed + index * 41) % 12_000 - 6_000)
        mm_short = mm_short_base + ((seed + index * 59) % 8_000 - 4_000)
        net = mm_long - mm_short
        oi = open_interest + (index * 131) % 3_000
        reports.append({
            "report_date": (end - timedelta(weeks=index)).date().isoformat(),
            "contract": f"{symbol} fixture contract",
            "cftc_code": CFTC_CONTRACT_MAP[symbol],
            "open_interest": oi,
            "managed_money_long": mm_long,
            "managed_money_short": mm_short,
            "managed_money_spread": 20_000 + (index * 17) % 4_000,
            "net_managed_money": net,
            "mm_long_share_pct": round(mm_long / oi * 100, 2),
            "producer_long": 174_000 + (index * 23) % 2_000,
            "swap_long": 18_000 + (index * 31) % 1_500,
            "other_long": 110_000 + (index * 37) % 2_500,
        })
    fill_net_change_pct(reports, "net_managed_money")
    return {
        "symbol": symbol,
        "cftc_code": CFTC_CONTRACT_MAP[symbol],
        "contract_name": f"{symbol} development fixture contract",
        "source": DISAGG_REPORT_NAME,
        "retrieved_at": _FIXTURE_RETRIEVED_AT.isoformat(),
        "status": "fixture",
        "mapping_confirmed": False,
        "mapping_note": "Contract mapping exists, but the live Disaggregated fetch failed; values are labeled fixture — never present them as official COT prints.",
        "license_scope": "internal-development",
        "reports": reports,
    }


# --- COT Trends / Velocity (derived from history) --------------------------------

def get_cot_trends(symbol: str, report_count: int = 26) -> dict:
    """Trend view of the net managed-money series: WoW delta, average, extremes.

    Derived data: every value is computed from the stored/fetched report
    history — nothing is a vendor number. Weeks without history are not
    extrapolated.
    """
    disagg = get_cot_disaggregated(symbol, report_count=max(report_count, 13))
    reports = list(disagg["reports"])  # newest first
    nets = [report["net_managed_money"] for report in reports]
    if not nets:
        raise KeyError(symbol)
    newest, oldest = nets[0], nets[-1]
    wow_delta = newest - nets[1] if len(nets) > 1 else None
    window = min(len(nets), 8)
    avg_8w = round(sum(nets[:window]) / window)
    trend_direction = "rising" if wow_delta is not None and wow_delta > 0 else "falling" if wow_delta is not None else "unknown"
    return {
        "symbol": disagg["symbol"],
        "status": disagg["status"],
        "source": disagg["source"],
        "retrieved_at": disagg["retrieved_at"],
        "report_date": reports[0]["report_date"],
        "net_latest": newest,
        "net_wow_delta": wow_delta,
        "net_wow_delta_pct": reports[0].get("net_change_pct"),
        "net_avg_8w": avg_8w,
        "net_max": max(nets),
        "net_min": min(nets),
        "net_range": max(nets) - min(nets),
        "trend_direction": trend_direction,
        "series": [
            {"report_date": report["report_date"], "net_managed_money": report["net_managed_money"]}
            for report in reports
        ],
        "derivation_note": "Derived from the Disaggregated report history: WoW delta, 8-week average, and extremes. Trend-following vs contrarian interpretation is not decided.",
    }


def get_cot_velocity(symbol: str, report_count: int = 26) -> dict:
    """Velocity of positioning: weekly net change and its 4-week smoothed slope.

    Velocity = absolute weekly change in net managed-money contracts (not a
    percentage), plus the mean of the last four weekly changes. A stable
    normalization is deliberately NOT invented (PAGES_AUDIT page 11).
    """
    disagg = get_cot_disaggregated(symbol, report_count=max(report_count, 6))
    reports = list(disagg["reports"])
    if len(reports) < 2:
        raise KeyError(symbol)
    weekly_changes = []
    for newer, older in zip(reports, reports[1:]):
        weekly_changes.append({
            "report_date": newer["report_date"],
            "delta": newer["net_managed_money"] - older["net_managed_money"],
        })
    latest_delta = weekly_changes[0]["delta"]
    smoothed = round(sum(change["delta"] for change in weekly_changes[:4]) / min(4, len(weekly_changes)))
    velocity_direction = "accelerating_long" if latest_delta > 0 and smoothed > 0 else "accelerating_short" if latest_delta < 0 and smoothed < 0 else "decelerating"
    return {
        "symbol": disagg["symbol"],
        "status": disagg["status"],
        "source": disagg["source"],
        "retrieved_at": disagg["retrieved_at"],
        "report_date": reports[0]["report_date"],
        "latest_weekly_delta": latest_delta,
        "smoothed_4w_delta": smoothed,
        "velocity_direction": velocity_direction,
        "max_abs_weekly_delta": max(abs(change["delta"]) for change in weekly_changes),
        "series": weekly_changes,
        "derivation_note": "Velocity = weekly change in net managed-money contracts, with a 4-week mean. Units are contracts/week; no invented normalization.",
    }


# --- Phase 5 wave 3: trade ideas and scenario backtests ------------------------

IDEA_FACTORS: dict[str, dict[str, str]] = {
    "technical_trend": {"label": "Technical trend", "bull_requirement": "bullish factor (normalized > 0)", "bear_requirement": "bearish factor (normalized < 0)"},
    "momentum": {"label": "Momentum", "bull_requirement": "positive momentum factor", "bear_requirement": "negative momentum factor"},
    "macro_context": {"label": "Macro context", "bull_requirement": "supportive macro factor (normalized > 0)", "bear_requirement": "unsupportive macro factor (normalized < 0)"},
}


def get_trade_idea(symbol: str) -> dict:
    """Rules-based, transparent trade idea — a read of the current scorecard.

    NOT a recommendation: the idea states which conditions are met right now
    (factors from the current overview). No target, stop, or position size is
    ever generated (the reference product shows none without user inputs).
    """
    from api.catalog import ASSETS, build_asset_overview

    asset = next((item for item in ASSETS if item["symbol"].upper() == symbol.upper()), None)
    if asset is None:
        raise KeyError(symbol)
    overview = build_asset_overview(asset)
    score = overview["score"]
    factors = {factor["key"]: factor for factor in score["factors"]}
    conditions: list[dict] = []
    bull_count = 0
    bear_count = 0
    for key, meta in IDEA_FACTORS.items():
        factor = factors.get(key)
        value = factor.get("normalized_value") if factor else None
        if value is None:
            conditions.append({"factor": meta["label"], "requirement": "factor available", "current": "missing — excluded, never treated as neutral", "met": False})
            continue
        if value > 0:
            bull_count += 1
            conditions.append({"factor": meta["label"], "requirement": meta["bull_requirement"], "current": f"+{value:.2f}", "met": True})
        elif value < 0:
            bear_count += 1
            conditions.append({"factor": meta["label"], "requirement": meta["bear_requirement"], "current": f"{value:.2f}", "met": True})
        else:
            conditions.append({"factor": meta["label"], "requirement": "directional factor (non-zero)", "current": "flat (0)", "met": False})
    if bull_count >= 2 and bull_count > bear_count:
        idea_state, direction = "aligned_bullish", "bullish_context"
    elif bear_count >= 2 and bear_count > bull_count:
        idea_state, direction = "aligned_bearish", "bearish_context"
    elif bull_count or bear_count:
        idea_state, direction = "mixed", "mixed_context"
    else:
        idea_state, direction = "no_signal", "no_directional_context"
    headlines = {
        "aligned_bullish": "Factors align constructive — context supports a bullish read",
        "aligned_bearish": "Factors align unfavorable — context supports a bearish read",
        "mixed": "Factors disagree — context is mixed, no alignment",
        "no_signal": "No directional signal — all factors flat or missing",
    }
    return {
        "symbol": asset["symbol"],
        "generated_at": datetime.now(tz=UTC).isoformat(),
        "status": "live",
        "idea_state": idea_state,
        "direction": direction,
        "headline": headlines[idea_state],
        "conditions": conditions,
        "context": {
            "composite_score": score["score"],
            "completeness": score["completeness"],
            "bull_factors": bull_count,
            "bear_factors": bear_count,
            "quote_status": overview["quote"]["status"],
        },
        "not_advice_note": "A transparent rules-based read of the current scorecard. Not advice, no forecast, no target/stop/size — conditions either hold or do not.",
    }


SCENARIOS: dict[str, dict] = {
    "trend_continuation": {
        "label": "Trend continuation (score >= +5)",
        "trigger": lambda snapshots: [index for index, point in enumerate(snapshots) if (point["score"] or -99) >= 5],
        "description": "After days where the composite score reached +5 or higher, what did price do next?",
    },
    "score_reversal": {
        "label": "Score reversal (score <= -5)",
        "trigger": lambda snapshots: [index for index, point in enumerate(snapshots) if (point["score"] or 99) <= -5],
        "description": "After days where the composite score reached -5 or lower, what did price do next?",
    },
}


def get_scenario_backtest(symbol: str, scenario: str, horizons: tuple[int, ...] = (5, 10, 20)) -> dict:
    """Deterministic replay of a scenario over the stored daily sample.

    Uses only data up to each trigger day (no look-ahead) and the stored
    daily closes. Outcome = close change over the horizon after the trigger.
    Non-executable language by design: rates, not recommendations.
    """
    if scenario not in SCENARIOS:
        raise KeyError(scenario)
    sample = history_store.daily_sample(symbol, min_rows=40)
    if sample is None:
        raise KeyError(f"no_daily_sample:{symbol}")
    rows = sample["rows"]  # [(timestamp, close)] oldest → newest
    closes = [close for _, close in rows]
    timestamps = [ts.date().isoformat() for ts, _ in rows]
    source = sample["source"]
    # Reconstruct an indicative daily score series from the same price sample
    # (deterministic, derived): 10-day return momentum mapped onto the score
    # scale. Historical scores were not snapshotted per-day before Phase 5, so
    # the replay is explicitly derived — labeled in methodology_note.
    momentum: list[float | None] = []
    for index in range(len(closes)):
        if index < 10:
            momentum.append(None)
            continue
        ret = (closes[index] / closes[index - 10] - 1) * 100
        momentum.append(max(-10.0, min(10.0, ret)))
    snapshots = [{"score": value} for value in momentum]
    trigger_indexes = [index for index in SCENARIOS[scenario]["trigger"](snapshots) if index is not None]
    max_horizon = max(horizons)
    # Exclude triggers without full forward data (no partial windows, no
    # look-ahead): each observation uses closes up to trigger + horizon only.
    usable = [index for index in trigger_indexes if index + max_horizon < len(closes) and index >= 10]
    outcomes: list[dict] = []
    for horizon in horizons:
        changes = [
            (closes[index + horizon] / closes[index] - 1) * 100
            for index in usable
        ]
        if changes:
            sorted_changes = sorted(changes)
            median = sorted_changes[len(sorted_changes) // 2]
            outcomes.append({
                "label": f"+{horizon}d forward return",
                "horizon_bars": horizon,
                "hit_rate_pct": round(100 * sum(1 for value in changes if value > 0) / len(changes), 1),
                "median_outcome_pct": round(median, 3),
                "best_outcome_pct": round(max(changes), 3),
                "worst_outcome_pct": round(min(changes), 3),
                "observations": len(changes),
            })
        else:
            outcomes.append({
                "label": f"+{horizon}d forward return",
                "horizon_bars": horizon,
                "hit_rate_pct": None,
                "median_outcome_pct": None,
                "best_outcome_pct": None,
                "worst_outcome_pct": None,
                "observations": 0,
                "missing_reason": "no trigger had a full forward window in the stored sample",
            })
    start = timestamps[usable[0]] if usable else None
    end = timestamps[usable[-1]] if usable else timestamps[-1]
    return {
        "symbol": symbol.upper(),
        "scenario": SCENARIOS[scenario]["label"],
        "generated_at": datetime.now(tz=UTC).isoformat(),
        "status": "live" if source in {"provider", "provider_cache"} else "fixture",
        "sample_size": len(usable),
        "sample_window": f"{start or '—'} → {end} ({len(closes)} stored closes, source: {source})",
        "outcomes": outcomes,
        "methodology_note": (
            "Deterministic replay over stored daily closes. Trigger score is derived "
            "(10-day return mapped to the −10..+10 scale) because per-day score "
            "snapshots predate the history store; no look-ahead: each outcome uses "
            "only closes up to trigger + horizon. Non-executable: rates, not advice."
        ),
        "limitations": [
            "Derived trigger proxy — not the historical composite score (snapshots only exist since the history store).",
            "Overlapping horizons: observations are not independent events.",
            "No transaction costs, slippage, or funding assumptions are modeled.",
            "Past co-movement never implies a forecast; small samples widen ranges.",
        ],
    }

# --- Score History -------------------------------------------------------------

SCORE_BASIS = (
    "EdgeFinder score = the Top Setups row of the instrument (Σ of its 18 marks), stored "
    "when the worker records the session; one point per UTC day (the last snapshot of "
    "that day). The edgefinder-v0 composite travels beside it as `score` for the legacy "
    "context view only."
)


def daily_reference_scores(entries: list[dict], days: int | None = None) -> list[dict]:
    """One EdgeFinder score per session: the last stored snapshot of each UTC day.

    The same series feeds every "score over time" chart (Forex Scorecard, Asset
    Scorecard, Score History); a session without a stored reference score has
    no point — it is never interpolated or carried forward.
    """
    by_day: dict[str, dict] = {}
    for entry in entries:
        if entry.get("reference_score") is None:
            continue
        day = str(entry.get("calculated_at", ""))[:10]
        if day:
            by_day[day] = {"date": day, "score": entry["reference_score"],
                           "calculated_at": entry["calculated_at"]}
    series = [by_day[day] for day in sorted(by_day)]
    return series[-days:] if days else series


def get_score_history(symbol: str, points: int = 30) -> dict:
    """Stored snapshots first; deterministic labeled demo series in fixture mode.

    Snapshots are persisted when calculated and never recomputed retroactively
    (PAGES_AUDIT G3). The demo series exists so the page is explorable offline
    and is always labeled fixture.
    """
    stored = history_store.read_score_history(symbol, limit=max(points, 1) * 4)
    if stored:
        recent = stored[-points:]
        return {
            "symbol": stored[-1]["symbol"],
            "model_version": stored[-1].get("model_version", "edgefinder-v0"),
            "status": "live",
            "retrieved_at": datetime.now(tz=UTC).isoformat(),
            "points": [
                {"calculated_at": entry["calculated_at"], "score": entry["score"],
                 "reference_score": entry.get("reference_score")}
                for entry in recent
            ],
            "daily": daily_reference_scores(stored, points),
            "score_basis": SCORE_BASIS,
        }
    demo = history_store.seed_demo_history(symbol, points=points)
    return {
        "symbol": demo[-1]["symbol"],
        "model_version": "edgefinder-v0",
        "status": "fixture",
        "retrieved_at": _FIXTURE_RETRIEVED_AT.isoformat(),
        "points": [
            {"calculated_at": entry["calculated_at"], "score": entry["score"]}
            for entry in demo
        ],
        "daily": [],
        "score_basis": SCORE_BASIS,
    }


# --- Updates Log ---------------------------------------------------------------

def get_updates_log(limit: int = 25) -> dict:
    """Append-only ingest log, newest first. Empty log is honest 'missing'."""
    entries = history_store.read_updates_log(limit=limit)
    return {
        "status": "live" if entries else "missing",
        "total_entries": len(entries),
        "retrieved_at": datetime.now(tz=UTC).isoformat(),
        "entries": entries,
    }


# --- Seasonality ---------------------------------------------------------------

def get_seasonality(symbol: str) -> dict:
    """Average monthly returns from the stored daily sample.

    Fixture mode uses the deterministic fixture chart as the sample; the label
    travels with the payload so the UI never presents it as live history.
    """
    try:
        months = history_store.monthly_seasonality(symbol)
        symbol_upper = symbol.upper()
    except KeyError as exc:
        raise KeyError(symbol) from exc
    strongest = max(
        (row for row in months if row["avg_return_pct"] is not None),
        key=lambda row: row["avg_return_pct"],
        default=None,
    )
    stored_sample = history_store.daily_sample(symbol_upper, min_rows=30)
    sample_source = stored_sample["source"] if stored_sample else "fixture_chart"
    # Only provider-sourced samples earn 'live'; fixture seeds stay labeled.
    live_sample = sample_source in {"provider", "provider_cache"}
    return {
        "symbol": symbol_upper,
        "years_used": max(row["sample_size"] for row in months) if months else 0,
        "source_detail": (
            "deterministic fixture daily closes" if sample_source == "fixture_chart"
            else f"stored daily closes ({sample_source})"
        ),
        "status": "live" if live_sample else "fixture",
        "retrieved_at": datetime.now(tz=UTC).isoformat(),
        "strongest_month": strongest,
        "months": months,
        "method_note": (
            "Mean of monthly returns of the stored daily sample; computed per calendar month."
            if live_sample
            else "Fixture sample: mean of monthly returns of the deterministic fixture series."
        ),
    }


# --- COT ------------------------------------------------------------------------

def get_cot_history(symbol: str, report_count: int = 26) -> dict:
    """Serve COT reports for a mapped symbol; labeled fixture otherwise.

    Live payloads are cached for an hour: CFTC publishes weekly, so the fetch is
    not a per-request cost — without this, a cross-asset view that reads every
    mapped contract paid five CFTC round-trips on every render.
    """
    symbol_upper = symbol.upper()
    if symbol_upper not in CFTC_CONTRACT_MAP:
        raise KeyError(symbol_upper)
    if _FROZEN_COT is not None:
        book = _FROZEN_COT.get(symbol_upper)
        if book is not None:
            return {
                **book,
                "reports": book["reports"][: max(1, min(int(report_count), 260))],
                "status": "live",
                "mapping_confirmed": True,
                "mapping_note": None,
                "license_scope": "public-government-data",
            }
        # The snapshot tracks the 18 contracts the reference's board carries;
        # a mapped symbol it does not cover (CORN, WHEAT, UKOIL, US02Y, US500,
        # VIX) gets the labeled fixture outright. A frozen read must never fall
        # through to the store or the keyless CFTC fetch below — that chain is
        # exactly what the freeze exists to stop, and a fixture label is the
        # honest answer for a contract the snapshot has no report for.
        return _fixture_cot(symbol_upper, report_count)
    cache_key = f"{symbol_upper}:{int(report_count)}"
    with _COT_LOCK:
        cached = _COT_CACHE.get(cache_key)
        if cached and datetime.now(tz=UTC) - cached[0] < timedelta(seconds=_COT_TTL_SECONDS):
            return cached[1]
    adapter = _cot_adapter()
    reason = "no_adapter"
    if adapter is not None:
        try:
            payload = adapter.fetch(symbol_upper, report_count=report_count)
            payload.update({
                "status": "live",
                "mapping_confirmed": True,
                "mapping_note": None,
                "license_scope": "public-government-data",
            })
            with _COT_LOCK:
                _COT_CACHE[cache_key] = (datetime.now(tz=UTC), payload)
            return payload
        except ProviderError as exc:
            reason = exc.code
            logger.warning("cot fetch failed symbol=%s code=%s", symbol_upper, exc.code)
    # CFTC publishes weekly and the snapshot job stores every print it has seen,
    # so a failed/blocked fetch falls back to the market's own last print before
    # any fixture: the card must never answer a transient network error with
    # invented numbers, nor with "No data" while real history sits on disk.
    stored = _stored_cot_history(symbol_upper, report_count, reason)
    if stored is not None:
        with _COT_LOCK:
            _COT_CACHE[cache_key] = (datetime.now(tz=UTC), stored)
        return stored
    return _fixture_cot(symbol_upper, report_count)


# One frozen COT book for the suite (``fixtures/cot_reference/cftc_rows.json``,
# the ``scripts/snapshot_cot_rows.py`` output), the CFTC counterpart of
# ``providers.sentiment.freeze_adapters`` and
# ``api.options_service.freeze_options_books``: CFTC publishes weekly (Fridays
# 15:30 ET) and the fetch is keyless, so no blanked key kept the suite offline —
# the 20/10 report landed 23/10 19:30 UTC and moved the pinned fixture-mode
# counts (AS cot_word 24→11, cot_book 22/23→0/23; D-53) between two runs. The
# harnesses that MEASURE the live feed (``scripts/audit_asset_scorecard_parity.py``)
# do not call this freeze.
_FROZEN_COT: dict[str, dict] | None = None


def freeze_cot_history(snapshot: dict) -> None:
    """Make every read serve the snapshot's reports (hermetic tests).

    ``snapshot`` is the ``cftc_rows.json`` shape (``by_code``: the Legacy
    Futures-Only rows of one report week). The rows are rebuilt into the exact
    payload ``CotAdapter.fetch`` returns, so a frozen read and a live one cannot
    disagree on a field — only on vintage, which is the point. A test that
    drives the live chain below stands the freeze down with a monkeypatch on
    ``_FROZEN_COT`` (``tests/test_phase5_history_enrichment.py``).
    """
    global _FROZEN_COT
    by_code = snapshot.get("by_code") or {}
    books: dict[str, dict] = {}
    for symbol, code in CFTC_CONTRACT_MAP.items():
        rows = by_code.get(code)
        if not rows:
            continue
        reports = []
        for row in rows:
            noncomm_long = int(row.get("noncommercial_long") or 0)
            noncomm_short = int(row.get("noncommercial_short") or 0)
            reports.append({
                "report_date": str(row.get("report_date") or "")[:10],
                "contract": str(row.get("contract") or ""),
                "cftc_code": str(code),
                "open_interest": int(row.get("open_interest") or 0),
                "noncommercial_long": noncomm_long,
                "noncommercial_short": noncomm_short,
                "commercial_long": int(row.get("commercial_long") or 0),
                "net_noncommercial": noncomm_long - noncomm_short,
            })
        reports.sort(key=lambda report: report["report_date"], reverse=True)
        fill_net_change_pct(reports, "net_noncommercial")
        books[symbol.upper()] = {
            "symbol": symbol.upper(),
            "cftc_code": str(code),
            "contract_name": reports[0]["contract"] if reports else "",
            "retrieved_at": str((rows[0] or {}).get("retrieved_at") or ""),
            "reports": reports,
        }
    _FROZEN_COT = books


# A stored print is served as live for as long as it is plausibly the current
# one: CFTC reports weekly, so a snapshot older than this is called stale.
_COT_SNAPSHOT_LIVE_DAYS = 12


def _stored_cot_history(symbol: str, report_count: int, reason: str) -> dict | None:
    """The last persisted CFTC print for a symbol, or None when none is stored."""
    path = Path(os.getenv("STORE_DIR", "data/store")) / "cot_history" / f"legacy_{symbol.upper()}.json"
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        logger.warning("cot snapshot unreadable symbol=%s", symbol)
        return None
    # Only rows the store itself labelled live: a snapshot of a fixture must
    # never be promoted to a real print.
    rows = [row for row in payload.get("reports", []) if row.get("status") == "live"]
    rows.sort(key=lambda row: str(row.get("report_date") or ""), reverse=True)
    rows = rows[: max(1, int(report_count))]
    if not rows:
        return None
    stored_at = payload.get("updated_at")
    age_days = None
    if stored_at:
        try:
            age_days = (datetime.now(tz=UTC) - datetime.fromisoformat(str(stored_at))).days
        except ValueError:
            age_days = None
    fresh = age_days is not None and age_days <= _COT_SNAPSHOT_LIVE_DAYS
    note = (
        f"Served from the stored CFTC snapshot ({str(stored_at)[:10] or 'date unknown'}, "
        f"{age_days if age_days is not None else '?'} day(s) old): the live CFTC fetch failed ({reason})."
    )
    logger.info("cot served from snapshot symbol=%s rows=%s reason=%s", symbol, len(rows), reason)
    return {
        "symbol": symbol.upper(),
        "cftc_code": str(rows[0].get("cftc_code") or ""),
        "contract_name": str(rows[0].get("contract") or ""),
        "retrieved_at": stored_at or datetime.now(tz=UTC).isoformat(),
        "status": "live" if fresh else "stale",
        "mapping_confirmed": True,
        "mapping_note": note,
        "license_scope": "public-government-data",
        # The stored row carries the snapshot job's own `status` label; the
        # report contract forbids extra fields, so it is dropped here.
        "reports": [{key: value for key, value in row.items() if key != "status"} for row in rows],
    }


def _fixture_cot(symbol: str, report_count: int) -> dict:
    """Deterministic labeled COT fixture for the mapped contract.

    Uses the Legacy report semantics (noncommercial vs commercial) so fixture
    and live payloads share one shape.
    """
    base_values = {
        "XAUUSD": (485_000, 215_000, 128_000, 92_000),
        "XAGUSD": (142_000, 61_000, 34_000, 18_000),
        "USOIL": (1_850_000, 610_000, 402_000, 310_000),
    }
    open_interest, commercial_long, long_base, short_base = base_values.get(symbol, (100_000, 40_000, 30_000, 25_000))
    seed = sum(ord(char) * (index + 3) for index, char in enumerate(symbol))
    reports: list[dict] = []
    end = datetime.now(tz=UTC).replace(hour=16, minute=0, second=0, microsecond=0)
    if end > datetime.now(tz=UTC):
        end -= timedelta(days=1)
    while end.weekday() >= 5:
        end -= timedelta(days=1)
    for index in range(report_count):
        noncomm_long = long_base + ((seed + index * 37) % 9_000 - 4_500)
        noncomm_short = short_base + ((seed + index * 53) % 7_000 - 3_500)
        net = noncomm_long - noncomm_short
        reports.append({
            "report_date": (end - timedelta(weeks=index)).date().isoformat(),
            "contract": f"{symbol} fixture contract",
            "cftc_code": CFTC_CONTRACT_MAP[symbol],
            "open_interest": open_interest + (index * 111) % 2_500,
            "noncommercial_long": noncomm_long,
            "noncommercial_short": noncomm_short,
            "commercial_long": commercial_long + (index * 29) % 1_200,
            "net_noncommercial": net,
        })
    fill_net_change_pct(reports, "net_noncommercial")
    return {
        "symbol": symbol,
        "cftc_code": CFTC_CONTRACT_MAP[symbol],
        "contract_name": f"{symbol} development fixture contract",
        "retrieved_at": _FIXTURE_RETRIEVED_AT.isoformat(),
        "status": "fixture",
        "mapping_confirmed": False,
        "mapping_note": "Contract mapping exists, but the live CFTC fetch failed; values are labeled fixture — never present them as official COT prints.",
        "license_scope": "internal-development",
        "reports": reports,
    }


# --- Derived heatmaps and real yield -------------------------------------------

def get_market_heatmap(symbol: str = "XAUUSD", points: int = 90) -> dict:
    """Momentum and volatility heatmaps derived from the chart sample.

    Both are DERIVED data (data_class=derived): momentum from 10/30-day return
    spreads, volatility from rolling std of daily returns. In fixture mode the
    sample is the deterministic fixture chart.
    """
    from api.catalog import ASSETS, build_chart

    asset = next((item for item in ASSETS if item["symbol"].upper() == symbol.upper()), None)
    if asset is None:
        raise KeyError(symbol)
    chart = build_chart(asset, "1D", min(points + 1, 300))
    closes = [bar["close"] for bar in chart["bars"]]
    timestamps = [bar["timestamp"][:10] for bar in chart["bars"][1:]]
    daily_returns = [
        (closes[index] / closes[index - 1] - 1) * 100
        for index in range(1, len(closes))
    ]
    momentum_rows = []
    for window, label in ((10, "10D momentum"), (30, "30D momentum")):
        cells = []
        for index in range(len(daily_returns)):
            if index < window:
                continue
            slice_ = daily_returns[index - window + 1: index + 1]
            cumulative = sum(slice_)
            cells.append({
                "period": timestamps[index],
                "value": round(cumulative, 3),
                "normalized": max(-1.0, min(1.0, cumulative / (window * 0.4))),
            })
        momentum_rows.append({"series_id": f"momentum_{window}d", "label": label, "unit": "%", "cells": cells})
    volatility_cells = []
    for index in range(19, len(daily_returns)):
        window_returns = daily_returns[index - 19: index + 1]
        mean = sum(window_returns) / len(window_returns)
        variance = sum((value - mean) ** 2 for value in window_returns) / len(window_returns)
        annualized_pct = (variance ** 0.5) * (252 ** 0.5) * 100
        volatility_cells.append({
            "period": timestamps[index],
            "value": round(annualized_pct, 2),
            "normalized": max(0.0, min(1.0, annualized_pct / 40)),
        })
    volatility_rows = [{
        "series_id": "volatility_20d",
        "label": "20D realized vol (annualized)",
        "unit": "%",
        "cells": volatility_cells,
    }]
    status = "fixture"
    return {
        "symbol": asset["symbol"],
        "window": f"last_{points}_daily_returns",
        "status": status,
        "retrieved_at": datetime.now(tz=UTC).isoformat(),
        "momentum_rows": momentum_rows,
        "volatility_rows": volatility_rows,
        "derivation_note": "Derived from the chart sample (fixture when no provider data). Shows historical context, not a forecast.",
    }


def get_real_yield_history(points: int = 90) -> dict:
    """Real 10Y yield = nominal 10Y minus 10Y inflation breakeven (derived)."""
    from api.macro_service import get_series

    nominal = get_series(NOMINAL_SERIES, points=points)
    breakeven = get_series(BREAKEVEN_SERIES, points=points)
    nominal_map = {record["timestamp"][:10]: record["value"] for record in nominal["records"]}
    pairs = []
    for record in breakeven["records"]:
        period = record["timestamp"][:10]
        nominal_value = nominal_map.get(period)
        if nominal_value is None:
            continue  # real yield is undefined without both legs; never interpolate
        pairs.append({
            "period": period,
            "nominal": nominal_value,
            "breakeven": record["value"],
            "real_yield": round(nominal_value - record["value"], 4),
        })
    statuses = {nominal["status"], breakeven["status"]}
    status = next(iter(statuses)) if len(statuses) == 1 else "partial"
    return {
        "series_id": "REAL10Y_DERIVED",
        "label": "US 10Y real yield (nominal − breakeven)",
        "unit": "%",
        "status": status,
        "retrieved_at": datetime.now(tz=UTC).isoformat(),
        "derived_from": [NOMINAL_SERIES, BREAKEVEN_SERIES],
        "points": pairs,
        "method_note": "Real yield is derived (nominal 10Y − 10Y breakeven); periods missing either leg are omitted, never interpolated.",
    }


def _realized_vol_annualized(symbol: str, window: int = 20) -> tuple[float | None, str]:
    """E1-final: realized vol from stored daily closes (provider sample first).

    Returns (vol_pct_annualized, vol_source). Never invents: None when fewer
    than window+1 closes exist.
    """
    import math as _math
    closes = _daily_closes(symbol, window + 1)
    if not closes:
        return None, "missing"
    points, source = closes
    if len(points) < window + 1:
        return None, source
    closes_only = [c for _, c in points[-(window + 1):]]
    rets = []
    for prev, cur in zip(closes_only[:-1], closes_only[1:]):
        if prev and prev > 0:
            rets.append(_math.log(cur / prev))
    if len(rets) < max(10, window - 5):
        return None, source
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / max(1, len(rets) - 1)
    if var <= 0:
        return None, source
    return round(_math.sqrt(var) * _math.sqrt(252) * 100, 2), source


def get_carry_scanner() -> dict:
    """Carry decomposition per symbol: rate differential + realized volatility.

    Rate inputs remain labeled fixture values (no approved rates source);
    volatility is now realized 20d annualized from stored daily closes
    (provider sample when available, else fixture chart, labeled per row).
    """
    from api.catalog import ASSETS, build_asset_overview
    from datetime import datetime as _dt, timezone as _tz

    rows = []
    for symbol, inputs in CARRY_UNIVERSE.items():
        asset = next((item for item in ASSETS if item["symbol"] == symbol), None)
        if asset is None:
            continue
        overview = build_asset_overview(asset)
        carry = round((inputs["us_rate"] - inputs["policy_rate"]), 2)
        vol, vol_source = _realized_vol_annualized(symbol, 20)
        carry_per_vol = round(carry / vol, 3) if vol else None
        rows.append({
            "symbol": symbol,
            "name": asset["name"],
            "policy_rate_pct": inputs["policy_rate"],
            "us_rate_pct": inputs["us_rate"],
            "carry_pct": carry,
            "direction": "short_usd_carry" if carry < 0 else "long_usd_carry",
            "vol_20d_pct": vol,
            "vol_source": vol_source,
            "carry_per_vol": carry_per_vol,
            "status": "fixture",
            "score_context": overview["score"]["score"],
        })
    rows.sort(key=lambda row: row["carry_pct"])
    live_vol = sum(1 for r in rows if r["vol_source"] in {"provider", "provider_cache"})
    return {
        "status": "fixture",
        "retrieved_at": _dt.now(tz=_tz.utc).isoformat(),
        "rows": rows,
        "vol_realized_live": live_vol,
        "method_note": ("Carry = US policy rate − local policy rate (fixture rates, labeled). "
                        "Vol = realized 20d annualized from stored daily closes (per-row vol_source). "
                        "carry_per_vol ranks carry per unit of realized vol; rates stay fixture until an approved source connects."),
    }


def get_volatility_regime(top: int = 66) -> dict:
    """E3: cross-asset volatility regime from realized vol (no forecast).

    Ranks the catalog by 20d realized annualized vol; tertiles label
    low/normal/elevated realized-vol regime. Purely descriptive history.
    """
    from api.catalog import ASSETS
    from datetime import datetime as _dt, timezone as _tz

    rows = []
    for asset in ASSETS:
        symbol = asset["symbol"]
        vol20, src20 = _realized_vol_annualized(symbol, 20)
        vol60, _ = _realized_vol_annualized(symbol, 60)
        if vol20 is None:
            continue
        rows.append({
            "symbol": symbol,
            "name": asset.get("name"),
            "asset_class": asset.get("asset_class"),
            "vol_20d_pct": vol20,
            "vol_60d_pct": vol60,
            "vol_source": src20,
            "vol_ratio_20_60": round(vol20 / vol60, 2) if vol60 else None,
        })
    rows.sort(key=lambda r: r["vol_20d_pct"], reverse=True)
    n = len(rows)
    for i, row in enumerate(rows):
        tert = i / max(1, n)
        row["regime"] = "elevated" if tert < 1 / 3 else ("normal" if tert < 2 / 3 else "low")
    live_n = sum(1 for r in rows if r["vol_source"] in {"provider", "provider_cache"})
    return {
        "status": "live" if live_n == n and n else ("mixed" if live_n else "fixture"),
        "retrieved_at": _dt.now(tz=_tz.utc).isoformat(),
        "rows": rows[:max(1, top)],
        "total": n,
        "live_rows": live_n,
        "method_note": ("Realized vol only (20d/60d annualized std of daily log-returns × √252). "
                        "Regime = cross-sectional tertile of 20d vol: elevated/normal/low. Descriptive history, not a forecast."),
    }


# --- Cross-asset correlations -----------------------------------------------------

CORRELATION_MIN_RETURNS = 30
DEFAULT_PEER_LIMIT = 8
_LIVE_SOURCES = {"provider", "provider_cache"}


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    """Pearson correlation; undefined (zero variance) stays None, never 0."""
    count = len(xs)
    if count < 2 or count != len(ys):
        return None
    mean_x = sum(xs) / count
    mean_y = sum(ys) / count
    cov = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
    var_x = sum((x - mean_x) ** 2 for x in xs)
    var_y = sum((y - mean_y) ** 2 for y in ys)
    if var_x <= 0 or var_y <= 0:
        return None
    return round(max(-1.0, min(1.0, cov / math.sqrt(var_x * var_y))), 4)


def _daily_closes(symbol: str, points: int) -> tuple[list[tuple[str, float]], str] | None:
    """Daily closes as ``[(date, close)]`` from the stored sample, else fixture chart.

    The source label travels with the rows so the caller can never present a
    fixture-chart series as provider data (same contract as seasonality).
    """
    from api.catalog import ASSETS, build_chart

    sample = history_store.daily_sample(symbol, min_rows=30)
    if sample:
        rows = [(timestamp.date().isoformat(), float(close)) for timestamp, close in sample["rows"]]
        source = str(sample["source"])
    else:
        asset = next((item for item in ASSETS if item["symbol"] == symbol), None)
        if asset is None:
            return None
        chart = build_chart(asset, "1D", points)
        rows = [(str(bar["timestamp"])[:10], float(bar["close"])) for bar in chart["bars"]]
        source = "fixture_chart"
    deduped: dict[str, float] = {}
    for date, close in rows:
        deduped[date] = close
    return sorted(deduped.items())[-(points + 1):], source


def get_correlations(symbol: str, window: int = 90, related_symbols: str = "") -> dict:
    """Rolling return correlations against same-class peers (or explicit symbols).

    Pairing happens on the intersection of calendar dates across both legs;
    dates missing on either leg are excluded, never interpolated. Legs with
    fewer than CORRELATION_MIN_RETURNS aligned returns stay honestly missing.
    """
    from api.catalog import ASSETS

    symbol_upper = symbol.upper()
    base_asset = next((item for item in ASSETS if item["symbol"] == symbol_upper), None)
    if base_asset is None:
        raise KeyError(symbol_upper)

    if related_symbols.strip():
        requested = [part.strip().upper() for part in related_symbols.split(",") if part.strip()]
        for peer in requested:
            if peer == symbol_upper:
                raise ValueError("related_symbols must not include the base symbol")
            if not any(item["symbol"] == peer for item in ASSETS):
                raise KeyError(peer)
        peers = requested
    else:
        peers = [
            item["symbol"] for item in ASSETS
            if item["asset_class"] == base_asset["asset_class"] and item["symbol"] != symbol_upper
        ][:DEFAULT_PEER_LIMIT]

    base_series = _daily_closes(symbol_upper, window + 1)
    if base_series is None or len(base_series[0]) < 2:
        raise KeyError(f"no_daily_sample:{symbol_upper}")
    base_rows, base_source = base_series
    base_map = dict(base_rows)

    pairs: list[dict] = []
    sources = {base_source}
    for peer in peers:
        peer_asset = next((item for item in ASSETS if item["symbol"] == peer), None)
        peer_series = _daily_closes(peer, window + 1)
        if peer_series is None or len(peer_series[0]) < 2:
            pairs.append({
                "related_symbol": peer,
                "name": peer_asset["name"] if peer_asset else peer,
                "sample_size": 0,
                "correlation": None,
                "source": "missing",
                "missing_reason": "no daily sample available for the peer",
            })
            continue
        peer_rows, peer_source = peer_series
        sources.add(peer_source)
        shared = sorted(set(base_map) & set(date for date, _ in peer_rows))
        peer_map = dict(peer_rows)
        base_closes = [base_map[date] for date in shared]
        peer_closes = [peer_map[date] for date in shared]
        base_returns = [100 * (later / earlier - 1) for earlier, later in zip(base_closes, base_closes[1:])]
        peer_returns = [100 * (later / earlier - 1) for earlier, later in zip(peer_closes, peer_closes[1:])]
        if len(base_returns) < CORRELATION_MIN_RETURNS:
            pairs.append({
                "related_symbol": peer,
                "name": peer_asset["name"] if peer_asset else peer,
                "sample_size": len(base_returns),
                "correlation": None,
                "source": peer_source,
                "missing_reason": f"insufficient overlapping dates ({len(base_returns)} returns < {CORRELATION_MIN_RETURNS})",
            })
            continue
        pairs.append({
            "related_symbol": peer,
            "name": peer_asset["name"] if peer_asset else peer,
            "sample_size": len(base_returns[-window:]),
            "correlation": _pearson(base_returns[-window:], peer_returns[-window:]),
            "source": peer_source,
            "missing_reason": None,
        })

    all_computed = bool(pairs) and all(pair["correlation"] is not None for pair in pairs)
    all_live = sources <= _LIVE_SOURCES
    all_fixture = sources.isdisjoint(_LIVE_SOURCES)
    if not pairs or all(pair["correlation"] is None for pair in pairs):
        status = "missing"
    elif all_live and all_computed:
        status = "live"
    elif all_fixture and all_computed:
        status = "fixture"
    else:
        status = "partial"

    return {
        "symbol": symbol_upper,
        "window": f"last_{window}_daily_returns",
        "status": status,
        "retrieved_at": datetime.now(tz=UTC).isoformat(),
        "sample_start": base_rows[0][0],
        "sample_end": base_rows[-1][0],
        "pairs": pairs,
        "method_note": (
            "Pearson correlation of daily returns over the aligned sample; dates "
            "missing on either leg are excluded, never interpolated. Derived "
            "context only — correlation is not a forecast and never implies causation."
        ),
    }
