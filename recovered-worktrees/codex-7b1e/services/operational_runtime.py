"""Single-process operational runtime for the FastAPI console."""
from __future__ import annotations

import logging
import math
import threading
from dataclasses import dataclass, field
from typing import Any, Optional

from config import MT5_LOGIN, MT5_PASSWORD, MT5_PATH, MT5_SERVER
from services.data_storage import DataStorage
from services.mt5_service import MT5Service
from services.trade_journal_service import TradeJournalService
from services.trade_automation import TradeAutomation
from services.position_manager import PositionManager
from services.profit_manager import ProfitManager
from services.alert_service import AlertService
from services.price_alert_service import PriceAlertService
from services.notification_service import NotificationService
from services.trade_safety_service import TradeSafetyService
from services.operational_bridge import OperationalBridge
from services.trade_history_service import TradeHistoryService
from config import OPERATIONAL_BRIDGE_DIR

logger = logging.getLogger(__name__)


@dataclass
class OperationalRuntime:
    storage: DataStorage
    mt5: MT5Service
    positions: PositionManager
    profit: ProfitManager
    alerts: AlertService
    automation: TradeAutomation
    journal: TradeJournalService
    safety: TradeSafetyService
    notifications: Optional[NotificationService] = None
    bridge: Optional[OperationalBridge] = None
    history: Optional[TradeHistoryService] = None
    running: bool = False
    state: str = "STOPPED"
    last_error: Optional[str] = None
    _thread: Optional[threading.Thread] = field(default=None, init=False, repr=False)
    _stop: threading.Event = field(default_factory=threading.Event, init=False, repr=False)
    _lock: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False)
    _cycle_positions_count: Optional[int] = field(default=None, init=False, repr=False)
    _cycle_position_tickets: set = field(default_factory=set, init=False, repr=False)
    _cycle_position_symbols: set = field(default_factory=set, init=False, repr=False)
    _last_good_account: Optional[dict[str, Any]] = field(default=None, init=False, repr=False)
    _last_good_positions: list = field(default_factory=list, init=False, repr=False)
    _last_ok_time: Optional[float] = field(default=None, init=False, repr=False)
    _last_publish_time: Optional[float] = field(default=None, init=False, repr=False)

    @classmethod
    def create(cls) -> "OperationalRuntime":
        storage = DataStorage()
        mt5 = MT5Service()
        positions = PositionManager(mt5)
        profit = ProfitManager(mt5, positions, storage)
        alerts = AlertService(storage)
        automation = TradeAutomation(mt5, positions, alerts, storage)
        # Persisted configuration is loaded but is not silently destroyed on restart.
        # Arming/disarming is an explicit operator action handled by the worker.
        journal = TradeJournalService(storage)
        price_alerts = PriceAlertService(alerts, storage)
        safety = TradeSafetyService(mt5_service=mt5, trade_automation=automation, alert_service=alerts)

        # Smart Money services
        from services.asset_service import AssetService
        from services.smart_money_automation.facade import SmartMoneyAutomation
        from services.indicators.indicator_scanner import IndicatorScanner
        from services.realtime_scanner import RealtimeScanner

        asset_service = AssetService(mt5)
        smart_money_automation = SmartMoneyAutomation(
            smart_money_service=asset_service,
            mt5_service=mt5,
            alert_service=alerts,
        )
        indicator_scanner = IndicatorScanner(
            data_storage=storage,
            asset_service=asset_service,
            alert_service=alerts,
            mt5_service=mt5,
        )
        realtime_scanner = RealtimeScanner(
            asset_service=asset_service,
            alert_service=alerts,
            data_storage=storage,
            mt5_service=mt5,
            indicator_scanner=indicator_scanner,
        )

        notifications = NotificationService(
            mt5_service=mt5,
            profit_manager=profit,
            alert_service=alerts,
            price_alert_service=price_alerts,
            data_storage=storage,
            trade_journal=journal,
            smart_money_automation=smart_money_automation,
            indicator_scanner=indicator_scanner,
            realtime_scanner=realtime_scanner,
        )
        bridge = OperationalBridge(OPERATIONAL_BRIDGE_DIR)
        history = TradeHistoryService(mt5, storage)
        return cls(storage, mt5, positions, profit, alerts, automation, journal, safety, notifications, bridge, history)

    def _last_ok_age(self) -> Optional[float]:
        if self._last_ok_time is None:
            return None
        import time as _time
        return max(0.0, _time.time() - self._last_ok_time)

    def _publish_status(self) -> None:
        # Never raises: a status publish must never kill the poll thread.
        try:
            if not self.bridge:
                return
            import time as _time
            now = _time.time()
            self._last_publish_time = now
            try:
                operation_cycle = self.storage.load_operation_cycle()
            except Exception:
                operation_cycle = {"started_at": None, "reason": "none"}
            self.bridge.publish_snapshot({
                "schema_version": 1,
                "state": self.state,
                "running": self.running,
                "worker_alive": True,
                "connected": bool(getattr(self.mt5, "connected", False)),
                "valid": False,
                "stale_data": True,
                "last_ok_age": self._last_ok_age(),
                "per_section_age": {"account": self._last_ok_age(), "positions": self._last_ok_age()},
                "error": self.last_error,
                "account": self._last_good_account or {},
                "account_last_good": self._last_good_account or {},
                "positions": list(self._last_good_positions or []),
                "positions_last_good": list(self._last_good_positions or []),
                "operation_cycle": operation_cycle,
                "automation": self._automation_snapshot(),
                "alerts": {},
                "profit_statistics": {},
                "account_statistics": {},
                "journal": {"items": [], "statistics": {}},
            })
        except Exception:
            logger.debug("Status publish failed", exc_info=True)

    def _start_poll_thread(self) -> None:
        self.running = True
        self._stop.clear()
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._poll_loop, name="OperationalPoller", daemon=True)
            self._thread.start()

    def start(self) -> tuple[bool, str]:
        with self._lock:
            if self.running:
                return True, "Runtime already running"
            self.state = "STARTING"
            self.last_error = None
            if self.bridge:
                try:
                    self.bridge.recover_processing()
                    self.bridge.cleanup()
                except Exception:
                    logger.debug("Bridge recover/cleanup failed", exc_info=True)
            connected, message = self.mt5.initialize(
                path=MT5_PATH, login=MT5_LOGIN, password=MT5_PASSWORD, server=MT5_SERVER
            )
            if not connected:
                # D0: never die — stay alive publishing MT5_UNAVAILABLE with last-good.
                self.state = "MT5_UNAVAILABLE"
                self.last_error = message
                self._publish_status()
                self._start_poll_thread()
                return True, f"Worker alive, MT5 unavailable: {message}"
            # Best-effort auxiliary monitors: failure degrades, never kills the worker.
            try:
                if not self.safety.start():
                    logger.warning("Safety monitor could not start; continuing DEGRADED")
            except Exception:
                logger.exception("Safety start failed; continuing DEGRADED")
            try:
                if self.notifications and not self.notifications.start():
                    logger.warning("Notification monitor could not start; continuing DEGRADED")
            except Exception:
                logger.exception("Notification start failed; continuing DEGRADED")
            self.state = "MONITORING"
            self._start_poll_thread()
            return True, "Runtime started"

    def stop(self) -> None:
        with self._lock:
            self._stop.set()
            self.running = False
            self.state = "STOPPING"
            if self.notifications:
                self.notifications.stop()
            self.safety.stop()
            self.journal.flush()
            self.mt5.shutdown()
            self.state = "STOPPED"

    def _poll_loop(self) -> None:
        # Bulletproof: nothing inside this loop may kill the poll thread.
        # A silent poll-thread death used to freeze the snapshot while the
        # process (and its automations) looked alive.
        while True:
            try:
                if self._stop.wait(1.0):
                    break
            except Exception:
                break
            try:
                self.poll_once()
            except Exception as exc:
                # D0: always publish so the snapshot never goes stale-silently.
                try:
                    self.last_error = str(exc)
                    if self.state == "MONITORING":
                        self.state = "DEGRADED"
                    logger.exception("Operational poll failed")
                except Exception:
                    pass
                self._publish_status()

    def _start_operation_cycle(self, reason: str, tickets: Optional[set] = None, symbols: Optional[set] = None,
                               account: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        """Persist a new operation cycle and reset session metrics (extremes + curve baseline)."""
        try:
            cycle = self.storage.save_operation_cycle(reason, sorted(tickets or set()), sorted(symbols or set()))
        except Exception:
            logger.debug("Operation cycle persist failed", exc_info=True)
            from datetime import datetime as _dt
            cycle = {"started_at": _dt.now().isoformat(timespec="seconds"), "reason": reason}
        try:
            self.profit.reset_tracking(account_info=account if account is not None else getattr(self, "_last_good_account", None), force_flush=True)
        except Exception:
            logger.debug("Cycle profit reset failed", exc_info=True)
        return cycle

    def _check_new_trade_cycle(self, positions: Any, account: Optional[dict[str, Any]] = None) -> bool:
        """Detect when a new financial operation or new assets are being traded, and reset tracking metrics."""
        if positions is None:
            return False
        if not getattr(self.mt5, "last_positions_snapshot_valid", True):
            return False

        count = 0 if getattr(positions, "empty", True) else len(positions)
        tickets = set()
        symbols = set()
        if count > 0:
            if "ticket" in positions.columns:
                tickets = {int(v) for v in positions["ticket"].tolist()}
            if "symbol" in positions.columns:
                symbols = {str(v).strip().upper() for v in positions["symbol"].tolist()}

        should_reset = False

        if self._cycle_positions_count is None:
            # First initialization of cycle observation
            self._cycle_positions_count = count
            self._cycle_position_tickets = tickets
            self._cycle_position_symbols = symbols
            return False

        reason = ""
        # Condition 1: Flat to open transition (a new financial operation began)
        if self._cycle_positions_count == 0 and count > 0:
            reason = f"flat -> open ({count} posições: {', '.join(sorted(symbols))})"
            logger.info("New trade operation detected (%s): resetting session metrics", reason)
        # Condition 2: Active positions completely replaced by new tickets (no overlap with old tickets)
        elif self._cycle_positions_count > 0 and count > 0:
            if self._cycle_position_tickets and tickets and not (tickets & self._cycle_position_tickets):
                reason = "tickets substituídos (operação anterior fechada, nova aberta)"
                logger.info("New trade tickets detected (from %s to %s): resetting session metrics",
                            self._cycle_position_tickets, tickets)
            # Condition 3: Different assets being operated (symbols changed)
            elif self._cycle_position_symbols and symbols and symbols != self._cycle_position_symbols:
                reason = f"ativos trocados ({', '.join(sorted(self._cycle_position_symbols))} → {', '.join(sorted(symbols))})"
                logger.info("New assets being operated (from %s to %s): resetting session metrics",
                            self._cycle_position_symbols, symbols)
        elif self._cycle_positions_count > 0 and count == 0:
            reason = "ciclo encerrado (todas as posições fechadas)"
            logger.info("Trade cycle closed (open -> flat): all positions closed")

        self._cycle_positions_count = count
        self._cycle_position_tickets = tickets
        self._cycle_position_symbols = symbols

        if reason:
            self._start_operation_cycle(reason, tickets, symbols, account=account)
            return True
        return False

    def poll_once(self) -> dict[str, Any]:
        import time as _time
        try:
            account = self.mt5.get_account_info()
            positions = self.mt5.get_positions(force_refresh=True)
        except Exception as exc:
            self.state = "DEGRADED" if self.state == "MONITORING" else self.state
            if self.state not in {"MONITORING", "DEGRADED"}:
                self.state = "DEGRADED"
            self.last_error = str(exc)
            logger.exception("Operational poll_once MT5 read failed")
            snapshot = self.snapshot(account=self._last_good_account, positions=None, valid_override=False)
            if self.bridge:
                self.bridge.publish_snapshot(snapshot)
            return snapshot
        valid = account is not None and bool(getattr(self.mt5, "last_positions_snapshot_valid", True))
        if not valid:
            # Keep last-good, publish DEGRADED instead of raising into silence.
            if self.state == "MONITORING":
                self.state = "DEGRADED"
            self.last_error = self.last_error or "MT5 returned an invalid account or position snapshot"
            snapshot = self.snapshot(account=account or self._last_good_account, positions=positions, valid_override=False)
            if self.bridge:
                self.bridge.publish_snapshot(snapshot)
            return snapshot
        # Happy path — refresh last-good.
        self.state = "MONITORING"
        self.last_error = None
        self._last_good_account = dict(account) if isinstance(account, dict) else account
        try:
            records = positions.to_dict(orient="records") if positions is not None and not positions.empty else []
        except Exception:
            records = []
        self._last_good_positions = list(records)
        self._last_ok_time = _time.time()
        try:
            self.journal.observe(account, records, snapshot_valid=True)
        except Exception:
            logger.debug("Journal observe failed", exc_info=True)
        current_profit = float((account or {}).get("profit", 0) or 0)
        # Identify new operations or new assets and reset session metrics if needed
        try:
            self._check_new_trade_cycle(positions, account)
        except Exception:
            logger.debug("Cycle check failed", exc_info=True)
        try:
            self.profit.update_profit_tracking(current_profit=current_profit)
            self.profit.update_account_tracking(
                balance=float(account.get("balance", 0) or 0),
                equity=float(account.get("equity", 0) or 0),
                profit=current_profit,
            )
        except Exception:
            logger.debug("Profit tracking failed", exc_info=True)
        snapshot = self.snapshot(account=account, positions=positions, valid_override=True)
        if self.bridge:
            self.bridge.publish_snapshot(snapshot)
        return snapshot

    def snapshot(self, account: Optional[dict[str, Any]] = None, positions: Any = None, valid_override: Optional[bool] = None) -> dict[str, Any]:
        import time as _time
        try:
            account = account if account is not None else self.mt5.get_account_info()
        except Exception:
            account = self._last_good_account
        if positions is None:
            try:
                positions = self.mt5.get_positions()
            except Exception:
                positions = None
        live_valid = account is not None and bool(getattr(self.mt5, "last_positions_snapshot_valid", True))
        valid = valid_override if valid_override is not None else live_valid
        try:
            items = positions.to_dict(orient="records") if valid and positions is not None and not positions.empty else []
        except Exception:
            items = []
        if valid and account is not None:
            # last-good already refreshed in poll_once happy path; keep in sync for direct snapshot() calls.
            try:
                self._last_good_account = dict(account) if isinstance(account, dict) else account
                self._last_good_positions = list(items)
                self._last_ok_time = _time.time()
            except Exception:
                pass
        else:
            # Serve last-good so the UI degrades instead of emptying.
            account = account or self._last_good_account or {}
            items = items or list(self._last_good_positions or [])
        last_ok_age = self._last_ok_age()
        try:
            profit_stats = self.profit.get_profit_statistics(float((account or {}).get("profit", 0) or 0))
        except Exception:
            profit_stats = {}
        try:
            account_stats = self.profit.get_account_statistics()
        except Exception:
            account_stats = {}
        try:
            journal = {"items": self.journal.summaries(20), "statistics": self.journal.statistics()}
        except Exception:
            journal = {"items": [], "statistics": {}}
        try:
            alerts = {"sound_enabled": self.alerts.enable_sound, "sound_settings": self.alerts.get_sound_settings(), "history": self.alerts.get_alert_history()}
        except Exception:
            alerts = {}
        try:
            mt5_queues = self.mt5.queue_depths() if hasattr(self.mt5, "queue_depths") else {}
        except Exception:
            mt5_queues = {}
        try:
            poll_alive = self._thread is not None and self._thread.is_alive()
        except Exception:
            poll_alive = False
        try:
            operation_cycle = self.storage.load_operation_cycle()
        except Exception:
            operation_cycle = {"started_at": None, "reason": "none"}
        return {
            "state": self.state,
            "running": self.running,
            "worker_alive": True,
            "connected": bool(getattr(self.mt5, "connected", False)),
            "valid": bool(valid),
            "stale_data": not bool(valid),
            "last_ok_age": last_ok_age,
            "per_section_age": {"account": last_ok_age, "positions": last_ok_age},
            "error": self.last_error,
            "account": account or {},
            "account_last_good": self._last_good_account or {},
            "positions": items,
            "positions_last_good": list(self._last_good_positions or []),
            "mt5_queues": mt5_queues,
            "poll_thread_alive": poll_alive,
            "operation_cycle": operation_cycle,
            "automation": self._automation_snapshot(),
            "alerts": alerts,
            "profit_statistics": profit_stats,
            "account_statistics": account_stats,
            "journal": journal,
        }

    # ------------------------------------------------------------ read-only market data
    _TIMEFRAME_SECONDS = {"M1": 60, "M5": 300, "M15": 900, "M30": 1800, "H1": 3600, "H4": 14400, "D1": 86400, "W1": 604800}

    def _get_rates(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Closed bars for symbol/timeframe, cached until the next bar can close.

        D1: bulk ICT traffic is capped (count<=1000, timeout 6s) so a 240-call
        sweep can never head-of-line-block the 1s safety/poll loop for long.
        """
        import MetaTrader5 as mt5
        symbol = str(payload.get("symbol", "")).strip()
        timeframe = str(payload.get("timeframe", "M15")).strip().upper()
        count = max(20, min(int(payload.get("count", 400) or 400), 1000))
        if not symbol:
            raise ValueError("symbol is required")
        tf_const = getattr(mt5, f"TIMEFRAME_{timeframe}", None)
        if tf_const is None:
            raise ValueError(f"Unsupported timeframe: {timeframe}")
        cache = getattr(self, "_rates_cache", None)
        if cache is None:
            cache = self._rates_cache = {}
        key = (symbol, timeframe, count)
        seconds = self._TIMEFRAME_SECONDS.get(timeframe, 900)
        now = __import__("time").time()
        hit = cache.get(key)
        if hit and now - hit["fetched_at"] < min(60.0, seconds / 4):
            return {**hit["result"], "cached": True}

        def _fetch():
            info = mt5.symbol_info(symbol)
            if info is None:
                return None
            if not info.visible:
                mt5.symbol_select(symbol, True)
            return mt5.copy_rates_from_pos(symbol, tf_const, 0, count + 1)

        # Bulk queue with short timeout; the ICT worker retries next cycle.
        try:
            rates = self.mt5.run_serialized(_fetch, timeout=6.0, priority="bulk")
        except TypeError:
            rates = self.mt5.run_serialized(_fetch, timeout=6.0)
        if rates is None:
            raise KeyError(f"No rates for {symbol} {timeframe}")
        from services.trade_enrichment import server_time_from_epoch
        bars = []
        for row in rates:
            when = server_time_from_epoch(row["time"])
            bars.append({"time": when.isoformat(timespec="seconds") if when else None, "open": float(row["open"]), "high": float(row["high"]),
                         "low": float(row["low"]), "close": float(row["close"]), "volume": int(row["tick_volume"]), "spread": int(row["spread"])})
        # The last bar is still forming: expose it separately, never as a closed bar.
        forming = bars[-1] if bars else None
        closed = bars[:-1]
        result = {"symbol": symbol, "timeframe": timeframe, "bars": closed, "forming": forming, "count": len(closed),
                  "last_closed_time": closed[-1]["time"] if closed else None, "server_utc_offset_hours": self.mt5.get_server_utc_offset_hours(symbol), "cached": False}
        cache[key] = {"fetched_at": now, "result": result}
        if len(cache) > 600:
            for old in sorted(cache, key=lambda k: cache[k]["fetched_at"])[:100]:
                cache.pop(old, None)
        return result

    def _get_ticks(self, payload: dict[str, Any]) -> dict[str, Any]:
        import MetaTrader5 as mt5
        symbols = payload.get("symbols") or []
        if not isinstance(symbols, list) or not symbols or len(symbols) > 200:
            raise ValueError("symbols must be a non-empty list (max 200)")
        from services.trade_enrichment import server_time_from_epoch

        def _fetch():
            out = {}
            for name in symbols:
                name = str(name).strip()
                tick = mt5.symbol_info_tick(name) if name else None
                if tick is None:
                    out[name] = None
                    continue
                when = server_time_from_epoch(getattr(tick, "time", 0))
                out[name] = {"bid": float(tick.bid), "ask": float(tick.ask), "last": float(getattr(tick, "last", 0.0) or 0.0),
                             "time": when.isoformat(timespec="seconds") if when else None, "epoch": float(getattr(tick, "time", 0) or 0)}
            return out

        try:
            ticks = self.mt5.run_serialized(_fetch, timeout=4.0, priority="bulk") or {}
        except TypeError:
            ticks = self.mt5.run_serialized(_fetch, timeout=4.0) or {}
        return {"ticks": ticks, "requested": len(symbols), "fetched_at": __import__("time").time()}

    def _close_by_profit(self, profitable: bool) -> Any:
        positions = self.mt5.get_positions(force_refresh=True)
        if not self.mt5.last_positions_snapshot_valid:
            raise RuntimeError("Unable to retrieve a valid position snapshot")
        if positions.empty:
            return {"success": True, "closed": 0, "failed": 0, "errors": []}
        values = positions["profit"].astype(float)
        if "swap" in positions.columns:
            values = values + positions["swap"].astype(float)
        mask = values > 0 if profitable else values < 0
        tickets = [int(v) for v in positions.loc[mask, "ticket"].tolist()]
        return self.mt5.close_selected_positions(tickets)

    def _automation_snapshot(self) -> dict[str, Any]:
        a = self.automation
        import time as _time
        return {
            **a.configuration_snapshot(),
            "armed": getattr(a, "armed", False) is True,
            "stop_loss_enabled": getattr(a, "stop_loss_enabled", False) is True,
            "stop_loss_value": getattr(a, "stop_loss_value", None),
            "stop_loss_percentage": getattr(a, "stop_loss_percentage", None),
            "take_profit_enabled": getattr(a, "take_profit_enabled", False) is True,
            "take_profit_value": getattr(a, "take_profit_value", None),
            "take_profit_percentage": getattr(a, "take_profit_percentage", None),
            "seek_zero_enabled": getattr(a, "seek_zero_enabled", False) is True,
            "seek_zero_trigger_negative_enabled": getattr(a, "seek_zero_trigger_negative_enabled", False) is True,
            "seek_zero_trigger_negative_value": getattr(a, "seek_zero_trigger_negative_value", None),
            "seek_zero_trigger_positive_enabled": getattr(a, "seek_zero_trigger_positive_enabled", False) is True,
            "seek_zero_trigger_positive_value": getattr(a, "seek_zero_trigger_positive_value", None),
            "equity_seeker_enabled": getattr(a, "equity_seeker_enabled", False) is True,
            "equity_seeker_target": getattr(a, "equity_seeker_target", None),
            # D0/D3 observability: never blind in the UI.
            "stop_loss_triggered": bool(getattr(a, "stop_loss_triggered", False)),
            "take_profit_triggered": bool(getattr(a, "take_profit_triggered", False)),
            "seek_zero_triggered": bool(getattr(a, "seek_zero_triggered", False)),
            "seek_zero_side": getattr(a, "seek_zero_side", None),
            "seek_zero_trigger_negative_fired": bool(getattr(a, "seek_zero_trigger_negative_fired", False)),
            "seek_zero_trigger_positive_fired": bool(getattr(a, "seek_zero_trigger_positive_fired", False)),
            "equity_seeker_triggered": bool(getattr(a, "equity_seeker_triggered", False)),
            "last_check_at": getattr(a, "last_check_at", None),
            "last_error": getattr(a, "last_error", None),
            "checked_at": _time.time(),
        }

    def execute_command(self, action: str, payload: Optional[dict[str, Any]] = None) -> Any:
        action = action.strip().upper()
        payload = payload or {}
        if not self.running:
            raise RuntimeError("Operational runtime is not running")
        if action == "SYNC_HISTORY":
            if self.history is None:
                raise RuntimeError("Historical trade service is unavailable")
            days = payload.get("days", 3650)
            return self.history.sync(days=days)
        if action == "GET_RATES":
            return self._get_rates(payload)
        if action == "GET_TICKS":
            return self._get_ticks(payload)
        if action == "GET_ASSETS":
            import MetaTrader5 as mt5
            try:
                symbols = self.mt5.run_serialized(mt5.symbols_get, priority="bulk") or []
            except TypeError:
                symbols = self.mt5.run_serialized(mt5.symbols_get) or []
            return [{"symbol": getattr(item, "name", ""), "description": getattr(item, "description", ""), "digits": getattr(item, "digits", None), "visible": getattr(item, "visible", None)} for item in symbols]
        if action == "GET_ASSET":
            import MetaTrader5 as mt5
            symbol = str(payload.get("symbol", "")).strip().upper()
            if not symbol:
                raise ValueError("symbol is required")
            info = self.mt5.run_serialized(mt5.symbol_info, symbol)
            if info is None:
                raise KeyError("Asset not found")
            return {"symbol": symbol, "digits": getattr(info, "digits", None), "point": getattr(info, "point", None), "trade_tick_size": getattr(info, "trade_tick_size", None), "trade_tick_value": getattr(info, "trade_tick_value", None)}
        if action == "CLOSE_ALL": return self.mt5.close_all_positions()
        if action == "CLOSE_PROFITABLE": return self._close_by_profit(True)
        if action == "CLOSE_LOSING": return self._close_by_profit(False)
        if action == "CLOSE_POSITION":
            ticket = payload.get("ticket")
            if type(ticket) is not int or ticket <= 0: raise ValueError("ticket must be a positive integer")
            return {"ticket": ticket, "closed": self.mt5.close_position(ticket)}
        if action == "CLOSE_SYMBOL": return self.mt5.close_positions_by_symbol(str(payload.get("symbol", "")))
        if action == "CLOSE_SELECTED":
            tickets = payload.get("tickets", [])
            if not isinstance(tickets, list) or any(type(ticket) is not int or ticket <= 0 for ticket in tickets):
                raise ValueError("tickets must be a list of positive integers")
            return self.mt5.close_selected_positions(tickets)
        if action == "SET_STOP_LOSS":
            enabled = payload.get("enabled") is True
            value = payload.get("value")
            percentage = payload.get("percentage")
            if value is not None and percentage is not None: raise ValueError("Use value or percentage, not both")
            if enabled and value is None and percentage is None: raise ValueError("Stop Loss requires value or percentage")
            self.automation.set_stop_loss(enabled, value=value, percentage=percentage)
            return {"updated": "stop_loss", "enabled": enabled, "value": value, "percentage": percentage}
        if action == "SET_AUTOMATION_CONFIGURATION":
            return {"updated": "automation", "automation": self.automation.set_configuration(payload)}
        if action == "SET_TAKE_PROFIT":
            enabled = payload.get("enabled") is True
            value = payload.get("value")
            percentage = payload.get("percentage")
            if value is not None and percentage is not None: raise ValueError("Use value or percentage, not both")
            if enabled and value is None and percentage is None: raise ValueError("Take Profit requires value or percentage")
            self.automation.set_take_profit(enabled, value=value, percentage=percentage)
            return {"updated": "take_profit", "enabled": enabled, "value": value, "percentage": percentage}
        if action == "SET_SEEK_ZERO":
            enabled = payload.get("enabled") is True
            self.automation.set_seek_zero(enabled)
            return {"updated": "seek_zero", "enabled": enabled}
        if action == "SET_SEEK_ZERO_NEGATIVE":
            enabled = payload.get("enabled") is True
            value = float(payload.get("value", 0))
            self.automation.set_seek_zero_trigger_negative(enabled, value)
            return {"updated": "seek_zero_negative", "enabled": enabled, "value": value}
        if action == "SET_SEEK_ZERO_POSITIVE":
            enabled = payload.get("enabled") is True
            value = float(payload.get("value", 0))
            self.automation.set_seek_zero_trigger_positive(enabled, value)
            return {"updated": "seek_zero_positive", "enabled": enabled, "value": value}
        if action == "SET_SEEK_ZERO_TRIGGERS":
            negative_enabled = payload.get("negative_enabled") is True
            positive_enabled = payload.get("positive_enabled") is True
            negative_value = float(payload.get("negative_value", 0.0))
            positive_value = float(payload.get("positive_value", 0.0))
            if negative_enabled and negative_value >= 0: raise ValueError("Recovery trigger must be negative")
            if positive_enabled and positive_value <= 0: raise ValueError("Protection trigger must be positive")
            self.automation.set_seek_zero_triggers(negative_enabled, negative_value, positive_enabled, positive_value)
            return {"updated": "seek_zero_triggers"}
        if action == "SET_EQUITY_SEEKER":
            enabled = payload.get("enabled") is True
            raw_target = payload.get("target", 0)
            try: target = float(raw_target or 0)
            except (TypeError, ValueError): raise ValueError("Equity target must be numeric")
            if enabled and (not math.isfinite(target) or target <= 0): raise ValueError("Equity target must be positive")
            self.automation.set_equity_seeker(enabled, target)
            return {"updated": "equity_seeker", "enabled": enabled, "target": target}
        if action == "RESET_AUTOMATION":
            self.automation.reset_seek_zero_triggers()
            self.automation.stop_loss_triggered = False
            self.automation.take_profit_triggered = False
            self.automation.equity_seeker_triggered = False
            return {"reset": True}
        if action in {"RESET_TRACKING", "RESET_METRICS"}:
            account = self.mt5.get_account_info()
            positions = self.mt5.get_positions(force_refresh=False)
            count = 0 if getattr(positions, "empty", True) else len(positions)
            tickets = set()
            symbols = set()
            if count > 0:
                if "ticket" in positions.columns:
                    tickets = {int(v) for v in positions["ticket"].tolist()}
                if "symbol" in positions.columns:
                    symbols = {str(v).strip().upper() for v in positions["symbol"].tolist()}
            self._cycle_positions_count = count
            self._cycle_position_tickets = tickets
            self._cycle_position_symbols = symbols
            cycle = self._start_operation_cycle("reset manual pelo operador", tickets, symbols, account=account)
            return {"reset": True, "action": action, "cycle": cycle}
        if action == "DISABLE_ALL_AUTOMATION":
            self.automation.disable_all_automation(); return {"disabled": True}
        if action == "ARM_AUTOMATION":
            enabled = payload.get("enabled") is True
            self.automation.arm(enabled)
            return {"armed": self.automation.armed, "automation": self._automation_snapshot()}
        raise ValueError(f"Unsupported command: {action}")
