"""Real-time scanner service.

Centralizes "background" tasks that should run during real-time UI refreshes,
without duplicating loops inside tab render functions.

Current responsibilities:
- Check watchlist price alerts
- Run throttled Smart Money watchlist signal scan (for alerting)
- Run registered indicator scans (divergence, patterns, etc.)

This service is designed to be stored in Streamlit session state.
"""

from __future__ import annotations

import logging
import time
from typing import Optional, TYPE_CHECKING
from utils.constants import TIMEFRAME_MAP

if TYPE_CHECKING:
    from services.indicators.indicator_scanner import IndicatorScanner

logger = logging.getLogger(__name__)


class RealtimeScanner:
    """Runs lightweight background scans during UI refresh."""

    def __init__(
        self,
        *,
        data_storage,
        asset_service,
        price_alert_service,
        smart_money_service,
        smart_money_automation,
        mt5_service,
        default_sm_interval_s: float = 30.0,
        indicator_scanner: Optional["IndicatorScanner"] = None,
    ):
        self.data_storage = data_storage
        self.asset_service = asset_service
        self.price_alert_service = price_alert_service
        self.smart_money_service = smart_money_service
        self.smart_money_automation = smart_money_automation
        self.mt5_service = mt5_service

        self.default_sm_interval_s = float(default_sm_interval_s)
        self._last_sm_scan_ts: float = 0.0
        
        # Indicator scanner for divergence, patterns, etc.
        self.indicator_scanner = indicator_scanner

    def run_watchlist_tasks(self) -> None:
        """Run all watchlist-driven background tasks."""
        if not getattr(self.mt5_service, "connected", False):
            return

        watchlist = self.data_storage.load_watchlist()
        if not watchlist:
            return

        self._check_price_alerts_for_watchlist(watchlist)
        self._run_smart_money_watchlist_scan(watchlist)
        self._run_indicator_scan(watchlist)

    def _check_price_alerts_for_watchlist(self, watchlist: list[str]) -> None:
        for symbol in watchlist:
            try:
                price_data = self.asset_service.get_current_price(symbol)
                if not price_data:
                    continue

                current_price = (
                    price_data.get("last")
                    or price_data.get("bid")
                    or price_data.get("ask")
                )
                if isinstance(current_price, (int, float)) and current_price > 0:
                    self.price_alert_service.check_price_alerts(symbol, float(current_price))
            except Exception as e:
                logger.debug("Error checking price alerts for %s: %s", symbol, e)

    def _run_smart_money_watchlist_scan(self, watchlist: list[str]) -> None:
        # Allow overriding scan interval via stored config (optional key).
        sm_config = self.data_storage.load_smart_money_config()
        sm_interval_s = float(sm_config.get("watchlist_scan_interval_s", self.default_sm_interval_s))

        now = time.time()
        if now - self._last_sm_scan_ts < sm_interval_s:
            return
        self._last_sm_scan_ts = now

        tf_label = sm_config.get("default_timeframe", "H1")
        candles = int(sm_config.get("default_candles_count", 1000))
        signal_alerts_enabled = bool(sm_config.get("signal_alerts_enabled", True))

        timeframe = TIMEFRAME_MAP.get(tf_label)
        if not signal_alerts_enabled or timeframe is None:
            return

        for symbol in watchlist:
            try:
                sm_data = self.smart_money_service.get_all_data(
                    symbol, timeframe, count=candles
                )
                if not sm_data:
                    continue

                # SmartMoneyAutomation now handles BOTH Legacy and SMC Flow logic internally.
                # It also handles de-dupe, alerting, and persistence for both.
                self.smart_money_automation.generate_signal(
                    symbol, timeframe, sm_data, data_storage=self.data_storage
                )
            except Exception as e:
                logger.exception("Error running Smart Money scan for %s: %s", symbol, e)

    def _run_indicator_scan(self, watchlist: list[str]) -> None:
        """
        Run registered indicator scans for watchlist symbols.
        
        This delegates to IndicatorScanner which handles:
        - Per-indicator throttling
        - Alert deduplication
        - Notification triggering
        """
        if self.indicator_scanner is None:
            return
        
        try:
            self.indicator_scanner.scan_all(watchlist)
        except Exception as e:
            logger.debug("Error running indicator scan: %s", e)

