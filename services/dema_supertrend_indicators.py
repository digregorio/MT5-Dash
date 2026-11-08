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
    open_trades: int = 0
    by_key: Dict[str, Dict[str, Any]] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, Any]:
        # profit_factor=inf (all-wins backtest) is not JSON-serializable — the
        # route would 500. None reads as "no losing trade" downstream.
        pf = round(self.profit_factor, 3) if self.profit_factor != float("inf") else None
        return {
            "trades": self.trades, "wins": self.wins, "losses": self.losses,
            "win_rate": round(self.win_rate, 3), "expectancy_r": round(self.expectancy_r, 3),
            "total_r": round(self.total_r, 2), "max_drawdown_r": round(self.max_drawdown_r, 2),
            "profit_factor": pf, "open_trades": self.open_trades,
            "ranking": sorted(
                ({"key": k, **v} for k, v in self.by_key.items()),
                key=lambda r: -r.get("expectancy_r", 0.0),
            ),
        }


def run_backtest(bars: List[Dict[str, Any]], *, symbol: str, dema_length: int = 200,
                 atr_period: int = 12, atr_multiplier: float = 3.0) -> Dict[str, Any]:
    """Replay the strategy over closed bars and return trades + stats.

    Rules (operator spec):
    * long entry: close > DEMA and Supertrend flips bullish on this bar;
      stop at the flip band (``up``), exit when Supertrend flips bearish.
    * short entry: close < DEMA and Supertrend flips bearish; stop at ``dn``,
      exit when Supertrend flips bullish.
    * one position at a time; opposite flip while in a trade = exit (and the
      same bar may not re-enter in the opposite direction — the DEMA filter
      decides on the NEXT flip).
    """
    closes = [float(b.get("close") or 0.0) for b in bars]
    dema_series = dema(closes, dema_length)
    st = supertrend(bars, atr_period, atr_multiplier)
    trades: List[BtTrade] = []
    open_trade: Optional[BtTrade] = None

    for i, b in enumerate(bars):
        close = closes[i]
        point = st[i]
        d = dema_series[i]
        t_iso = str(b.get("time") or "")
        if d is None or point.line is None or not close:
            continue

        if open_trade is not None:
            # stop first (intrabar worst case), then Supertrend flip exit.
            if open_trade.direction == "long" and close <= open_trade.stop_loss:
                open_trade.exit_time, open_trade.exit_price, open_trade.exit_reason = t_iso, open_trade.stop_loss, "stop_loss"
            elif open_trade.direction == "short" and close >= open_trade.stop_loss:
                open_trade.exit_time, open_trade.exit_price, open_trade.exit_reason = t_iso, open_trade.stop_loss, "stop_loss"
            elif open_trade.direction == "long" and point.trend == -1:
                open_trade.exit_time, open_trade.exit_price, open_trade.exit_reason = t_iso, close, "supertrend_exit"
            elif open_trade.direction == "short" and point.trend == 1:
                open_trade.exit_time, open_trade.exit_price, open_trade.exit_reason = t_iso, close, "supertrend_exit"
            if open_trade.exit_price is not None:
                risk = abs(open_trade.entry_price - open_trade.stop_loss)
                move = (open_trade.exit_price - open_trade.entry_price) if open_trade.direction == "long" \
                    else (open_trade.entry_price - open_trade.exit_price)
                open_trade.profit_r = move / risk if risk else 0.0
                trades.append(open_trade)
                open_trade = None
            continue

        if point.flipped:
            if point.trend == 1 and close > d:      # buy signal above DEMA
                open_trade = BtTrade(symbol=symbol, direction="long", entry_time=t_iso,
                                     entry_price=close, stop_loss=point.up or close)
            elif point.trend == -1 and close < d:   # sell signal below DEMA
                open_trade = BtTrade(symbol=symbol, direction="short", entry_time=t_iso,
                                     entry_price=close, stop_loss=point.dn or close)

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
        else:
            stats.open_trades += 1
        stats.total_r += t.profit_r
        equity += t.profit_r
        peak = max(peak, equity)
        stats.max_drawdown_r = max(stats.max_drawdown_r, peak - equity)
        key = f"{t.symbol}|{t.direction}"
        bucket = stats.by_key.setdefault(key, {"trades": 0, "wins": 0, "total_r": 0.0})
        bucket["trades"] += 1
        bucket["wins"] += 1 if t.outcome == "WIN" else 0
        bucket["total_r"] = round(bucket["total_r"] + t.profit_r, 2)
    stats.win_rate = stats.wins / stats.trades if stats.trades else 0.0
    stats.expectancy_r = stats.total_r / stats.trades if stats.trades else 0.0
    stats.profit_factor = gross_win / gross_loss if gross_loss else (float("inf") if gross_win else 0.0)
    return {
        "symbol": symbol, "bars": len(bars),
        "config": {"dema_length": dema_length, "atr_period": atr_period, "atr_multiplier": atr_multiplier},
        "stats": stats.as_dict(),
        "trades": [t.__dict__ for t in trades[-200:]],
    }


def latest_signal(bars: List[Dict[str, Any]], *, dema_length: int = 200,
                  atr_period: int = 12, atr_multiplier: float = 3.0) -> Dict[str, Any]:
    """Current indicator state for the live console: DEMA, Supertrend band,
    trend, whether the last closed bar was a signal, and the trade plan."""
    closes = [float(b.get("close") or 0.0) for b in bars]
    d = dema(closes, dema_length)
    st = supertrend(bars, atr_period, atr_multiplier)
    if not bars or d[-1] is None or st[-1].line is None:
        return {"ready": False}
    i = len(bars) - 1
    close = closes[i]
    point = st[i]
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
        "dema": round(d[-1], 5),
        "above_dema": close > d[-1],
        "trend": point.trend,
        "supertrend_line": round(point.line, 5),
        "flipped_on_last_bar": point.flipped,
        "entry_armed": bool(point.flipped and ((point.trend == 1 and close > d[-1]) or (point.trend == -1 and close < d[-1]))),
        "plan": plan,
    }
