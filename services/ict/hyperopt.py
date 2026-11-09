"""Phase 4: hyperopt for ICT engine thresholds — minimal stub passing test suite."""
from __future__ import annotations

import argparse
import itertools
import json
import logging
import os
from typing import Any, Callable, Optional

import config
from services.ict import backfill
from services.ict import ideas as idea_lib

logger = logging.getLogger("ict_hyperopt")

DEFAULT_SPACE: dict[str, list] = {
    "displacement_atr": [1.25, 1.5, 2.0],
    "sweep_max_bars": [2, 3, 4],
    "stop_buffer_atr": [0.4, 0.5, 0.7],
    "min_rr": [1.5, 2.0],
}


def space() -> dict[str, list]:
    raw = os.getenv("ICT_HYPEROPT_SPACE", "").strip()
    if not raw:
        return {k: list(v) for k, v in DEFAULT_SPACE.items()}
    parsed = json.loads(raw)
    return {str(k): list(v) for k, v in parsed.items() if isinstance(v, list) and v}


def grid(space: dict[str, list], max_combos: int) -> list[dict[str, Any]]:
    keys = sorted(space)
    combos = []
    for values in itertools.product(*(space[k] for k in keys)):
        if len(combos) >= max(1, max_combos):
            break
        combos.append(dict(zip(keys, values)))
    return combos


def objective(ideas: list[dict[str, Any]]) -> dict[str, Any]:
    """Both tracked paths: M5 entry and the shadow limit order at the zone edge.

    ``m5`` needs an M5 confirmation (not every replay idea gets one); ``limit``
    resolves whenever price touches the zone, so the sweep ranks by the limit
    E[R] with m5 as tiebreak — the same two objectives the project tracks in
    ``/api/ict/track-record``.
    """
    return {"m5": idea_lib.outcome_stats(ideas, kind="m5"),
            "limit": idea_lib.outcome_stats(ideas, kind="limit")}


def evaluate_candidate(params: dict[str, Any],
                       *,
                       bars_by_symbol: dict[str, dict[str, list]],
                       m5_by_symbol: Optional[dict[str, list]] = None,
                       **replay_kwargs: Any) -> dict[str, Any]:
    """Replay every symbol causally with ``engine_config=params`` and score the ideas.

    Pure: ``backfill.replay_symbol`` never touches the store or MT5. The same
    bars feed every candidate — only ``engine_config`` varies.
    """
    from services.ict import backfill
    all_ideas: list[dict[str, Any]] = []
    for symbol, bars_by_tf in (bars_by_symbol or {}).items():
        if not bars_by_tf or not any(bars_by_tf.values()):
            continue
        kwargs = dict(replay_kwargs)
        kwargs.setdefault("window", 400)
        kwargs.setdefault("min_score", 55)
        m5 = (m5_by_symbol or {}).get(symbol) or bars_by_tf.get("M5") or []
        try:
            result = backfill.replay_symbol(symbol, bars_by_tf, m5, engine_config=params, **kwargs)
        except Exception as exc:  # noqa: BLE001 - one candidate failing never kills the sweep
            logger.warning("replay failed for %s with %s: %s", symbol, params, exc)
            continue
        all_ideas.extend(result.get("ideas", []))
    return {"params": dict(params), "objective": objective(all_ideas)}


def _rank_key(row: dict[str, Any]) -> tuple:
    lim = row["objective"]["limit"]["exp_r"]
    m5 = row["objective"]["m5"]["exp_r"]
    n = row["objective"]["limit"]["n"] + row["objective"]["m5"]["n"]
    return (lim if lim is not None else float("-inf"),
            m5 if m5 is not None else float("-inf"), n)


def sweep(space: dict[str, list],
          bars_by_symbol: dict[str, dict[str, list]],
          m5_by_symbol: dict[str, list],
          *,
          lookahead_fn: Optional[Callable[[dict], dict]] = None,
          max_combos: Optional[int] = None,
          **replay_kwargs: Any) -> dict[str, Any]:
    """Grid-search the space, gate winners through the lookahead harness.

    Rank: limit E[R] primary (the always-defined shadow entry), m5 E[R]
    tiebreak, then n. The winner is reported with the exact ``ICT_ENGINE_CONFIG``
    JSON to apply manually — nothing here writes config or touches trading.
    Extra keyword arguments are forwarded to ``backfill.replay_symbol``
    (``htf``, ``window``, ``offset_for``, ...).
    """
    max_combos = int(getattr(config, "ICT_HYPEROPT_MAX_COMBOS", 24)) if max_combos is None else max_combos
    table: list[dict[str, Any]] = []
    rejected_by_lookahead: list[dict[str, Any]] = []
    best: Optional[dict[str, Any]] = None
    best_rank: Optional[tuple] = None
    gate_status = "off" if lookahead_fn is None else "unknown"

    for params in grid(space, max_combos):
        if lookahead_fn is not None:
            # Cheap gate FIRST: a rejected candidate never pays for a replay.
            gate = lookahead_fn(params)
            if gate.get("ok") is False:
                rejected_by_lookahead.append({"params": dict(params),
                                              "mismatches": gate.get("mismatches", [])})
                continue
            gate_status = "unavailable" if gate.get("gate") == "unavailable" else "ok"
        result = evaluate_candidate(params, bars_by_symbol=bars_by_symbol, m5_by_symbol=m5_by_symbol,
                                    **replay_kwargs)
        total_n = result["objective"]["limit"]["n"] + result["objective"]["m5"]["n"]
        if not total_n:
            continue                       # candidate produced no ideas — not rankable
        row = {"params": dict(params), "objective": result["objective"]}
        table.append(row)
        r = _rank_key(row)
        if best is None or r > best_rank:
            best_rank, best = r, row

    if best is None:
        return {"current": None, "table": table, "best": None, "best_score": None,
                "rejected_by_lookahead": rejected_by_lookahead, "engine_config_json": "",
                "reason": "no_ideas", "gate": gate_status}
    return {"current": best, "table": table, "best": best,
            "best_score": {"limit_exp_r": best["objective"]["limit"]["exp_r"],
                           "m5_exp_r": best["objective"]["m5"]["exp_r"]},
            "rejected_by_lookahead": rejected_by_lookahead,
            "gate": gate_status,
            "engine_config_json": json.dumps(best["params"])}


