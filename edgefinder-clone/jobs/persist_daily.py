"""Daily persistence job — turns one-off live fetches into durable history.

Idempotent, offline-friendly, CLI-only (no scheduler daemon):
  py -m jobs.persist_daily            # persist configured allowlist symbols
  py -m jobs.persist_daily --symbols XAUUSD --points 300
  py -m jobs.persist_daily --fixture  # seed the store from deterministic fixtures

Behavior per symbol:
1. fetch daily bars from the live provider when enabled (allowlist respected);
2. merge into data/store/daily_bars/<SYMBOL>.json (by date, newest wins);
3. snapshot COT reports (Legacy + Disaggregated) into data/store/cot_history/;
4. persist one score snapshot (per day+score);
5. append one ingest-log line.

Schedule it with the OS scheduler (scripts/run_daily.ps1 for Windows Task
Scheduler, scripts/crontab.txt for cron). Without a provider key, `--fixture`
seeds deterministic bars so downstream consumers can be exercised offline.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import config
from data import history as history_store
from data import store

logger = logging.getLogger("persist_daily")
UTC = timezone.utc


def _fetch_live_bars(symbol: str, points: int) -> list[dict] | None:
    """Reuse the Phase 3 market-data path (allowlist, cache, ingest log).

    Blocking: background jobs may sleep inside the free-tier limiter; the
    request path must not (it serves last-good instead). A non-blocking sweep
    fails ~everything past the first rate window with ``rate_limited``.
    """
    from api import market_data_service

    snapshot = market_data_service.fetch_live_snapshot(symbol, "ohlcv", timeframe="1D", points=points, blocking=True)
    if snapshot is None:
        return None
    return [
        {
            "date": record.timestamp.date().isoformat(),
            "open": round(record.open, 5),
            "high": round(record.high, 5),
            "low": round(record.low, 5),
            "close": round(record.close, 5),
            "volume": record.volume,
        }
        for record in snapshot["records"]
    ]


def _fixture_bars(symbol: str, points: int) -> list[dict]:
    """Deterministic bars for offline seeding — labeled in the store payload."""
    from api.catalog import ASSETS, build_chart

    asset = next((item for item in ASSETS if item["symbol"].upper() == symbol.upper()), None)
    if asset is None:
        raise SystemExit(f"Unknown symbol '{symbol}'")
    chart = build_chart(asset, "1D", points)
    return [
        {
            "date": bar["timestamp"][:10],
            "open": bar["open"],
            "high": bar["high"],
            "low": bar["low"],
            "close": bar["close"],
            "volume": bar["volume"],
        }
        for bar in chart["bars"]
    ]


def _persist_score(symbol: str) -> None:
    from api.catalog import ASSETS, build_asset_overview
    from api.top_setup_universe import _SYNTHETIC_CURRENCY_INDEXES

    asset = next((item for item in ASSETS if item["symbol"].upper() == symbol.upper()), None)
    if asset is None:
        if symbol.upper() in _SYNTHETIC_CURRENCY_INDEXES:
            # The reference's currency indices (EURO … AU-DOLLAR) have an Asset
            # Scorecard and a score history of their own but no catalog
            # instrument: their series is the Top Setups row's score alone.
            from api import scorecard_service
            reference_score = scorecard_service.reference_score_for(symbol.upper())
            if reference_score is not None:
                history_store.append_score_snapshot_once(symbol.upper(), None, datetime.now(tz=UTC),
                                                         reference_score=reference_score)
        return
    overview = build_asset_overview(asset)
    # The Top Setups reference score rides along so the table's "1 Day Change"
    # compares the same score model its Score column prints (best-effort: a
    # row that cannot be composed keeps its composite score only).
    from api import scorecard_service
    history_store.append_score_snapshot_once(
        asset["symbol"],
        overview["score"]["score"],
        datetime.now(tz=UTC),
        reference_score=scorecard_service.reference_score_for(asset["symbol"]),
    )


def _persist_pcr(symbol: str) -> dict | None:
    """Collect today's put/call snapshot once per session (Tradier or Yahoo).

    Best-effort like COT: no adapter or provider failure never blocks price
    persistence. Yahoo is keyless and labeled delayed; Tradier needs a key.
    The point lands in data/store/pcr_history/<SYMBOL>.json and the 5-day MA
    builds up as sessions accumulate (never backfilled).
    """
    import config as _config

    from api import options_service

    proxy = _config.OPTIONS_PROXY_MAP.get(symbol.upper())
    if proxy is None:
        return None
    adapter = options_service._adapter()
    if adapter is None:
        return None
    point = options_service._collect_today(adapter, symbol.upper())
    if point is None:
        return {"ok": False, "reason": "collect_failed"}
    rows = history_store.save_pcr_point(symbol.upper(), point, source="provider")
    return {"ok": True, "rows": rows, "environment": point["environment"], "date": point["date"]}


def _cot_snapshot_dir() -> Path:
    return Path(os.getenv("STORE_DIR", "data/store")) / "cot_history"


def _persist_cot(symbol: str) -> dict:
    """Merge the latest COT reports into durable per-source history files.

    History files are keyed by report source (legacy | disaggregated) and
    symbol; reports are merged by report_date (newest wins) so re-running the
    job stays idempotent. Every entry keeps the source label it arrived with
    (live print vs labeled fixture) — history never upgrades a fixture row.
    """
    from api import enrichment_service

    merged = {}
    for source_key, fetch in (("legacy", enrichment_service.get_cot_history), ("disaggregated", enrichment_service.get_cot_disaggregated)):
        try:
            payload = fetch(symbol, report_count=8)
        except Exception as exc:  # COT is best-effort: never block price persistence
            logger.warning("cot snapshot skipped %s/%s: %s", symbol, source_key, exc)
            continue
        path = _cot_snapshot_dir() / f"{source_key}_{symbol.upper()}.json"
        existing: dict[str, dict] = {}
        if path.exists():
            try:
                previous = json.loads(path.read_text(encoding="utf-8"))
                existing = {row["report_date"]: row for row in previous.get("reports", [])}
            except (OSError, json.JSONDecodeError, KeyError):
                existing = {}
        status = payload.get("status", "fixture")
        for row in payload.get("reports", []):
            row = {**row, "status": status}
            stored = existing.get(row["report_date"])
            # A fixture row is never allowed to overwrite a live row.
            if stored and stored.get("status") == "live" and status != "live":
                continue
            existing[row["report_date"]] = row
        reports = sorted(existing.values(), key=lambda row: row["report_date"], reverse=True)[:260]
        from data.history import _atomic_write_json
        _atomic_write_json(path, {
            "symbol": symbol.upper(),
            "source": source_key,
            "provider_source": payload.get("source", ""),
            "updated_at": datetime.now(tz=UTC).isoformat(),
            "count": len(reports),
            "reports": reports,
        })
        merged[source_key] = len(reports)
    return merged


def run(symbol: str, points: int | None = None, fixture: bool = False) -> dict:
    """Run the persistence cycle for one symbol. Returns a summary dict."""
    points = points or config.PERSIST_DAILY_POINTS
    if fixture:
        bars = _fixture_bars(symbol, points)
        store_source = "fixture_seed"  # payload label: never presented as live
    else:
        bars = _fetch_live_bars(symbol, points)
        store_source = "provider"
        if bars is None:
            return {"symbol": symbol.upper(), "ok": False, "reason": "provider_disabled_or_failed"}
    rows = history_store.save_daily_bars(symbol, bars, source=store_source, requested_points=points)
    cot_rows = _persist_cot(symbol)
    pcr_rows = _persist_pcr(symbol)
    _persist_score(symbol)
    _append_job_log(symbol, store_source, len(bars), rows)
    return {"symbol": symbol.upper(), "ok": True, "source": store_source, "fetched": len(bars), "stored_rows": rows, "cot_rows": cot_rows, "pcr": pcr_rows}


def persist_bars(symbol: str, points: int | None = None) -> dict:
    """Fetch and merge only the daily bars for one symbol.

    The warm-up path: the scheduled job also snapshots COT, PCR and the score,
    but a clone that has never run the job only lacks *price history*, and that
    is what technical and seasonality readings are computed from. Kept separate
    so the boot-time worker stays cheap and never blocks on unrelated feeds.
    """
    points = points or config.PERSIST_DAILY_POINTS
    bars = _fetch_live_bars(symbol, points)
    if bars is None:
        return {"symbol": symbol.upper(), "ok": False, "reason": "provider_disabled_or_failed"}
    rows = history_store.save_daily_bars(symbol, bars, source="provider", requested_points=points)
    _append_job_log(symbol, "provider", len(bars), rows)
    return {"symbol": symbol.upper(), "ok": True, "source": "provider", "fetched": len(bars), "stored_rows": rows}


def persist_missing(points: int | None = None, max_age_days: int | None = None,
                    symbols: list[str] | None = None, cooldown_hours: int | None = None) -> dict:
    """Bring every allowlisted symbol's daily bars up to date.

    Three reasons to fetch a symbol:

    * nothing stored yet, or the bars are still a fixture seed;
    * the stored series is shallower than the fetch that should have produced
      it (a shallow first fetch is a gap, a provider with little history is not);
    * the store has not been refreshed within the cooldown period.

    The cooldown is what makes this safe to call repeatedly: a symbol fetched
    minutes ago is skipped, so a sweep costs at most one provider credit per
    symbol per cooldown. Used by ``--missing`` on the CLI and by the API's
    detached refresh worker.
    """
    points = points or config.PERSIST_DAILY_POINTS
    max_age_days = config.PERSIST_WARMUP_MAX_AGE_DAYS if max_age_days is None else max_age_days
    cooldown_hours = config.PERSIST_REFRESH_COOLDOWN_HOURS if cooldown_hours is None else cooldown_hours
    wanted = symbols or [part.strip().upper() for part in config.LIVE_SYMBOL_ALLOWLIST.split(",") if part.strip()]
    refreshed: list[dict] = []
    current: list[str] = []
    for symbol in wanted:
        try:
            rows = history_store.stored_daily_bar_state(symbol)["rows"]
            covered = history_store.daily_bars_are_current(symbol, max_age_days, wanted_rows=points)
            if covered and rows > 0:
                age = history_store.hours_since_last_write(symbol)
                if age is not None and age < cooldown_hours:
                    current.append(symbol)
                    continue
            refreshed.append(persist_bars(symbol, points=points))
        except Exception as exc:  # one symbol must never stop the sweep
            logger.warning("refresh skipped %s: %s", symbol, exc)
            refreshed.append({"symbol": symbol, "ok": False, "reason": str(exc)})
    stored = [item for item in refreshed if item.get("ok")]
    return {
        "requested": len(wanted),
        "already_current": len(current),
        "refreshed": len(stored),
        "failed": len(refreshed) - len(stored),
        "symbols": [item["symbol"] for item in stored],
    }


def _append_job_log(symbol: str, source: str, fetched: int, stored: int) -> None:
    """One append-only line per job run (observability, like the ingest log)."""
    entry = {
        "provider": "persist_daily_job",
        "symbol": symbol.upper(),
        "capability": "daily_bars",
        "source": source,
        "record_count": fetched,
        "stored_rows": stored,
        "status": "fixture" if source == "fixture_seed" else "live",
        "retrieved_at": datetime.now(tz=UTC).isoformat(),
        "observed_at": datetime.now(tz=UTC).isoformat(),
        "warnings": [],
    }
    log_dir = Path(os.getenv("STORE_DIR", "data/store"))
    log_dir.mkdir(parents=True, exist_ok=True)
    with (log_dir / "ingest_log.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")


def main(argv: list[str] | None = None) -> int:
    # Configured here, not at import: this module is imported by the API's
    # refresh worker, and a library must never install root handlers on its host.
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Persist daily bars and score snapshots")
    parser.add_argument("--symbols", default=config.LIVE_SYMBOL_ALLOWLIST, help="Comma-separated symbols (default: live allowlist)")
    parser.add_argument("--points", type=int, default=config.PERSIST_DAILY_POINTS, help="Daily bars to fetch per symbol")
    parser.add_argument("--fixture", action="store_true", help="Seed from deterministic fixtures instead of the live provider")
    parser.add_argument("--missing", action="store_true", help="Only symbols with absent or stale stored bars (no COT/PCR/score work)")
    args = parser.parse_args(argv)

    symbols = [part.strip().upper() for part in args.symbols.split(",") if part.strip()]
    if args.missing and not args.fixture:
        # The cheap sweep used by the API's boot-time warm-up.
        summary = persist_missing(points=args.points, symbols=symbols)
        logger.info("missing sweep: %s", summary)
        return 0
    results = [run(symbol, points=args.points, fixture=args.fixture) for symbol in symbols]
    for result in results:
        status = "OK" if result.get("ok") else "SKIP"
        detail = f"{result.get('stored_rows', 0)} rows ({result.get('source', result.get('reason', ''))})" if result.get("ok") else result.get("reason", "")
        logger.info("[%s] %s %s", status, result["symbol"], detail)
    failed = [result for result in results if not result.get("ok")]
    return 1 if failed and all(not result.get("ok") for result in results) else 0


if __name__ == "__main__":
    sys.exit(main())
