"""Live DEMA Supertrend ledger: signals -> tracked trades -> persistent ranking.

Every armed signal opens one paper trade (entry = signal close, stop = the
Supertrend band at the signal). Each new closed bar advances the ledger:

* stop first (intrabar worst case: bar low/high touching the stop);
* then Supertrend flip on close (exit at the close).

The whole state lives in the ops SQLite kv (``dst_trades_state``) so a worker
restart neither loses open trades nor replays closed bars. Results are in R
multiples (risk = entry → stop), and the ranking is derived on the fly from
the ledger — no incremental drift.
"""
from __future__ import annotations

import logging
from copy import deepcopy
from datetime import datetime
from typing import Any, Dict, List, Optional

from services.dema_supertrend_indicators import exit_for, valid_initial_stop

logger = logging.getLogger("dema_supertrend_tracker")

STATE_KEY = "dst_trades_state"


def _newer_bar(value: str, previous: str) -> bool:
    """Compare real timestamps, never lexically order opaque bar identifiers."""
    if value == previous:
        return False
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")) > datetime.fromisoformat(previous.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        # Synthetic/backtest labels carry order only through the input stream.
        return True


def compute_ranking(trades: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Rank by symbol|tf|direction: expectancy first, then total R."""
    buckets: Dict[str, Dict[str, Any]] = {}
    for t in trades:
        if t.get("excluded") or t.get("exit_price") is None:
            continue
        tf = (t.get('timeframe') or '').strip().upper()
        key = f"{t['symbol']}|{tf}|{t['direction']}" if tf else f"{t['symbol']}|{t['direction']}"
        b = buckets.setdefault(key, {
            "key": key, "trades": 0, "wins": 0, "losses": 0,
            "total_r": 0.0, "profit_factor": None, "last_trade_at": None,
        })
        b["trades"] += 1
        if t["profit_r"] > 0:
            b["wins"] += 1
        elif t["profit_r"] < 0:
            b["losses"] += 1
        b["total_r"] = round(b["total_r"] + t["profit_r"], 2)
        b["last_trade_at"] = max(b["last_trade_at"] or "", str(t.get("exit_time") or ""))
    for b in buckets.values():
        b["win_rate"] = round(b["wins"] / b["trades"], 3) if b["trades"] else 0.0
        b["expectancy_r"] = round(b["total_r"] / b["trades"], 3) if b["trades"] else 0.0
        losses_r = abs(min(0.0, b["total_r"]))
        if b["losses"] and losses_r:
            # profit factor per bucket needs gross win/loss; approximate from
            # per-trade Rs kept in the ledger (recomputed by the caller when
            # precision matters). Here: expectancy/loss proxy is misleading,
            # so compute properly in the tracker where trades are available.
            b["profit_factor"] = None
    return sorted(buckets.values(), key=lambda r: (-r["expectancy_r"], -r["total_r"]))


def compute_ranking_full(trades: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Ranking with exact profit factor (gross wins / gross losses per bucket)."""
    buckets: Dict[str, Dict[str, Any]] = {}
    for t in trades:
        if t.get("excluded") or t.get("exit_price") is None:
            continue
        tf = (t.get('timeframe') or '').strip().upper()
        key = f"{t['symbol']}|{tf}|{t['direction']}" if tf else f"{t['symbol']}|{t['direction']}"
        b = buckets.setdefault(key, {
            "key": key, "trades": 0, "wins": 0, "losses": 0,
            "total_r": 0.0, "gross_win": 0.0, "gross_loss": 0.0, "last_trade_at": None,
        })
        b["trades"] += 1
        r = float(t.get("profit_r") or 0.0)
        if r > 0:
            b["wins"] += 1
            b["gross_win"] += r
        elif r < 0:
            b["losses"] += 1
            b["gross_loss"] += abs(r)
        b["total_r"] = round(b["total_r"] + r, 2)
        b["last_trade_at"] = max(b["last_trade_at"] or "", str(t.get("exit_time") or ""))
    for b in buckets.values():
        b["win_rate"] = round(b["wins"] / b["trades"], 3) if b["trades"] else 0.0
        b["expectancy_r"] = round(b["total_r"] / b["trades"], 3) if b["trades"] else 0.0
        b["profit_factor"] = round(b["gross_win"] / b["gross_loss"], 3) if b["gross_loss"] else None
        b.pop("gross_win", None)
        b.pop("gross_loss", None)
    return sorted(buckets.values(), key=lambda r: (-r["expectancy_r"], -r["total_r"]))


def overall_stats(trades: List[Dict[str, Any]]) -> Dict[str, Any]:
    included = [t for t in trades if not t.get("excluded")]
    closed = [t for t in included if t.get("exit_price") is not None]
    wins = sum(1 for t in closed if t["profit_r"] > 0)
    losses = sum(1 for t in closed if t["profit_r"] < 0)
    total_r = sum(float(t.get("profit_r") or 0.0) for t in closed)
    equity, peak, max_dd = 0.0, 0.0, 0.0
    for t in sorted(closed, key=lambda t: str(t.get("exit_time") or "")):
        equity += t["profit_r"]
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)
    return {
        "open_trades": len(included) - len(closed),
        "closed_trades": len(closed),
        "wins": wins, "losses": losses,
        "win_rate": round(wins / len(closed), 3) if closed else None,
        "total_r": round(total_r, 2),
        "expectancy_r": round(total_r / len(closed), 3) if closed else None,
        "max_drawdown_r": round(max_dd, 2),
    }


