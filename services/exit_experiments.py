"""Persisted research-only exit experiments over frozen replay entries and cached bars."""
from datetime import datetime, timedelta
import hashlib
import json
import uuid

from services.dema_supertrend_indicators import run_backtest
from services.ict import ideas, calibration
from services.strategy_performance import sample_stats


def run_experiments(store):
    replay = store.list_ideas(source="replay", limit=1000000)
    symbols = sorted(set(store.bar_symbols("M15")) | {i["symbol"] for i in replay})
    cache = {symbol: {tf: store.list_bars(symbol, tf, limit=1000000) for tf in ("M5", "M15", "H1", "H4")} for symbol in symbols}
    variants = {"m5": [], "limit": []}
    excluded = []
    for idea in replay:
        levels = idea.get("levels") or {}
        for kind, field in (("m5", "confirmation"), ("limit", "zone_entry")):
            entry_event = idea.get(field) or {}
            if kind == "m5" and not idea.get("trade"):
                continue
            since = ideas._dt(entry_event.get("at"))
            if since is None or not all(levels.get(k) is not None for k in ("stop", "target", "entry_ref")):
                continue
            bars = cache[idea["symbol"]]
            path = ideas._merge(ideas._series(bars["M5"], "M5"), ideas._series(bars[idea["timeframe"]], idea["timeframe"]), since)
            # A surviving tail of a pruned cache cannot reopen a frozen entry.
            if not path or path[0][0] != since:
                excluded.append({"idea_id": idea["idea_id"], "kind": kind, "reason": "entry_path_not_covered"})
                continue
            gap = next((index for index in range(1, len(path))
                        if path[index][0] != path[index - 1][0] + timedelta(minutes=path[index - 1][4])), None)
            if gap is not None:
                path = path[:gap]
            entry = float(entry_event.get("price", levels["entry_ref"]))
            args = (path, 0, entry, float(levels["stop"]), float(levels["target"]), ideas.WINDOWS[idea["timeframe"]][2], idea["direction"] == "long", kind == "m5")
            base = ideas._run_trade(*args)
            be = ideas._run_trade(*args, breakeven_r=1)
            # Without a session calendar a gap may be missing data or a market
            # break. Only outcomes resolved before that uncertainty are usable.
            if gap is not None and (base.get("r") is None or be.get("r") is None):
                excluded.append({"idea_id": idea["idea_id"], "kind": kind, "reason": "intermediate_path_not_covered"})
                continue
            variants[kind].append({"idea_id": idea["idea_id"], "baseline": base, "be_1r": be})
    ict = {}
    for kind, rows in variants.items():
        paired = [r for r in rows if r["baseline"].get("r") is not None and r["be_1r"].get("r") is not None]
        ict[kind] = {"trades": rows, "paired_n": len(paired), "baseline": sample_stats([r["baseline"]["r"] for r in paired]),
                     "be_1r": sample_stats([r["be_1r"]["r"] for r in paired]),
                     "delta": sample_stats([r["be_1r"]["r"] - r["baseline"]["r"] for r in paired])}
    dst = {}
    for symbol in symbols:
        rows = cache[symbol]["M15"]
        if len(rows) < 210:
            continue
        dst[symbol] = {name: run_backtest(rows, symbol=symbol, **options) for name, options in
                       (("baseline", {}), ("stop_only", {"exit_mode": "stop_only"}), ("hold_3", {"min_hold_bars": 3}))}
    inputs = {"ideas": replay, "bars": cache}
    report = {"run_id": uuid.uuid4().hex, "created_at": datetime.now().isoformat(),
              "method": {"breakeven_activation": "next_bar", "same_bar": "stop_first", "dst_timeframe": "M15",
                         "ict_coverage": "continuous entry-to-exit bars; unresolved paths across any gap excluded, including possible session breaks",
                         "ict_population": "paired resolved frozen replay entries", "dst_population": "independent variant portfolios; different holding times change subsequent entries",
                         "costs": "gross R; spread, slippage and fees not modeled"},
              "input_hash": hashlib.sha256(json.dumps(inputs, sort_keys=True, default=str).encode()).hexdigest(),
              "inputs": inputs, "ict": ict, "dst": dst, "excluded": excluded,
              "calibration": {kind: calibration.train(replay, kind=kind) for kind in ("m5", "limit")}}
    store.set_value(f"exit_experiment:{report['run_id']}", report)
    store.set_value("exit_experiment_latest", report["run_id"])
    return report


if __name__ == "__main__":
    from services.storage.sqlite_store import SQLiteStore
    result = run_experiments(SQLiteStore())
    print(json.dumps({"run_id": result["run_id"], "ict": {k: {x: v[x] for x in ("paired_n", "baseline", "be_1r", "delta")} for k, v in result["ict"].items()},
                      "dst_symbols": len(result["dst"]), "calibration": {k: {x: v.get(x) for x in ("n", "ship", "gate_ready", "reason")} for k, v in result["calibration"].items()}}))
