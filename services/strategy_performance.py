"""Comparable R statistics with explicit populations and sample gates."""
from collections import defaultdict
from datetime import datetime
import math
import random
from statistics import mean, median

from services.ict.ideas import TRADE_STATES, wilson


def sample_stats(values):
    values = [float(v) for v in values if v is not None and math.isfinite(float(v))]
    n = len(values)
    wins = [v for v in values if v > 0]
    losses = [v for v in values if v < 0]
    ordered = sorted(values)
    cut = int(n * .1)
    trimmed = ordered[cut:n - cut] if cut else ordered
    interval = None
    if n >= 2:
        rng = random.Random(1729)
        means = sorted(mean(rng.choices(values, k=n)) for _ in range(1000))
        interval = [round(means[24], 4), round(means[974], 4)]
    gross_loss = -sum(losses)
    pf = sum(wins) / gross_loss if gross_loss else None
    win_ci = wilson(len(wins), n)
    return {"n": n, "wins": len(wins), "losses": len(losses), "breakeven": n - len(wins) - len(losses),
            "win_rate": len(wins) / n if n else None, "win_ci95": list(win_ci) if win_ci else None,
            "exp_r": round(mean(values), 4) if n else None, "exp_r_ci95": interval,
            "median_r": median(values) if n else None, "trimmed_exp_r": round(mean(trimmed), 4) if n else None,
            "total_r": round(sum(values), 4), "profit_factor": pf,
            "avg_win_r": mean(wins) if wins else None, "avg_loss_r": mean(losses) if losses else None,
            "sample_sufficient": n >= 30, "small_sample": n < 20,
            "edge": bool(n >= 30 and interval and interval[0] > 0 and (pf is not None and pf > 1.2 or wins and not losses))}


def _resolved(row, kind):
    outcome, value = ("outcome", "result_r") if kind == "m5" else ("limit_outcome", "limit_r")
    return row.get(outcome) in TRADE_STATES and row.get(value) is not None


def _section(rows, *, value_key, closed, now):
    resolved = [row for row in rows if closed(row)]
    trade_key = "trade" if value_key == "result_r" else "limit_trade" if value_key == "limit_r" else None
    def finished_at(row):
        return (row.get(trade_key) or {}).get("at") or row.get("exit_time") or row.get("resolved_at") or row.get("detected_at") or ""
    def excursions_for(items):
        values = {key: [float((r.get(trade_key) or r).get(key)) for r in items if (r.get(trade_key) or r).get(key) is not None]
                  for key in ("mfe_r", "mae_r")}
        return {key: mean(items) if items else None for key, items in values.items()}
    cells = defaultdict(list)
    regimes = defaultdict(list)
    curve, cumulative = [], 0.0
    for row in sorted(resolved, key=lambda r: str(finished_at(r))):
        key = (row.get("canonical_symbol") or row.get("symbol") or "unknown", row.get("timeframe") or "unknown",
               row.get("direction") or "unknown", row.get("tier") or "unknown")
        cells[key].append(row)
        regimes[str((row.get("features") or {}).get("regime") or "unknown")].append(row[value_key])
        cumulative += float(row[value_key])
        curve.append({"at": finished_at(row), "r": round(cumulative, 4)})
    if trade_key:
        open_rows = [r for r in rows if not closed(r) and ((r.get(trade_key) or {}).get("status") == "open"
                     or r.get("state") in {"armada", "na_zona", "confirmada"} and r.get("tracking"))]
    else:
        open_rows = [r for r in rows if r.get("exit_price") is None]
    ages = []
    for row in open_rows:
        try:
            start = datetime.fromisoformat(str(row.get("detected_at") or row.get("entry_time"))).replace(tzinfo=None)
            ages.append(max(0, (now - start).total_seconds() / 3600))
        except ValueError:
            pass
    return {"summary": sample_stats([r[value_key] for r in resolved]),
            "cells": [{"symbol": key[0], "timeframe": key[1], "direction": key[2], "tier": key[3], **sample_stats([r[value_key] for r in items]), **excursions_for(items)}
                      for key, items in sorted(cells.items())],
            "by_regime": {key: sample_stats(values) for key, values in regimes.items()},
            "curve": curve, "open_count": len(open_rows), "oldest_open_hours": max(ages) if ages else None,
            **excursions_for(resolved)}


def performance_report(ideas, dst_trades, *, now=None):
    now = now or datetime.now()
    paired = [r for r in ideas if _resolved(r, "m5") and _resolved(r, "limit")]
    dst = [r for r in dst_trades if not r.get("excluded")]
    return {"schema_version": 1, "generated_at": now.isoformat(),
            "method": {"confidence": "percentile bootstrap 95%, 1000 resamples, seed 1729; assumes independent trades",
                       "minimum_sample": 30, "edge_rule": "n >= 30; lower mean-R CI > 0; PF > 1.2",
                       "timeout_policy": "Include resolved timeouts with recorded R; exclude open and missing outcomes",
                       "trim": "10% from each tail", "win_definition": "positive R / all resolved"},
            "strategies": {
                "ICT_M5": _section(ideas, value_key="result_r", closed=lambda r: _resolved(r, "m5"), now=now),
                "ICT_LIMIT": _section(ideas, value_key="limit_r", closed=lambda r: _resolved(r, "limit"), now=now),
                "DST": _section(dst, value_key="profit_r", closed=lambda r: r.get("exit_price") is not None and r.get("profit_r") is not None, now=now)},
            "funnel": {"detected": len(ideas), "zone": sum(bool(r.get("zone_entry")) for r in ideas),
                       "confirmed": sum(bool(r.get("confirmation")) for r in ideas), "resolved": sum(_resolved(r, "m5") for r in ideas)},
            "paired": {"n": len(paired), "m5": sample_stats([r["result_r"] for r in paired]),
                       "limit": sample_stats([r["limit_r"] for r in paired]),
                       "delta_m5_minus_limit": sample_stats([r["result_r"] - r["limit_r"] for r in paired])}}
