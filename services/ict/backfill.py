"""Historical replay of the ICT engine over the cached closed bars: labelled ideas for the calibration.

Causal by construction. At every closed bar of each timeframe the engine sees only the last
``ICT_BARS`` bars up to that bar, the bias of the last H4 bar closed by then, and previous
day/week levels from H4 bars closed by then. A setup becomes an idea the first time it
appears (as live), and a setup overlapping an idea still being tracked is attached to it
with the live tracker's rule. Outcomes are measured on the bars that followed: the shadow
limit trade always, the M5-confirmed trade where M5 history exists.

The broker clock is assumed to follow EET/EEST (UTC+2 winter, UTC+3 summer, EU DST dates)
when that matches the live offset; otherwise the live offset is used for every bar.

Run:  py -m services.ict.backfill [--symbols GOLD,EURUSD] [--processes 3] [--no-train]
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional

import config
from services.ict import calibration, engine, ideas
from services.ict import replay as _replay
from services.ict.replay import TF_ORDER, _close, _freeze_causal_context
from services.instrument_identity import canonical_symbol
from services.storage.sqlite_store import SQLiteStore

logger = logging.getLogger("ict_backfill")


def _last_sunday(year: int, month: int) -> datetime:
    day = (datetime(year, month + 1, 1) if month < 12 else datetime(year + 1, 1, 1)) - timedelta(days=1)
    return day - timedelta(days=(day.weekday() + 1) % 7)


def eu_summer_time(utc: datetime) -> bool:
    return _last_sunday(utc.year, 3).replace(hour=1) <= utc < _last_sunday(utc.year, 10).replace(hour=1)


def offset_rule(live_offset: float, now_utc: Optional[datetime] = None) -> Callable[[datetime], float]:
    """Server UTC offset for a server-clock time: EET/EEST when the live offset agrees with it."""
    now_utc = now_utc or datetime.now(timezone.utc).replace(tzinfo=None)
    if float(live_offset) == (3.0 if eu_summer_time(now_utc) else 2.0):
        return lambda server_time: 3.0 if eu_summer_time(server_time - timedelta(hours=2)) else 2.0
    return lambda server_time: float(live_offset)


def replay_symbol(symbol: str, bars_by_tf: dict[str, list[dict[str, Any]]], m5_bars: Optional[list[dict[str, Any]]] = None, *,
                  canonical: Optional[str] = None, timeframes: Optional[list[str]] = None, htf: str = "H4", window: int = 400,
                  engine_config: Optional[dict[str, Any]] = None, min_score: int = 55, min_rr_confirmed: float = 1.0,
                  offset_for: Optional[Callable[[datetime], float]] = None,
                  include_context: bool = False) -> dict[str, Any]:
    """Replay one instrument. Returns the replay ideas and counters; pure (no I/O).

    Task 12 (Fase 3): with ``include_context=True`` each replay idea freezes a
    causal ``market_context`` snapshot computed from the bar prefix closed by
    the setup's detection close — never the latest bar (E3 discipline). The
    default keeps the baseline result byte-identical.
    """
    canonical = canonical or canonical_symbol(symbol)
    offset_for = offset_for or (lambda _t: float(config.MT5_SERVER_UTC_OFFSET_HOURS))
    return _replay.replay_symbol(symbol, bars_by_tf, m5_bars, canonical=canonical,
        offset_for=offset_for, timeframes=timeframes, htf=htf, window=window,
        engine_config=engine_config, min_score=min_score,
        min_rr_confirmed=min_rr_confirmed, include_context=include_context)


def _job(db_path: str, symbol: str, timeframes: list[str], htf: str, window: int, engine_config: dict[str, Any], min_score: int,
         min_rr_confirmed: float, live_offset: float) -> dict[str, Any]:
    store = SQLiteStore(db_path)
    bars_by_tf = {tf: store.list_bars(symbol, tf, limit=100000) for tf in timeframes}
    bars_by_tf = {tf: bars for tf, bars in bars_by_tf.items() if bars}
    m5 = store.list_bars(symbol, "M5", limit=100000)
    return replay_symbol(symbol, bars_by_tf, m5, timeframes=list(bars_by_tf), htf=htf, window=window, engine_config=engine_config,
                         min_score=min_score, min_rr_confirmed=min_rr_confirmed, offset_for=offset_rule(live_offset))


def summarize(all_ideas: list[dict[str, Any]]) -> dict[str, Any]:
    report: dict[str, Any] = {"ideas": len(all_ideas), "states": {}, "limit": {}, "m5": {}}
    for idea in all_ideas:
        report["states"][idea["state"]] = report["states"].get(idea["state"], 0) + 1
    groups: dict[str, list[dict[str, Any]]] = {"all": all_ideas}
    for idea in all_ideas:
        groups.setdefault(f"tf={idea['timeframe']}", []).append(idea)
        groups.setdefault(f"tier={calibration.tier_of(idea.get('score'))}", []).append(idea)
        groups.setdefault(f"tf={idea['timeframe']}|tier={calibration.tier_of(idea.get('score'))}", []).append(idea)
    for key, items in sorted(groups.items()):
        report["limit"][key] = ideas.outcome_stats(items, "limit")
        report["m5"][key] = ideas.outcome_stats(items, "m5")
    return report


def main(argv: Optional[list[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(description="Causal replay of the ICT engine over cached bars (read-only against MT5)")
    parser.add_argument("--symbols", default="", help="Comma-separated broker symbols (default: every symbol with cached bars)")
    parser.add_argument("--processes", type=int, default=3)
    parser.add_argument("--no-train", action="store_true", help="Do not refit the calibration models afterwards")
    parser.add_argument("--reset", action="store_true",
                        help="Delete every replay idea up front (drops stale ideas of failed symbols from earlier runs)")
    parser.add_argument("--db", default=None, help="SQLite path (default: data/ops.sqlite)")
    args = parser.parse_args(argv)

    store = SQLiteStore(args.db) if args.db else SQLiteStore()
    if args.reset:
        removed = store.delete_ideas("replay")
        logger.info("--reset: %d replay ideas removed", removed)
    timeframes = [tf for tf in config.ICT_TIMEFRAMES if tf in ideas.TF_MINUTES]
    htf = config.ICT_HTF_TIMEFRAME
    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()] or sorted(set(store.bar_symbols(htf)) & set(store.bar_symbols(timeframes[-1])))
    status = store.get_value("ict_worker_status") or {}
    live_offset = float(status.get("server_utc_offset_hours") or config.MT5_SERVER_UTC_OFFSET_HOURS)
    engine_config = dict(getattr(config, "ICT_ENGINE_CONFIG", {}) or {})
    logger.info("backfill: %d symbols, timeframes %s, window %d, engine %s, %d processes", len(symbols), timeframes, config.ICT_BARS,
                engine.ENGINE_VERSION, args.processes)
    started = time.perf_counter()
    all_ideas: list[dict[str, Any]] = []
    per_symbol = {}
    with ProcessPoolExecutor(max_workers=max(1, args.processes)) as pool:
        futures = {pool.submit(_job, str(store.path), symbol, timeframes, htf, config.ICT_BARS, engine_config, config.ICT_IDEA_MIN_SCORE,
                               config.ICT_MIN_RR_CONFIRMED, live_offset): symbol for symbol in symbols}
        for done, future in enumerate(as_completed(futures), 1):
            symbol = futures[future]
            try:
                result = future.result()
            except Exception as exc:  # noqa: BLE001 - one symbol never stops the others
                logger.warning("%s failed: %s", symbol, exc, exc_info=True)
                continue
            store.delete_ideas("replay", symbol=symbol)
            store.upsert_ideas(result["ideas"])
            all_ideas.extend(result["ideas"])
            per_symbol[symbol] = {k: result[k] for k in ("analyses", "candidates", "attached", "seconds")} | {"ideas": len(result["ideas"])}
            logger.info("[%d/%d] %s: %d ideas (%d setups, %d attached) from %d analyses in %.0fs", done, len(symbols), symbol,
                        len(result["ideas"]), result["candidates"], result["attached"], result["analyses"], result["seconds"])
    report = {"generated_at": datetime.now().isoformat(timespec="seconds"), "engine_version": engine.ENGINE_VERSION, "engine_config": engine_config,
              "seconds": round(time.perf_counter() - started, 1), "symbols": per_symbol, **summarize(all_ideas)}
    if not args.no_train:
        from services.ict.alert_worker import train_models
        models = train_models(store)
        report["calibration"] = {kind: {k: m.get(k) for k in ("n", "ship", "reason", "base_rate", "validation", "top_features")}
                                 for kind, m in models.items()}
    out_dir = Path(config.DATA_DIR) / "backtest_reports"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"ict_backfill_{datetime.now().strftime('%Y%m%d_%H%M')}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    store.set_value("ict_backfill_report", {k: report[k] for k in ("generated_at", "engine_version", "seconds", "ideas", "states", "limit", "m5")}
                    | {"path": str(path), "calibration": report.get("calibration")})
    logger.info("backfill done in %.0fs: %d ideas, report %s", report["seconds"], len(all_ideas), path)
    return 0


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    raise SystemExit(main())
