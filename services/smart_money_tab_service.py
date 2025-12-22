"""Smart Money tab service.

Encapsulates non-UI logic for the Smart Money tab:
- Load/save Smart Money config
- Watchlist access
- Recent/historical signals view models (formatting + dedupe)
- Price alerts for a selected symbol

This keeps `tabs/smart_money/main.py` focused on rendering.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd


@dataclass(frozen=True)
class SmartMoneyUiConfig:
    default_timeframe: str
    default_candles_count: int
    show_structure: bool
    show_order_blocks: bool
    show_fair_value_gaps: bool
    show_premium_discount: bool
    auto_execution_enabled: bool
    min_confluence_score: int
    default_volume: float
    signal_alerts_enabled: bool
    day_trading_enabled: bool
    atr_period: int
    sl_atr_multiplier: float
    tp_atr_multiplier: float


class SmartMoneyTabService:
    def __init__(self, *, data_storage, price_alert_service):
        self.data_storage = data_storage
        self.price_alert_service = price_alert_service

    def get_watchlist(self) -> List[str]:
        return self.data_storage.load_watchlist()

    def load_config(self) -> Dict[str, Any]:
        return self.data_storage.load_smart_money_config()

    def save_config(self, config: Dict[str, Any]) -> None:
        self.data_storage.save_smart_money_config(config)

    def load_ui_config(self) -> SmartMoneyUiConfig:
        c = self.load_config()
        return SmartMoneyUiConfig(
            default_timeframe=c.get('default_timeframe', 'H1'),
            default_candles_count=int(c.get('default_candles_count', 1000)),
            show_structure=bool(c.get('show_structure', True)),
            show_order_blocks=bool(c.get('show_order_blocks', True)),
            show_fair_value_gaps=bool(c.get('show_fair_value_gaps', True)),
            show_premium_discount=bool(c.get('show_premium_discount', True)),
            auto_execution_enabled=bool(c.get('auto_execution_enabled', False)),
            min_confluence_score=int(c.get('min_confluence_score', 60)),
            default_volume=float(c.get('default_volume', 0.01)),
            signal_alerts_enabled=bool(c.get('signal_alerts_enabled', True)),
            day_trading_enabled=bool(c.get('day_trading_enabled', False)),
            atr_period=int(c.get('atr_period', 14)),
            sl_atr_multiplier=float(c.get('sl_atr_multiplier', 1.5)),
            tp_atr_multiplier=float(c.get('tp_atr_multiplier', 3.0)),
        )

    def list_recent_signals_df(self, *, limit: int = 10) -> pd.DataFrame:
        signals = self.data_storage.get_smart_money_signals(limit=limit)
        rows = []
        for s in signals or []:
            rows.append(
                {
                    'Time': s.get('timestamp', ''),
                    'Symbol': s.get('symbol', ''),
                    'Action': s.get('action', ''),
                    'Entry': s.get('entry_price', None),
                    'Score': s.get('confluence_score', 0),
                }
            )

        df = pd.DataFrame(rows)
        if 'Entry' in df.columns:
            df['Entry'] = df['Entry'].apply(
                lambda v: f"{v:.5f}" if isinstance(v, (int, float)) else v
            )
        return df

    def list_historical_signals(self, *, symbol: str, limit: int = 100) -> List[Dict[str, Any]]:
        return self.data_storage.get_smart_money_signals(limit=limit, symbol=symbol)

    def list_symbol_price_alerts(self, *, symbol: str) -> List[Dict[str, Any]]:
        all_alerts = self.price_alert_service.get_price_alerts()
        return [a for a in all_alerts if a.get('symbol') == symbol and a.get('enabled', True)]

    def list_symbol_signals_deduped_df(self, *, symbol: str, limit: int = 50) -> pd.DataFrame:
        signals = self.data_storage.get_smart_money_signals(limit=limit, symbol=symbol)
        if not signals:
            return pd.DataFrame()

        unique: list[Dict[str, Any]] = []
        seen: set[Tuple[Any, Any, Any, Any]] = set()
        for s in signals:
            price = round(float(s.get('entry_price', 0) or 0), 5)
            key = (s.get('symbol'), s.get('action'), s.get('timeframe'), price)
            if key not in seen:
                seen.add(key)
                unique.append(s)

        df = pd.DataFrame(unique)
        return df