class DemaSupertrendTracker:
    """Signal ledger backed by the ops SQLite kv store."""

    def __init__(self, store: Any):
        self.store = store
        state = store.get_value(STATE_KEY, {}) or {}
        history = getattr(store, "dst_history", None)
        if callable(history) and state.get("ledger_schema_version") == 2:
            count = history(limit=1)["total"]
            state["trades"] = history(limit=max(1, count))["items"]
        self.trades: List[Dict[str, Any]] = []
        trades_by_id: Dict[str, Dict[str, Any]] = {}
        for trade in state.get("trades") or []:
            if not isinstance(trade, dict) or not trade.get("id") or isinstance(trade["id"], (list, dict)):
                logger.warning("Discarding malformed trade ledger entry: %r", trade)
                continue
            self.trades.append(trade)
            trades_by_id[trade["id"]] = trade
        self.open: Dict[str, Dict[str, Any]] = {}
        for key, trade in (state.get("open") or {}).items():
            if not isinstance(trade, dict) or not trade.get("id") or isinstance(trade["id"], (list, dict)):
                logger.warning("Discarding malformed open trade entry %s: %r", key, trade)
                continue
            canonical = trades_by_id.get(trade["id"])
            if canonical is None:
                canonical = trade
                self.trades.append(canonical)
                trades_by_id[canonical["id"]] = canonical
            self.open[key] = canonical
        self.last_bar: Dict[str, str] = dict(state.get("last_bar") or {})
        self._seq: int = int(state.get("seq") or 0)
        self.intents: Dict[str, Dict[str, Any]] = dict(state.get("intents") or {})

    # ------------------------------------------------------------------ state
    def _persist(self) -> None:
        retained = {id(trade) for trade in self.open.values()}
        closed = [trade for trade in self.trades if id(trade) not in retained]
        retained.update(id(trade) for trade in closed[-500:])
        state = {
            "trades": [trade for trade in self.trades if id(trade) in retained],
            "open": self.open,
            "last_bar": self.last_bar,
            "seq": self._seq,
            "intents": self.intents,
        }
        save = getattr(self.store, "save_dst_state", None)
        if callable(save):
            state.pop("trades", None)
            state["ledger_schema_version"] = 2
            save(self.trades, state)
        else:
            self.store.set_value(STATE_KEY, state)

    def snapshot(self) -> Dict[str, Any]:
        closed = [t for t in self.trades if t.get("exit_price") is not None]
        history = getattr(self.store, "dst_history", None)
        return {
            "open": sorted(self.open.values(), key=lambda t: str(t.get("entry_time"))),
            "recent": sorted(closed, key=lambda t: str(t.get("exit_time") or ""), reverse=True)[:50],
            "history": history(limit=50) if callable(history) else None,
            "stats": overall_stats(self.trades),
            "ranking": compute_ranking_full(self.trades),
        }

    # ------------------------------------------------------------------ engine
    def process_signal(self, symbol: str, timeframe: str, sig: Dict[str, Any], *, intent_factory=None) -> List[tuple[str, Dict[str, Any]]]:
        # Cursor, trade and causal gate intention must commit together. Failed
        # commits cannot leave memory ahead of SQLite and skip the next replay.
        before = deepcopy((self.trades, self.open, self.last_bar, self._seq, self.intents))
        try:
            return self._process_signal(symbol, timeframe, sig, intent_factory=intent_factory)
        except Exception:
            self.trades, self.open, self.last_bar, self._seq, self.intents = before
            raise

    def _process_signal(self, symbol: str, timeframe: str, sig: Dict[str, Any], *, intent_factory=None) -> List[tuple[str, Dict[str, Any]]]:
        """Advance the ledger with the latest closed bar. Returns events.

        Events: ``("opened", trade)`` and ``("closed", trade)`` — the caller
        turns them into desktop notifications.
        """
        if not sig or not sig.get("ready"):
            return []
        bar_time = str(sig.get("time") or "")
        key = f"{symbol}|{timeframe}"
        if not bar_time or not _newer_bar(bar_time, self.last_bar.get(key, "")):
            return []  # bar already processed
        self.last_bar[key] = bar_time
        events: List[tuple[str, Dict[str, Any]]] = []

        trade = self.open.get(key)
        if trade:
            exit_res = exit_for(
                trade["direction"], float(trade["stop"]),
                low=float(sig.get("bar_low") or 0.0), high=float(sig.get("bar_high") or 0.0),
                close=float(sig["close"]), trend=int(sig.get("trend") or 0),
            )
            if exit_res is not None:
                exit_reason, exit_price = exit_res
                self._close(trade, exit_time=bar_time, exit_price=exit_price, exit_reason=exit_reason)
                events.append(("closed", trade))
                self.open.pop(key, None)

        if not self.open.get(key) and sig.get("entry_armed"):
            direction = "long" if sig.get("trend") == 1 else "short"
            entry = float(sig["close"])
            stop = (sig.get("plan") or {}).get("stop")
            if valid_initial_stop(direction, entry, stop):
                self._seq += 1
                new = {
                    "id": f"dst-{self._seq}",
                    "symbol": symbol, "timeframe": timeframe,
                    "direction": direction,
                    "entry_time": bar_time,
                    "entry_price": entry,
                    "stop": float(stop),
                    "exit_time": None, "exit_price": None, "exit_reason": "open",
                    "profit_r": 0.0,
                }
                self.open[key] = new
                self.trades.append(new)
                events.append(("opened", new))

        # No external gate/notifier has run yet. Inputs are frozen at each
        # opening's own prefix, before advancing the durable bar cursor.
        for kind, event_trade in events:
            event_id = f"{event_trade['id']}:{kind}"
            inputs = intent_factory(sig) if kind == "opened" and intent_factory else {}
            self.intents[event_id] = {
                "id": event_id, "kind": kind, "trade": deepcopy(event_trade),
                "signal": deepcopy(sig), "inputs": deepcopy(inputs),
                "gate": None, "status": "pending_gate" if kind == "opened" else "pending",
            }
        self._persist()
        return events

    def process_bars(self, symbol: str, timeframe: str, signals: List[Dict[str, Any]], *, intent_factory=None) -> List[tuple[str, Dict[str, Any]]]:
        """Replay missed closed bars through :meth:`process_signal`, in order.

        Only bars with ``time`` strictly greater than the last processed bar
        for the key are applied. Without a ``last_bar`` for the key (first
        sight), only the last bar is processed — no historical trades are
        fabricated.
        """
        if not signals:
            return []
        key = f"{symbol}|{timeframe}"
        received_bars = len(signals)
        last = self.last_bar.get(key)
        first_seen = last is None
        if first_seen:
            signals = signals[-1:]
        else:
            position = next((i for i, s in enumerate(signals) if str(s.get("time") or "") == last), None)
            if position is None:
                logger.warning(
                    "dst_resume_cursor_missing",
                    extra={"symbol": symbol, "timeframe": timeframe,
                           "cursor": last, "received_bars": received_bars},
                )
            signals = signals[position + 1:] if position is not None else [
                s for s in signals if _newer_bar(str(s.get("time") or ""), last)]
        events: List[tuple[str, Dict[str, Any]]] = []
        processed_bars = 0
        for sig in signals:
            previous_cursor = self.last_bar.get(key)
            events.extend(self.process_signal(symbol, timeframe, sig, intent_factory=intent_factory))
            if self.last_bar.get(key) != previous_cursor:
                processed_bars += 1
        if first_seen and processed_bars:
            logger.info(
                "dst_seed",
                extra={"symbol": symbol, "timeframe": timeframe,
                       "received_bars": received_bars,
                       "ignored_bars": max(0, received_bars - 1),
                       "processed_bars": processed_bars},
            )
        return events

    def update_intent(self, event_id: str, **fields: Any) -> None:
        """Atomically persist gate annotation / delivery state, rollback on error."""
        before = deepcopy((self.trades, self.open, self.intents))
        try:
            event = self.intents[event_id]
            event.update(deepcopy(fields))
            trade = self._find(str(event["trade"]["id"]))
            if "gate" in fields and trade is not None:
                trade["gate"] = deepcopy(fields["gate"])
            self._persist()
        except Exception:
            self.trades, self.open, self.intents = before
            raise

    def _close(self, trade: Dict[str, Any], *, exit_time: str, exit_price: float, exit_reason: str) -> None:
        trade["exit_time"] = exit_time
        trade["exit_price"] = exit_price
        trade["exit_reason"] = exit_reason
        risk = abs(float(trade["entry_price"]) - float(trade["stop"]))
        move = (exit_price - trade["entry_price"]) if trade["direction"] == "long" \
            else (trade["entry_price"] - exit_price)
        trade["profit_r"] = round(move / risk, 3) if risk else 0.0

    def annotate(self, trade_id: str, **fields: Any) -> bool:
        """Write arbitrary fields onto a tracked trade and persist.

        Used by the DST risk gate to record the Drex GO/NO-GO decision on the
        paper trade that was just opened (the control sample), so the operator
        can later compare the R of GO trades against NO-GO trades.
        """
        trade = self._find(trade_id)
        if trade is None:
            return False
        before = deepcopy(trade)
        try:
            trade.update(fields)
            self._persist()
        except Exception:
            trade.clear()
            trade.update(before)
            raise
        return True

    def _find(self, trade_id: str) -> Optional[Dict[str, Any]]:
        for trade in self.trades:
            if str(trade.get("id")) == str(trade_id):
                return trade
        return None