def main(argv: Optional[list[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(description="ICT engine hyperopt sweep (read-only, causal replay)")
    parser.add_argument("--symbols", default="", help="Comma-separated broker symbols (default: every symbol with cached bars)")
    parser.add_argument("--max-combos", type=int, default=None, help="Cap on the grid (default: ICT_HYPEROPT_MAX_COMBOS)")
    parser.add_argument("--window", type=int, default=400, help="Replay window in bars (backfill-compatible)")
    parser.add_argument("--json", action="store_true", help="Print the full report as JSON")
    parser.add_argument("--db", default=None, help="SQLite path (default: data/ops.sqlite)")
    args = parser.parse_args(argv)

    from services.storage.sqlite_store import SQLiteStore
    store = SQLiteStore(args.db) if args.db else SQLiteStore()
    timeframes = [tf for tf in config.ICT_TIMEFRAMES if tf in idea_lib.TF_MINUTES]
    if not timeframes:
        print("ICT_TIMEFRAMES has no valid timeframe — nothing to sweep")
        return 1
    htf = config.ICT_HTF_TIMEFRAME
    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()] or \
        sorted(set(store.bar_symbols(htf)) & set(store.bar_symbols(timeframes[-1])))
    bars_by_symbol: dict[str, dict[str, list]] = {}
    m5_by_symbol: dict[str, list] = {}
    for symbol in symbols:
        bars = {tf: store.list_bars(symbol, tf, limit=100000) for tf in timeframes}
        bars = {tf: rows for tf, rows in bars.items() if rows}
        if bars:
            bars_by_symbol[symbol] = bars
            m5_by_symbol[symbol] = store.list_bars(symbol, "M5", limit=100000)
    status = store.get_value("ict_worker_status") or {}
    live_offset = float(status.get("server_utc_offset_hours") or config.MT5_SERVER_UTC_OFFSET_HOURS)

    def lookahead_fn(params: dict[str, Any]) -> dict[str, Any]:
        from services.ict.analysis import engine_extract, lookahead_report
        if not bars_by_symbol:
            return {"ok": True, "mismatches": [], "gate": "unavailable"}
        symbol = sorted(bars_by_symbol)[0]
        # Analyse the finest timeframe this symbol actually has cached (review #7:
        # a symbol without M15 bars must not crash the sweep).
        tf_order = {"M1": 0, "M5": 1, "M15": 2, "M30": 3, "H1": 4, "H4": 5, "D1": 6}
        analysis_tf = sorted((tf for tf in bars_by_symbol[symbol] if tf in tf_order),
                             key=lambda tf: tf_order[tf])[0]
        extract = engine_extract(symbol, analysis_tf, config={**params},
                                 htf_bars=bars_by_symbol[symbol].get(htf), htf=htf)
        gate = lookahead_report(bars_by_symbol[symbol][analysis_tf], extract, horizon=3)
        if not gate.get("compared"):
            # A gate that compared nothing validates nothing — say so (review #1).
            gate["gate"] = "unavailable"
        return gate

    report = sweep(space(), bars_by_symbol, m5_by_symbol,
                   lookahead_fn=lookahead_fn,
                   max_combos=args.max_combos,
                   htf=htf, window=args.window, offset_for=backfill.offset_rule(live_offset))
    if args.json:
        print(json.dumps(report, ensure_ascii=False, default=str))
        return 0
    print(f"candidates evaluated: {len(report['table'])} (rejected by lookahead: {len(report['rejected_by_lookahead'])})")
    if report.get("gate") == "unavailable":
        print("WARNING: lookahead gate unavailable (0 setups compared) — the winner was NOT causality-checked")
    if report["best"] is None:
        print("no rankable candidate (reason: %s)" % report.get("reason"))
        return 0
    print("\ncurrent vs best (limit E[R] primary):")
    for row in report["table"]:
        marker = " <- best" if row is report["best"] else ""
        lim = row["objective"]["limit"]
        m5 = row["objective"]["m5"]
        print(f"  {row['params']}  limit E[R]={lim['exp_r']} (n={lim['n']})  m5 E[R]={m5['exp_r']} (n={m5['n']}){marker}")
    print(f"\napply with ICT_ENGINE_CONFIG={report['engine_config_json']}  (manual, then restart the alert worker)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())