"""DEMA + Supertrend indicators and the DEMA Supertrend backtest.

Pure functions only (no MT5, no I/O): every array is aligned with the input
bars so the API can serve any window and tests can assert on synthetic bars.

Definitions match the operator's TradingView scripts:

* DEMA(length): ``e1 = ema(close, n); e2 = ema(e1, n); dema = 2*e1 - e2``.
* Supertrend(period, mult): Wilder ATR (RMA of TR), ``src = hl2``,
  ``up/dn`` ratcheted against the previous bar (never loosens while the trend
  holds), trend flips on close crossing the opposite band.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

logger_name = "dema_supertrend_indicators"


# ------------------------------------------------------------------ basics
def ema(values: List[float], length: int) -> List[Optional[float]]:
    """Exponential moving average; None until ``length`` samples exist."""
    if length < 1 or not values:
        return [None] * len(values)
    k = 2.0 / (length + 1.0)
    out: List[Optional[float]] = [None] * len(values)
    seed = 0.0
    for i, v in enumerate(values):
        if i + 1 < length:
            seed += v
            continue
        if i + 1 == length:
            seed += v
            out[i] = seed / length
            continue
        prev = out[i - 1]
        out[i] = v * k + (prev or 0.0) * (1.0 - k)
    return out


def dema(closes: List[float], length: int) -> List[Optional[float]]:
    """Double EMA: ``2*ema(close,n) - ema(ema(close,n),n)``."""
    e1 = ema(closes, length)
    e1_vals = [v for v in e1 if v is not None]
    e2_tail = ema(e1_vals, length)
    out: List[Optional[float]] = [None] * len(closes)
    j = 0
    for i, v in enumerate(e1):
        if v is None:
            continue
        e2v = e2_tail[j] if j < len(e2_tail) else None
        if e2v is not None:
            out[i] = 2.0 * v - e2v
        j += 1
    return out


def wilder_atr(bars: List[Dict[str, Any]], length: int) -> List[Optional[float]]:
    """Wilder-smoothed ATR (RMA of true range), matching ``ta.atr``."""
    if length < 1 or not bars:
        return [None] * len(bars)
    trs: List[float] = []
    prev_close: Optional[float] = None
    for b in bars:
        high, low = float(b.get("high") or 0.0), float(b.get("low") or 0.0)
        close = float(b.get("close") or 0.0)
        if prev_close is None:
            tr = high - low
        else:
            tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
        trs.append(tr)
        prev_close = close
    out: List[Optional[float]] = [None] * len(bars)
    seed = 0.0
    for i, tr in enumerate(trs):
        if i + 1 < length:
            seed += tr
            continue
        if i + 1 == length:
            seed += tr
            out[i] = seed / length
            continue
        prev = out[i - 1]
        out[i] = (prev * (length - 1) + tr) / length if prev is not None else tr
    return out


@dataclass
class SupertrendPoint:
    trend: int          # 1 bullish, -1 bearish
    line: Optional[float]  # active band (up when bullish, dn when bearish)
    up: Optional[float]
    dn: Optional[float]
    flipped: bool       # trend changed on this bar (buy/sell signal)


def supertrend(bars: List[Dict[str, Any]], period: int, multiplier: float) -> List[SupertrendPoint]:
    """TradingView-style Supertrend with Wilder ATR and ratcheted bands."""
    n = len(bars)
    atr = wilder_atr(bars, period)
    out: List[SupertrendPoint] = []
    prev_up: Optional[float] = None
    prev_dn: Optional[float] = None
    prev_trend = 1
    prev_close: Optional[float] = None
    for i, b in enumerate(bars):
        a = atr[i]
        if a is None:
            out.append(SupertrendPoint(trend=prev_trend, line=None, up=None, dn=None, flipped=False))
            continue
        src = (float(b.get("high") or 0.0) + float(b.get("low") or 0.0)) / 2.0
        close = float(b.get("close") or 0.0)
        up = src - multiplier * a
        dn = src + multiplier * a
        if prev_up is not None:
            up = max(up, prev_up) if (prev_close is not None and prev_close > prev_up) else up
        if prev_dn is not None:
            dn = min(dn, prev_dn) if (prev_close is not None and prev_close < prev_dn) else dn
        trend = prev_trend
        if prev_dn is not None and prev_trend == -1 and close > prev_dn:
            trend = 1
        elif prev_up is not None and prev_trend == 1 and close < prev_up:
            trend = -1
        flipped = trend != prev_trend and bool(out) and out[-1].line is not None
        out.append(SupertrendPoint(trend=trend, line=up if trend == 1 else dn, up=up, dn=dn, flipped=flipped))
        prev_up, prev_dn, prev_trend, prev_close = up, dn, trend, close
    return out


# ------------------------------------------------------------------ backtest
def valid_initial_stop(direction: str, entry: float, stop: Optional[float]) -> bool:
    """Return whether an entry has finite, positive prices and usable risk."""
    try:
        entry = float(entry)
        stop = float(stop)
    except (TypeError, ValueError):
        return False
    if not math.isfinite(entry) or not math.isfinite(stop) or entry <= 0 or stop <= 0:
        return False
    if direction == "long":
        return stop < entry
    if direction == "short":
        return stop > entry
    return False


@dataclass
class BtTrade:
    symbol: str
    direction: str                 # long / short
    entry_time: str
    entry_price: float
    stop_loss: float
    exit_time: Optional[str] = None
    exit_price: Optional[float] = None
    exit_reason: str = "open"      # supertrend_exit / stop_loss / end_of_data
    profit_r: float = 0.0
    session: str = "unknown"
    killzone: str = "none"

    @property
    def outcome(self) -> str:
        if self.exit_price is None:
            return "OPEN"
        return "WIN" if self.profit_r > 0 else "LOSS" if self.profit_r < 0 else "BREAKEVEN"


@dataclass
class BtStats:
    trades: int = 0
    wins: int = 0
    losses: int = 0
    win_rate: float = 0.0
    expectancy_r: float = 0.0
    total_r: float = 0.0
    max_drawdown_r: float = 0.0
    profit_factor: float = 0.0
    closed_trades: int = 0
    open_trades: int = 0
    breakevens: int = 0
    by_key: Dict[str, Dict[str, Any]] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, Any]:
        # profit_factor=inf (all-wins backtest) is not JSON-serializable — the
        # route would 500. None reads as "no losing trade" downstream.
        pf = round(self.profit_factor, 3) if self.profit_factor != float("inf") else None
        ranking = []
        for key, value in self.by_key.items():
            row = {"key": key, **value}
            row["open_trades"] = row.get("open_trades", 0)
            row["closed_trades"] = row.get(
                "closed_trades", row.get("trades", 0) - row["open_trades"]
            )
            row["breakevens"] = row.get("breakevens", 0)
            row["losses"] = row.get("losses", 0)
            closed = row["closed_trades"]
            row["expectancy_r"] = round(row.get("total_r", 0.0) / closed, 3) if closed else 0.0
            ranking.append(row)
        ranking.sort(key=lambda row: (-row["expectancy_r"], -row.get("total_r", 0.0), row["key"]))
        return {
            "trades": self.trades, "wins": self.wins, "losses": self.losses,
            "win_rate": round(self.win_rate, 3), "expectancy_r": round(self.expectancy_r, 3),
            "total_r": round(self.total_r, 2), "max_drawdown_r": round(self.max_drawdown_r, 2),
            "profit_factor": pf, "open_trades": self.open_trades,
            "closed_trades": self.closed_trades, "breakevens": self.breakevens,
            "ranking": ranking,
        }


def exit_for(direction: str, stop: float, *, low: float, high: float,
             close: float, trend: int) -> Optional[tuple[str, float]]:
    """Single exit rule shared by the backtest and the live ledger.

    Stop has precedence and is tested on the bar's low/high (intrabar worst
    case); a Supertrend flip on close exits at the close. Returns
    ``("stop_loss", stop)``, ``("supertrend_exit", close)`` or ``None``.
    A non-positive wick is treated as missing data (no stop test).
    """
    if direction == "long" and low and low <= stop:
        return ("stop_loss", stop)
    if direction == "short" and high and high >= stop:
        return ("stop_loss", stop)
    if direction == "long" and trend == -1:
        return ("supertrend_exit", close)
    if direction == "short" and trend == 1:
        return ("supertrend_exit", close)
    return None


def _signal_at(bars: List[Dict[str, Any]], i: int, closes: List[float],
               dema_series: List[Optional[float]], st: List[SupertrendPoint]) -> Dict[str, Any]:
    """Signal dict for bar ``i`` in the same format as ``latest_signal``."""
    d = dema_series[i]
    point = st[i]
    if d is None or point.line is None:
        # Keep the per-bar "time" even while warming up: consumers key off it
        # (alert_worker.intent_inputs raised KeyError: 'time' on these).
        return {"ready": False, "time": str(bars[i].get("time") or "")}
    close = closes[i]
    plan: Dict[str, Any]
    if point.trend == 1:
        plan = {"side": "long", "stop": point.up, "exit": "close below Supertrend"}
    else:
        plan = {"side": "short", "stop": point.dn, "exit": "close above Supertrend"}
    return {
        "ready": True,
        "time": str(bars[i].get("time") or ""),
        "close": close,
        "bar_high": float(bars[i].get("high") or 0.0),
        "bar_low": float(bars[i].get("low") or 0.0),
        "dema": round(d, 5),
        "above_dema": close > d,
        "trend": point.trend,
        "supertrend_line": round(point.line, 5),
        "flipped_on_last_bar": point.flipped,
        "entry_armed": bool(point.flipped and ((point.trend == 1 and close > d) or (point.trend == -1 and close < d))),
        "plan": plan,
    }


def signal_series(bars: List[Dict[str, Any]], *, dema_length: int = 200,
                  atr_period: int = 12, atr_multiplier: float = 3.0) -> List[Dict[str, Any]]:
    """One signal dict per bar, same format as ``latest_signal``.

    ``{"ready": False}`` while the indicators do not exist yet.
    """
    closes = [float(b.get("close") or 0.0) for b in bars]
    dema_series = dema(closes, dema_length)
    st = supertrend(bars, atr_period, atr_multiplier)
    return [_signal_at(bars, i, closes, dema_series, st) for i in range(len(bars))]


def _summarize_trades(trades: List[BtTrade]) -> BtStats:
    """Aggregate closed and open trades without hiding breakeven outcomes."""
    stats = BtStats()
    equity = 0.0
    peak = 0.0
    gross_win = gross_loss = 0.0
    for trade in trades:
        outcome = trade.outcome
        stats.trades += 1
        if trade.exit_price is not None:
            stats.closed_trades += 1
        else:
            stats.open_trades += 1
        if outcome == "WIN":
            stats.wins += 1
            gross_win += trade.profit_r
        elif outcome == "LOSS":
            stats.losses += 1
            gross_loss += abs(trade.profit_r)
        elif outcome == "BREAKEVEN":
            stats.breakevens += 1
        stats.total_r += trade.profit_r
        equity += trade.profit_r
        peak = max(peak, equity)
        stats.max_drawdown_r = max(stats.max_drawdown_r, peak - equity)

        key = f"{trade.symbol}|{trade.direction}"
        bucket = stats.by_key.setdefault(key, {
            "trades": 0, "wins": 0, "losses": 0, "total_r": 0.0,
            "closed_trades": 0, "open_trades": 0, "breakevens": 0,
            "expectancy_r": 0.0,
        })
        bucket["trades"] += 1
        bucket["wins"] += 1 if outcome == "WIN" else 0
        bucket["losses"] += 1 if outcome == "LOSS" else 0
        bucket["closed_trades"] += 1 if trade.exit_price is not None else 0
        bucket["open_trades"] += 1 if trade.exit_price is None else 0
        bucket["breakevens"] += 1 if outcome == "BREAKEVEN" else 0
        bucket["total_r"] = round(bucket["total_r"] + trade.profit_r, 2)

    for bucket in stats.by_key.values():
        closed = bucket["closed_trades"]
        bucket["expectancy_r"] = bucket["total_r"] / closed if closed else 0.0
    closed = stats.closed_trades
    stats.win_rate = stats.wins / closed if closed else 0.0
    stats.expectancy_r = stats.total_r / closed if closed else 0.0
    stats.profit_factor = gross_win / gross_loss if gross_loss else (float("inf") if gross_win else 0.0)
    return stats


def run_backtest(bars: List[Dict[str, Any]], *, symbol: str, dema_length: int = 200,
                 atr_period: int = 12, atr_multiplier: float = 3.0,
                 exit_mode: str = "flip", min_hold_bars: int = 0,
                 timeframe: str = "") -> Dict[str, Any]:
    """Replay the strategy over closed bars and return trades + stats.

    Rules (operator spec):
    * long entry: close > DEMA and Supertrend flips bullish on this bar;
      stop at the flip band (``up``), exit when Supertrend flips bearish.
    * short entry: close < DEMA and Supertrend flips bearish; stop at ``dn``,
      exit when Supertrend flips bullish.
    * one position at a time; exit is decided by :func:`exit_for` — stop
      first (intrabar worst case on the bar's low/high), then the flip.
    * re-entry on the flip bar IS allowed (aligns the backtest with the live
      tracker and the Pine script): after a flip-exit, the same bar can open
      the opposite trade.
    """
    if exit_mode not in {"flip", "stop_only"} or min_hold_bars < 0:
        raise ValueError("Invalid replay exit policy")
    from services.backtest_contract import normalize_timeframe
    timeframe = normalize_timeframe(timeframe)
    closes = [float(b.get("close") or 0.0) for b in bars]
    dema_series = dema(closes, dema_length)
    st = supertrend(bars, atr_period, atr_multiplier)
    trades: List[BtTrade] = []
    open_trade: Optional[BtTrade] = None
    entry_index = 0

    for i, b in enumerate(bars):
        close = closes[i]
        point = st[i]
        d = dema_series[i]
        t_iso = str(b.get("time") or "")
        if d is None or point.line is None or not close:
            continue

        if open_trade is not None:
            exit_res = exit_for(open_trade.direction, open_trade.stop_loss,
                                low=float(b.get("low") or 0.0), high=float(b.get("high") or 0.0),
                                close=close, trend=point.trend)
            if exit_res and exit_res[0] == "supertrend_exit" and (exit_mode == "stop_only" or i - entry_index < min_hold_bars):
                exit_res = None
            if exit_res is not None:
                reason, price = exit_res
                open_trade.exit_time, open_trade.exit_price, open_trade.exit_reason = t_iso, price, reason
                risk = abs(open_trade.entry_price - open_trade.stop_loss)
                move = (open_trade.exit_price - open_trade.entry_price) if open_trade.direction == "long" \
                    else (open_trade.entry_price - open_trade.exit_price)
                open_trade.profit_r = move / risk if risk else 0.0
                trades.append(open_trade)
                open_trade = None
            # No continue: the flip bar may open the opposite trade below.

        if open_trade is None and point.flipped:
            direction = None
            stop = None
            if point.trend == 1 and close > d:      # buy signal above DEMA
                direction, stop = "long", point.up
            elif point.trend == -1 and close < d:   # sell signal below DEMA
                direction, stop = "short", point.dn
            if direction is not None and valid_initial_stop(direction, close, stop):
                entry_index = i
                open_trade = BtTrade(symbol=symbol, direction=direction, entry_time=t_iso,
                                     entry_price=close, stop_loss=float(stop))

    if open_trade is not None:
        open_trade.exit_reason = "end_of_data"
        trades.append(open_trade)

    stats = BtStats()
    equity = 0.0
    peak = 0.0
    gross_win = gross_loss = 0.0
    for t in trades:
        stats.trades += 1
        if t.outcome == "WIN":
            stats.wins += 1
            gross_win += t.profit_r
        elif t.outcome == "LOSS":
            stats.losses += 1
            gross_loss += abs(t.profit_r)
        elif t.outcome == "OPEN":
            stats.open_trades += 1
        stats.total_r += t.profit_r
        equity += t.profit_r
        peak = max(peak, equity)
        stats.max_drawdown_r = max(stats.max_drawdown_r, peak - equity)
        key = (f"{t.symbol}|{timeframe}|{t.direction}" if timeframe
                       else f"{t.symbol}|{t.direction}")
        bucket = stats.by_key.setdefault(key, {"trades": 0, "wins": 0, "total_r": 0.0})
        bucket["trades"] += 1
        bucket["wins"] += 1 if t.outcome == "WIN" else 0
        bucket["total_r"] = round(bucket["total_r"] + t.profit_r, 2)
    closed_count = stats.trades - stats.open_trades
    stats.win_rate = stats.wins / closed_count if closed_count else 0.0
    stats.expectancy_r = stats.total_r / closed_count if closed_count else 0.0
    stats.profit_factor = gross_win / gross_loss if gross_loss else (float("inf") if gross_win else 0.0)
    return {
        "symbol": symbol, "timeframe": timeframe, "bars": len(bars),
        "config": {"dema_length": dema_length, "atr_period": atr_period, "atr_multiplier": atr_multiplier,
                   "exit_mode": exit_mode, "min_hold_bars": min_hold_bars},
        "stats": stats.as_dict(),
        "trades": [t.__dict__ for t in trades],
    }


def latest_signal(bars: List[Dict[str, Any]], *, dema_length: int = 200,
                  atr_period: int = 12, atr_multiplier: float = 3.0) -> Dict[str, Any]:
    """Current indicator state for the live console (last item of
    :func:`signal_series`): DEMA, Supertrend band, trend, whether the last
    closed bar was a signal, and the trade plan."""
    if not bars:
        return {"ready": False}
    return signal_series(bars, dema_length=dema_length, atr_period=atr_period,
                         atr_multiplier=atr_multiplier)[-1]


def _median(values: List[Optional[float]]) -> Optional[float]:
    xs = sorted(v for v in values if v is not None)
    if not xs:
        return None
    m = len(xs) // 2
    return xs[m] if len(xs) % 2 else (xs[m - 1] + xs[m]) / 2.0


def dst_risk_context(bars: List[Dict[str, Any]], sigs: List[Dict[str, Any]],
                     *, dema_length: int = 200) -> dict:
    """Real risk context for the DST risk gate.

    ``{"atr_ratio": ATR(12) at the last bar ÷ median ATR of the last 100 bars,
    "dema_distance_atr": |close − dema| ÷ ATR, "flips_last_50": int}``.

    ``dema_distance_atr`` uses the SAME DEMA length as the strategy's signal
    (Task 5 defines DEMA(200) convergence as the DST standard), so pass the
    length the caller used for ``signal_series`` — the worker passes
    ``config.DST_DEMA_LENGTH``.

    Returns ``None`` values (instead of crashing) when there isn't enough
    history to compute a measure; ``flips_last_50`` is still counted.
    """
    n = len(bars)
    if not sigs:
        return {"atr_ratio": None, "dema_distance_atr": None, "flips_last_50": 0}

    closes = [float(b.get("close") or 0.0) for b in bars]
    atr_series = wilder_atr(bars, 12)
    dema_series = dema(closes, dema_length)

    atr_now = atr_series[-1] if atr_series else None
    last = sigs[-1]

    # ATR ratio: current ATR ÷ median ATR over the last 100 bars (needs >=100 bars).
    atr_ratio = None
    if atr_now is not None and n >= 100:
        med = _median(atr_series[n - 100:])
        atr_ratio = atr_now / med if med else None

    # DEMA distance in ATR units (needs dema value defined).
    dema_distance_atr = None
    d = dema_series[-1] if dema_series else None
    close = closes[-1] if closes else 0.0
    if atr_now and d is not None and atr_now > 0:
        dema_distance_atr = abs(close - d) / atr_now

    flips_last_50 = sum(1 for s in sigs[-50:] if s.get("flipped_on_last_bar"))

    return {"atr_ratio": atr_ratio, "dema_distance_atr": dema_distance_atr,
            "flips_last_50": flips_last_50}
