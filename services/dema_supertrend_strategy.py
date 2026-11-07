"""
DEMA Supertrend Strategy for MT5 Dash

Strategy Logic:
- Long: Price > DEMA(200) AND Supertrend turns bullish (trend flips from -1 to 1)
- Short: Price < DEMA(200) AND Supertrend turns bearish (trend flips from 1 to -1)
- Exit: Close below Supertrend (for longs) / Close above Supertrend (for shorts)
- Stop Loss: Placed at the signal level (price where trend changed)
- Stop Loss trailing: Optional ATR-based trailing after entry

Ranking & Backtest:
- Tracks performance per symbol, session, killzone
- Ranks by Expectancy > Win Rate > Profit Factor
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List
import json
from pathlib import Path

import logging

logger = logging.getLogger("dema_supertrend")

CONFIG_PATH = Path("data/dema_supertrend_config.json")
HISTORY_PATH = Path("data/dema_supertrend_history.json")
RANKING_PATH = Path("data/dema_supertrend_ranking.json")


@dataclass
class DeSupertrendConfig:
    dema_length: int = 200
    atr_period: int = 12
    atr_multiplier: float = 3.0
    timeframe: str = "M15"
    symbol: str = ""
    enabled: bool = False
    max_positions: int = 3
    max_daily_loss: float = 200.0
    risk_per_trade_percent: float = 0.5
    trailing_stop_enabled: bool = True
    trailing_stop_activation_pct: float = 1.0
    trailing_stop_distance_atr: float = 1.5
    min_confidence: float = 0.6
    max_spread_points: int = 10


@dataclass
class TradeResult:
    symbol: str
    entry_time: datetime
    exit_time: Optional[datetime]
    direction: str  # "long" or "short"
    entry_price: float
    exit_price: Optional[float]
    stop_loss: float
    take_profit: Optional[float]
    lots: float
    profit_usd: float
    profit_r: float  # In multiples of R (risk)
    outcome: str  # "WIN", "LOSS", "BREAKEVEN", "OPEN"
    session: str  # "asia", "london", "ny", "overlap"
    killzone: str  # e.g., "ny_am_kz", "london_kz"
    reason: str  # exit reason


@dataclass
class RankingEntry:
    key: str  # symbol|session|killzone
    total_trades: int = 0
    wins: int = 0
    losses: int = 0
    net_profit: float = 0.0
    win_rate: float = 0.0
    expectancy: float = 0.0
    profit_factor: float = 0.0
    max_drawdown: float = 0.0
    sharpe: float = 0.0
    last_trade_at: Optional[str] = None


class DeSupertrendStrategy:
    def __init__(self, config: Optional[DeSupertrendConfig] = None):
        self.config = config or DeSupertrendConfig()
        self.history: List[TradeResult] = []
        self.ranking: Dict[str, RankingEntry] = {}
        self.open_trades: Dict[str, TradeResult] = {}
        self.daily_loss_today: float = 0.0
        self.last_reset_date: Optional[str] = None

        self._load_persistence()

    # ------------------------------------------------------------------ Persistence
    def _load_persistence(self) -> None:
        try:
            if CONFIG_PATH.exists():
                cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
                for k, v in cfg.items():
                    if hasattr(self.config, k):
                        setattr(self.config, k, v)
            if HISTORY_PATH.exists():
                data = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
                self.history = [TradeResult(**t) for t in data]
            if RANKING_PATH.exists():
                data = json.loads(RANKING_PATH.read_text(encoding="utf-8"))
                self.ranking = {k: RankingEntry(**v) for k, v in data.items()}
        except Exception as exc:
            logger.warning("Failed to load persistence: %s", exc)

    def save_persistence(self) -> None:
        try:
            CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
            CONFIG_PATH.write_text(json.dumps(self.config.__dict__, indent=1), encoding="utf-8")
            HISTORY_PATH.write_text(json.dumps([t.__dict__ for t in self.history], indent=1, default=str), encoding="utf-8")
            RANKING_PATH.write_text(json.dumps({k: v.__dict__ for k, v in self.ranking.items()}, indent=1), encoding="utf-8")
        except Exception as exc:
            logger.error("Failed to save persistence: %s", exc)

    # ------------------------------------------------------------------ Core decision
    def evaluate_entry(
        self,
        close_price: float,
        dema_value: float,
        st_trend: int,  # 1 bullish, -1 bearish
        st_trend_prev: int,
        st_up: Optional[float],
        st_down: Optional[float],
        symbol: str,
        session: str,
        killzone: str,
        lot_size: float,
        now: datetime,
        has_open_position: bool = False,
    ) -> Optional[TradeResult]:
        """
        Decide entry.
        Returns a TradeResult if entry triggered, else None.
        """
        if self.config.enabled is False:
            return None
        if has_open_position:
            return None

        daily_loss_limit = self.config.max_daily_loss
        today_date = now.date().isoformat()
        if self.last_reset_date != today_date:
            self.daily_loss_today = 0.0
            self.last_reset_date = today_date
        if self.daily_loss_today <= -abs(daily_loss_limit):
            return None  # daily loss cap hit

        # Long conditions
        long_condition = (
            close_price > dema_value
            and st_trend == 1
            and st_trend_prev == -1
        )

        short_condition = (
            close_price < dema_value
            and st_trend == -1
            and st_trend_prev == 1
        )

        if long_condition:
            stop_loss = st_up if st_up else close_price * 0.99
            return TradeResult(
                symbol=symbol,
                entry_time=now,
                exit_time=None,
                direction="long",
                entry_price=close_price,
                exit_price=None,
                stop_loss=stop_loss,
                take_profit=None,
                lots=lot_size,
                profit_usd=0.0,
                profit_r=0.0,
                outcome="OPEN",
                session=session,
                killzone=killzone,
                reason="entry_long",
            )

        if short_condition:
            stop_loss = st_down if st_down else close_price * 1.01
            return TradeResult(
                symbol=symbol,
                entry_time=now,
                exit_time=None,
                direction="short",
                entry_price=close_price,
                exit_price=None,
                stop_loss=stop_loss,
                take_profit=None,
                lots=lot_size,
                profit_usd=0.0,
                profit_r=0.0,
                outcome="OPEN",
                session=session,
                killzone=killzone,
                reason="entry_short",
            )

        return None

    def evaluate_exit(self, trade: TradeResult, close_price: float, st_trend: int, now: datetime) -> Optional[TradeResult]:
        """
        Check exit conditions for an open trade.
        Returns updated trade if exit triggered.
        """
        if trade.outcome != "OPEN":
            return None

        hit_stop = False
        if trade.direction == "long":
            if close_price <= trade.stop_loss:
                trade.exit_price = trade.stop_loss
                trade.exit_time = now
                trade.outcome = "LOSS"
                trade.reason = "stop_loss"
                hit_stop = True
            elif st_trend == -1:  # price closed below Supertrend
                trade.exit_price = close_price
                trade.exit_time = now
                trade.outcome = "WIN" if close_price > trade.entry_price else "LOSS"
                trade.reason = "supertrend_exit"
        else:  # short
            if close_price >= trade.stop_loss:
                trade.exit_price = trade.stop_loss
                trade.exit_time = now
                trade.outcome = "LOSS"
                trade.reason = "stop_loss"
                hit_stop = True
            elif st_trend == 1:
                trade.exit_price = close_price
                trade.exit_time = now
                trade.outcome = "WIN" if close_price < trade.entry_price else "LOSS"
                trade.reason = "supertrend_exit"

        if trade.exit_price is not None:
            # Calculate profit in USD (assume 1 lot = 100k, pip values vary - simplified)
            point_value = 10.0  # USD per point per standard lot - simplified
            if trade.direction == "long":
                gross = (trade.exit_price - trade.entry_price) * trade.lots * point_value
            else:
                gross = (trade.entry_price - trade.exit_price) * trade.lots * point_value
            trade.profit_usd = gross

            # R multiples: risk = |entry - stop_loss|
            risk = abs(trade.entry_price - trade.stop_loss) * trade.lots * point_value
            trade.profit_r = gross / risk if risk > 0 else 0.0

            self.daily_loss_today += gross if gross < 0 else 0.0

            # Record to history & ranking
            self.history.append(trade)
            self._update_ranking(trade)

        return trade

    # ------------------------------------------------------------------ Ranking
    def _ranking_key(self, trade: TradeResult) -> str:
        return f"{trade.symbol}|{trade.session}|{trade.killzone}"

    def _update_ranking(self, trade: TradeResult) -> None:
        key = self._ranking_key(trade)
        entry = self.ranking.get(key)
        if entry is None:
            entry = RankingEntry(key=key)
            self.ranking[key] = entry

        entry.total_trades += 1
        if trade.outcome == "WIN":
            entry.wins += 1
        elif trade.outcome == "LOSS":
            entry.losses += 1
        entry.net_profit += trade.profit_usd
        entry.win_rate = entry.wins / entry.total_trades if entry.total_trades else 0.0
        wins_sum = sum(t.profit_usd for t in self.history if self._ranking_key(t) == key and t.outcome == "WIN")
        losses_sum = abs(sum(t.profit_usd for t in self.history if self._ranking_key(t) == key and t.outcome == "LOSS"))
        entry.profit_factor = wins_sum / losses_sum if losses_sum > 0 else float("inf") if wins_sum > 0 else 0.0
        entry.expectancy = entry.net_profit / entry.total_trades if entry.total_trades else 0.0
        entry.last_trade_at = trade.exit_time.isoformat() if trade.exit_time else trade.entry_time.isoformat()

    def get_ranking(self, sort_by: str = "expectancy") -> List[RankingEntry]:
        entries = list(self.ranking.values())
        reverse = sort_by != "max_drawdown"
        return sorted(entries, key=lambda e: getattr(e, sort_by, 0), reverse=reverse)[:20]

    def get_stats(self) -> Dict[str, Any]:
        if not self.history:
            return {
                "total_trades": 0,
                "wins": 0,
                "losses": 0,
                "win_rate": 0.0,
                "net_profit": 0.0,
                "expectancy": 0.0,
                "profit_factor": 0.0,
                "max_drawdown": 0.0,
            }
        total = len(self.history)
        wins = sum(1 for t in self.history if t.outcome == "WIN")
        losses = sum(1 for t in self.history if t.outcome == "LOSS")
        net = sum(t.profit_usd for t in self.history)
        win_rate = wins / total if total else 0.0
        wins_sum = sum(t.profit_usd for t in self.history if t.outcome == "WIN")
        losses_sum = abs(sum(t.profit_usd for t in self.history if t.outcome == "LOSS"))
        pf = wins_sum / losses_sum if losses_sum > 0 else float("inf") if wins_sum > 0 else 0.0
        expectancy = net / total if total else 0.0

        # Max drawdown (simplified peak-to-trough on cumulative equity)
        equity = 0.0
        peak = 0.0
        max_dd = 0.0
        for t in sorted(self.history, key=lambda x: x.entry_time):
            equity += t.profit_usd
            if equity > peak:
                peak = equity
            dd = peak - equity
            if dd > max_dd:
                max_dd = dd

        return {
            "total_trades": total,
            "wins": wins,
            "losses": losses,
            "win_rate": round(win_rate, 3),
            "net_profit": round(net, 2),
            "expectancy": round(expectancy, 3),
            "profit_factor": round(pf, 3),
            "max_drawdown": round(max_dd, 2),
            "open_positions": len(self.open_trades),
        }

    # ------------------------------------------------------------------ Ranking UI helper
    def to_dict(self) -> Dict[str, Any]:
        return {
            "config": self.config.__dict__,
            "stats": self.get_stats(),
            "ranking": [e.__dict__ for e in self.get_ranking()],
            "open_trades": {k: v.__dict__ for k, v in self.open_trades.items()},
            "recent_history": [t.__dict__ for t in self.history[-10:]],
        }
