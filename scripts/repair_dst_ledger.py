"""Dry-run, quarantine, or replay DEMA Supertrend trades orphaned by restarts."""
from __future__ import annotations

import argparse
import copy
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any


STATE_KEY = "dst_trades_state"


def _quarantine(trade: dict[str, Any]) -> None:
    trade.update({
        "exit_reason": "unknown_restart",
        "exit_time": trade["entry_time"],
        "exit_price": trade["entry_price"],
        "profit_r": 0.0,
        "excluded": True,
    })


def _close(trade: dict[str, Any], *, bar: dict[str, Any], reason: str, price: float) -> None:
    trade.update({
        "exit_reason": reason,
        "exit_time": str(bar.get("time") or ""),
        "exit_price": price,
        "excluded": False,
    })
    if reason == "stop_loss":
        trade["profit_r"] = -1.0
        return
    risk = abs(float(trade["entry_price"]) - float(trade["stop"]))
    move = (price - float(trade["entry_price"])) if trade["direction"] == "long" \
        else (float(trade["entry_price"]) - price)
    trade["profit_r"] = round(move / risk, 3) if risk else 0.0


def _parse_timestamp(value: Any) -> datetime:
    """Parse ISO-8601 and normalize naive timestamps as UTC for comparison."""
    if not isinstance(value, str) or not value:
        raise ValueError("missing or non-string timestamp")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _replay(store: Any, trade: dict[str, Any]) -> bool:
    """Close from cached bars; return False when no exit can be established."""
    from services.dema_supertrend_indicators import latest_signal

    bars = store.list_bars(trade["symbol"], trade.get("timeframe") or "M15", limit=5000)
    try:
        entry_time = _parse_timestamp(trade.get("entry_time"))
        timed_bars = [(_parse_timestamp(bar.get("time")), bar) for bar in bars]
    except (TypeError, ValueError, OverflowError):
        return False
    timed_bars.sort(key=lambda item: item[0])
    direction = trade["direction"]
    stop = float(trade["stop"])
    for index, (bar_time, bar) in enumerate(timed_bars):
        if bar_time <= entry_time:
            continue
        low, high = float(bar.get("low") or 0.0), float(bar.get("high") or 0.0)
        if (direction == "long" and low and low <= stop) or (direction == "short" and high and high >= stop):
            _close(trade, bar=bar, reason="stop_loss", price=stop)
            return True
        signal = latest_signal([item[1] for item in timed_bars[:index + 1]])
        if not signal.get("ready"):
            continue
        if (direction == "long" and signal.get("trend") == -1) or (direction == "short" and signal.get("trend") == 1):
            _close(trade, bar=bar, reason="supertrend_exit", price=float(signal["close"]))
            return True
    return False


def repair(store: Any, *, mode: str = "quarantine", apply: bool = False) -> dict:
    """Plan an orphan repair; apply only after saving the untouched kv state."""
    if mode not in {"quarantine", "replay"}:
        raise ValueError(f"unknown repair mode: {mode}")

    original = store.get_value(STATE_KEY, {}) or {}
    state = copy.deepcopy(original)
    trades = state.get("trades") or []
    durable = state.get("ledger_schema_version") == 2
    if durable:
        count = store.dst_history(limit=1)["total"]
        trades = store.dst_history(limit=max(1, count))["items"]
    open_ids = {
        trade.get("id") for trade in (state.get("open") or {}).values()
        if isinstance(trade, dict)
    }
    orphans = [
        trade for trade in trades
        if isinstance(trade, dict) and trade.get("exit_price") is None and trade.get("id") not in open_ids
    ]
    replayed = 0
    quarantined = 0
    for trade in orphans:
        if mode == "replay" and _replay(store, trade):
            replayed += 1
        else:
            _quarantine(trade)
            quarantined += 1

    backup_key = None
    if apply:
        backup_key = f"dst_trades_state_backup_{datetime.now():%Y%m%d-%H%M%S}"
        store.set_value(backup_key, original)
        if durable:
            store.save_dst_state(trades, state)
        else:
            store.set_value(STATE_KEY, state)
    return {
        "orphans": len(orphans),
        "replayed": replayed,
        "quarantined": quarantined,
        "backup_key": backup_key,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("quarantine", "replay"), default="quarantine")
    parser.add_argument("--apply", action="store_true", help="grava backup e aplica o reparo")
    args = parser.parse_args()
    from services.storage.sqlite_store import get_store

    report = repair(get_store(), mode=args.mode, apply=args.apply)
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    main()
