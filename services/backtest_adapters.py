"""Pure adapters for the native DST/KST engines (F1, ADR-5).

Both adapters return the same envelope shape: native stats from the engine,
canonical stats from :mod:`services.backtest_contract`, explicit unit, source,
versions, input hash and data quality. No MetaTrader5 import.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Optional

from services import backtest_contract as contract
from services import dema_supertrend_indicators as dst
from services import kalman_supertrend_indicators as kst

ADAPTER_VERSION = "1"
REQUIRED_COSTS = ("spread", "commission", "swap", "slippage")


def _validate_costs(costs: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    costs = costs or {}
    missing = [key for key in REQUIRED_COSTS if key not in costs]
    if missing:
        raise ValueError(f"custos obrigatórios ausentes: {', '.join(missing)}")
    return {key: costs[key] for key in REQUIRED_COSTS}


def _input_hash(bars: List[Dict[str, Any]], *, strategy: str, symbol: str,
                timeframe: str, params: Dict[str, Any], execution: Dict[str, Any],
                costs: Dict[str, Any]) -> str:
    payload = {
        "bars": bars, "strategy": strategy, "symbol": symbol,
        "timeframe": contract.normalize_timeframe(timeframe),
        "params": params, "execution": execution, "costs": costs,
        "rf_annual": float(execution.get("rf_annual", 0.0)),
        "adapter": ADAPTER_VERSION,
    }
    blob = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def _data_quality(bars: List[Dict[str, Any]], requested_bars: Optional[int]) -> Dict[str, Any]:
    requested = int(requested_bars if requested_bars is not None else len(bars))
    return {
        "requested_bars": requested,
        "served_bars": len(bars),
        "truncated": requested > len(bars),
        "coverage": (len(bars) / requested) if requested else 1.0,
        "warmup_covered": True,
        "context_valid": True,
        "gaps": [],
    }


def _canonical_trades(native_trades: List[Dict[str, Any]], *, strategy: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for raw in native_trades:
        trade = dict(raw)
        trade.setdefault("status", "open" if raw.get("exit_price") is None else "closed")
        if strategy == "KST":
            trade["origin_semantics"] = "kst_tp1_win" if raw.get("tp1_reached") else "kst"
        else:
            trade["origin_semantics"] = "dst"
        # N6: a trade with no stop distance must be UNRATED, not BE.
        entry = raw.get("entry_price")
        stop = raw.get("stop_loss")
        if entry is not None and stop is not None and abs(float(entry) - float(stop)) == 0.0:
            trade["r_reason"] = "no_stop"
        trade.setdefault("r_multiple", raw.get("profit_r"))
        if trade.get("exit_reason") == "end_of_data":
            trade["forced_end"] = True
            trade["exit_kind"] = "end"
        out.append(trade)
    return out


def _envelope(*, strategy: str, engine: str, native: Dict[str, Any], bars: List[Dict[str, Any]],
              symbol: str, timeframe: str, params: Dict[str, Any], execution: Dict[str, Any],
              costs: Dict[str, Any], source: str, requested_bars: Optional[int],
              direction: str) -> Dict[str, Any]:
    costs = _validate_costs(costs)
    trades = _canonical_trades(native.get("trades") or [], strategy=strategy)
    canonical = contract.classify_trades(trades, unit="R")
    tf = contract.normalize_timeframe(timeframe)
    return {
        "run_id": None,
        "status": "succeeded",
        "error": None,
        "strategy": strategy,
        "symbol": symbol,
        "timeframe": tf,
        "direction": direction,
        "unit": "R",
        "progress": 100,
        "source": source if source in {"cache", "fake", "mt5"} else "fake",
        "ranking_key": contract.ranking_key(strategy=strategy, symbol=symbol,
                                             timeframe=tf, direction=direction),
        "versions": {"engine": engine, "strategy": str(params.get("version", "1")),
                     "adapter": ADAPTER_VERSION},
        "params": dict(params),
        "execution": dict(execution),
        "costs": costs,
        "input_hash": _input_hash(bars, strategy=strategy, symbol=symbol, timeframe=tf,
                                  params=params, execution=execution, costs=costs),
        "data_snapshot": None,
        "data_quality": _data_quality(bars, requested_bars),
        "native_stats": native.get("stats") or {},
        "canonical_stats": canonical,
        # DST/KST are R-based; S8 forbids an R/per-trade Sharpe.
        "risk_stats": None,
        "trades": trades,
        "warnings": [],
        "native": native,
    }


def run_dst_backtest(bars: List[Dict[str, Any]], *, symbol: str, timeframe: str,
                     params: Optional[Dict[str, Any]] = None,
                     execution: Optional[Dict[str, Any]] = None,
                     costs: Optional[Dict[str, Any]] = None,
                     source: str = "fake",
                     requested_bars: Optional[int] = None) -> Dict[str, Any]:
    params = dict(params or {})
    execution = dict(execution or {})
    engine_params = {k: v for k, v in params.items() if k != "version"}
    native = dst.run_backtest(bars, symbol=symbol, timeframe=timeframe, **engine_params)
    return _envelope(strategy="DST", engine="dema_supertrend", native=native,
                     bars=bars, symbol=symbol, timeframe=timeframe, params=params,
                     execution=execution, costs=costs, source=source,
                     requested_bars=requested_bars, direction="both")


def run_kst_backtest(bars: List[Dict[str, Any]], *, symbol: str, timeframe: str,
                     params: Optional[Dict[str, Any]] = None,
                     execution: Optional[Dict[str, Any]] = None,
                     costs: Optional[Dict[str, Any]] = None,
                     source: str = "fake",
                     requested_bars: Optional[int] = None) -> Dict[str, Any]:
    params = dict(params or {})
    execution = dict(execution or {})
    engine_params = {k: v for k, v in params.items() if k != "version"}
    native = kst.run_backtest(bars, symbol=symbol, **engine_params)
    return _envelope(strategy="KST", engine="kalman_supertrend", native=native,
                     bars=bars, symbol=symbol, timeframe=timeframe, params=params,
                     execution=execution, costs=costs, source=source,
                     requested_bars=requested_bars, direction="both")