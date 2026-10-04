"""Single-process operational runtime for the FastAPI console."""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Optional

from config import MT5_LOGIN, MT5_PASSWORD, MT5_PATH, MT5_SERVER
from services.data_storage import DataStorage
from services.mt5_service import MT5Service
from services.trade_journal_service import TradeJournalService
from services.automation_control import AutomationControl
from services.automation_watch import AutomationWatch
from services.position_manager import PositionManager
from services.profit_manager import ProfitManager
from services.alert_service import AlertService
from services.price_alert_service import PriceAlertService
from services.notification_service import NotificationService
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
    automation: AutomationControl
    journal: TradeJournalService
    automation_watch: AutomationWatch | None = None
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
    _last_status_sections: dict[str, Any] = field(default_factory=dict, init=False, repr=False)

    @classmethod
    def create(cls) -> "OperationalRuntime":
        storage = DataStorage()
        mt5 = MT5Service()
        positions = PositionManager(mt5)
        profit = ProfitManager(mt5, positions, storage)
        alerts = AlertService(storage)
        automation = AutomationControl()
        # Persisted configuration is loaded but is not silently destroyed on restart.
        # Arming/disarming is an explicit operator action handled by the worker.
        journal = TradeJournalService(storage)
        price_alerts = PriceAlertService(alerts, storage)
        automation_watch = AutomationWatch(mt5, automation)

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
            price_alert_service=alerts,
            data_storage=storage,
            smart_money_service=asset_service,
            smart_money_automation=smart_money_automation,
            mt5_service=mt5,
            default_sm_interval_s=60.0,
            indicator_scanner=indicator_scanner,
        )

        bridge = OperationalBridge(OPERATIONAL_BRIDGE_DIR)
        history = TradeHistoryService(mt5, storage)
        notifications = NotificationService(
            mt5_service=mt5,
            profit_manager=profit,
            alert_service=alerts,
            price_alert_service=price_alerts,
            data_storage=storage,
            history_service=history,
            trade_journal=journal,
            smart_money_automation=smart_money_automation,
            indicator_scanner=indicator_scanner,
            realtime_scanner=realtime_scanner,
        )
        return cls(storage, mt5, positions, profit, alerts, automation, journal, automation_watch, notifications, bridge, history)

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
            poll_alive = bool(self._thread is not None and self._thread.is_alive())
            try:
                operation_cycle = self.storage.load_operation_cycle()
            except Exception:
                operation_cycle = {"started_at": None, "reason": "none"}
            previous = self._last_status_sections or self.bridge.read_snapshot(max_age=None) or {}
            last_age = self._last_ok_age()
            section_age = dict(previous.get("per_section_age") or {})
            section_age.update({"account": last_age, "positions": last_age})
            for name in ("journal", "alerts", "profit_statistics", "account_statistics"):
                section_age[name] = max(0.0, float(section_age.get(name) or 0) + now - float(previous.get("published_at", now)))
            payload = {
                "schema_version": 1,
                "state": self.state,
                "running": self.running,
                "worker_alive": bool(self.running and poll_alive),
                "connected": bool(getattr(self.mt5, "connected", False)),
                "valid": False,
                "stale_data": True,
                "last_ok_age": last_age,
                "per_section_age": section_age,
                "error": self.last_error,
                "account": self._last_good_account or previous.get("account", {}),
                "account_last_good": self._last_good_account or previous.get("account_last_good", {}),
                "positions": list(self._last_good_positions or previous.get("positions", [])),
                "positions_last_good": list(self._last_good_positions or previous.get("positions_last_good", [])),
                "operation_cycle": operation_cycle,
                "automation": self._automation_snapshot(),
                "alerts": previous.get("alerts", {}),
                "profit_statistics": previous.get("profit_statistics", {}),
                "account_statistics": previous.get("account_statistics", {}),
                "journal": previous.get("journal", {"items": [], "statistics": {}}),
            }
            self.bridge.publish_snapshot(payload)
            self._last_status_sections = payload
        except Exception:
            logger.warning("Status publish failed", exc_info=True)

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
                if not self.automation_watch.start():
                    logger.warning("Automation watch could not start; continuing DEGRADED")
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
            if self.automation_watch:
                self.automation_watch.stop()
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
                               account: Optional[dict[str, Any]] = None, reset_metrics: bool = True) -> dict[str, Any]:
        """Persist a new operation cycle; reset session metrics only on a new trade.

        ``reset_metrics=True`` (flat -> open, tickets replaced, manual reset)
        clears extremes and the curve. ``reset_metrics=False`` (open -> flat,
        the operation just ended) advances the cycle timestamp but PRESERVES
        the closed operation's extremes and curve for the operator's review.
        """
        try:
            cycle = self.storage.save_operation_cycle(reason, sorted(tickets or set()), sorted(symbols or set()))
        except Exception:
            logger.debug("Operation cycle persist failed", exc_info=True)
            from datetime import datetime as _dt
            cycle = {"started_at": _dt.now().isoformat(timespec="seconds"), "reason": reason}
        if reset_metrics:
            try:
                self.profit.reset_tracking(account_info=account if account is not None else getattr(self, "_last_good_account", None), force_flush=True)
            except Exception:
                logger.debug("Cycle profit reset failed", exc_info=True)
            # Start the new cycle with a clean persisted curve; the baseline
            # snapshot represents the post-reset state so /api/history?cycle=true
            # is coherent.
            try:
                sql_store = getattr(self.storage, "_sql", None) or getattr(self.storage, "sql", None)
                if sql_store is not None and hasattr(sql_store, "clear_snapshots"):
                    sql_store.clear_snapshots()
            except Exception:
                logger.debug("Cycle snapshot clear failed", exc_info=True)
            try:
                baseline_account = dict(account) if isinstance(account, dict) else dict(self._last_good_account or {})
                # snapshot() with an explicit account avoids re-reading MT5; keep
                # positions empty (the just-closed operation is over).
                baseline = self.snapshot(account=baseline_account, positions=[], valid_override=True)
                baseline["timestamp"] = cycle["started_at"]
                sql_store = getattr(self.storage, "_sql", None) or getattr(self.storage, "sql", None)
                if sql_store is not None and hasattr(sql_store, "append_snapshot"):
                    sql_store.append_snapshot(baseline)
                elif hasattr(self.storage, "append_snapshot"):
                    self.storage.append_snapshot(baseline)
            except Exception:
                logger.debug("Cycle snapshot baseline failed", exc_info=True)
        else:
            # Curve persists across the closed operation: re-baseline the cycle
            # window so /api/history?cycle=true keeps the full closed operation.
            try:
                sql_store = getattr(self.storage, "_sql", None) or getattr(self.storage, "sql", None)
                if sql_store is not None and hasattr(sql_store, "append_snapshot"):
                    baseline_account = dict(account) if isinstance(account, dict) else dict(self._last_good_account or {})
                    baseline = self.snapshot(account=baseline_account, positions=[], valid_override=True)
                    baseline["timestamp"] = cycle["started_at"]
                    sql_store.append_snapshot(baseline)
            except Exception:
                logger.debug("Cycle close baseline failed", exc_info=True)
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
        reset_metrics = False
        # Condition 1: Flat to open transition (a new financial operation began).
        # This is the ONLY transition that resets the extremes/curve: the
        # previous operation's record must stay visible until a new trade starts.
        if self._cycle_positions_count == 0 and count > 0:
            reason = f"flat -> open ({count} posições: {', '.join(sorted(symbols))})"
            reset_metrics = True
            logger.info("New trade operation detected (%s): resetting session metrics", reason)
        # Condition 2: Active positions completely replaced by new tickets (no overlap with old tickets)
        elif self._cycle_positions_count > 0 and count > 0:
            if self._cycle_position_tickets and tickets and not (tickets & self._cycle_position_tickets):
                reason = "tickets substituídos (operação anterior fechada, nova aberta)"
                reset_metrics = True
                logger.info("New trade tickets detected (from %s to %s): resetting session metrics",
                            self._cycle_position_tickets, tickets)
            # Condition 3: Different assets being operated (symbols changed)
            elif self._cycle_position_symbols and symbols and symbols != self._cycle_position_symbols:
                reason = f"ativos trocados ({', '.join(sorted(self._cycle_position_symbols))} → {', '.join(sorted(symbols))})"
                reset_metrics = True
                logger.info("New assets being operated (from %s to %s): resetting session metrics",
                            self._cycle_position_symbols, symbols)
        elif self._cycle_positions_count > 0 and count == 0:
            # Open -> flat: the operation ENDED. The record of what happened in
            # it (max/min profit, extremes, curve) persists — it is the operator's
            # review of the closed operation. Only a NEW trade (flat -> open)
            # clears it.
            reason = "ciclo encerrado (todas as posições fechadas)"
            logger.info("Trade cycle closed (open -> flat): extremes preserved for review")

        self._cycle_positions_count = count
        self._cycle_position_tickets = tickets
        self._cycle_position_symbols = symbols

        if reason:
            # reset_metrics=False keeps the closed operation's extremes/curve; the
            # cycle timestamp still advances so the next flat->open starts clean.
            self._start_operation_cycle(reason, tickets, symbols, account=account, reset_metrics=reset_metrics)
            return True
        return False

    def poll_once(self) -> dict[str, Any]:
        import time as _time
        try:
            account = self.mt5.get_account_info()
            positions = self.mt5.get_positions(force_refresh=True)
        except TimeoutError as exc:
            # Timeout is distinct from "flat" or "no account" — keep last-good, surface as degraded
            if self.state == "MONITORING":
                self.state = "DEGRADED"
            self.last_error = f"MT5 timeout: {exc}"
            logger.warning("Operational poll timed out: %s", exc)
            snapshot = self.snapshot(account=self._last_good_account, positions=None, valid_override=False)
            if self.bridge:
                self.bridge.publish_snapshot(snapshot)
            self._remember_status_sections(snapshot)
            return snapshot
        except Exception as exc:
            self.state = "DEGRADED" if self.state == "MONITORING" else self.state
            if self.state not in {"MONITORING", "DEGRADED"}:
                self.state = "DEGRADED"
            self.last_error = str(exc)
            logger.exception("Operational poll_once MT5 read failed")
            snapshot = self.snapshot(account=self._last_good_account, positions=None, valid_override=False)
            if self.bridge:
                self.bridge.publish_snapshot(snapshot)
            self._remember_status_sections(snapshot)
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
            self._remember_status_sections(snapshot)
            return snapshot
        # Happy path — refresh last-good.
        self.state = "MONITORING"
        self.last_error = None
        # A worker can start while MT5 is unavailable and reconnect later. The
        # risk monitor must recover only after both account and position reads
        # are authoritative, never from a stale or guessed snapshot.
        try:
            if self.automation_watch and not self.automation_watch.is_running:
                self.automation_watch.start()
        except Exception:
            logger.exception("Automation watch could not recover after MT5 reconnect")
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
        self._remember_status_sections(snapshot)
        return snapshot

    def _remember_status_sections(self, snapshot: dict[str, Any]) -> None:
        self._last_status_sections = {key: snapshot[key] for key in (
            "account", "account_last_good", "positions", "positions_last_good",
            "alerts", "profit_statistics", "account_statistics", "journal",
        ) if key in snapshot}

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
            "worker_alive": bool(self.running and poll_alive),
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
            "poll_thread_alive": bool(poll_alive),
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
        account = self._last_good_account or {}
        positions = self._last_good_positions or []
        account_with_positions = {**account, "positions_count": len(positions)}
        return self.automation.snapshot(
            account_with_positions,
            worker_alive=bool(self.running and self._thread is not None and self._thread.is_alive()),
            mt5_connected=bool(getattr(self.mt5, "connected", False)),
            circuit_state="open" if self.state in {"MT5_UNAVAILABLE", "DEGRADED"} else "closed",
        )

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
        if action.startswith("CLOSE"):
            if not bool(getattr(self.mt5, "connected", False)):
                raise RuntimeError("MT5_UNAVAILABLE: close command rejected")
            positions = self.mt5.get_positions(force_refresh=True)
            if not bool(getattr(self.mt5, "last_positions_snapshot_valid", False)):
                raise RuntimeError("POSITION_SNAPSHOT_INVALID: close command rejected")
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
        if action == "AUTOMATION_PLAN_REPLACE":
            plan_snapshot = self.automation.replace_plan(payload)
            # A saved protection is not operational until the worker arms it
            # against a fresh account sample.
            if self.automation.plan.enabled and self.automation.plan.rules():
                if not self.automation_watch or not self.automation_watch.is_running:
                    raise RuntimeError("automation_monitor_unavailable")
                sample = self.mt5.get_automation_sample()
                if sample is None:
                    raise RuntimeError("account_sample_unavailable; protection_not_armed")
                tp_target = None
                if self.automation.plan.take_profit_enabled and self.automation.plan.take_profit_value is not None:
                    tp_target = self.automation.plan.take_profit_value
                elif self.automation.plan.equity_seeker_enabled and self.automation.plan.equity_seeker_target is not None:
                    tp_target = self.automation.plan.equity_seeker_target - sample.get('balance', 0.0) - sample.get('credit', 0.0)
                if tp_target is not None:
                    installed = self.mt5.install_aggregate_take_profit(tp_target)
                    if installed.get('success') is not True or installed.get('confirmed') is not True:
                        raise RuntimeError('server_side_tp_not_confirmed: ' + str(installed.get('errors') or installed.get('missing')))
                armed = self.automation.arm(True, sample, revision=self.automation.revision)
                if armed.get("armed") is not True:
                    raise RuntimeError("protection_not_armed")
                return armed
            return plan_snapshot
        if action == "AUTOMATION_ARM":
            if type(payload.get('armed')) is not bool:
                raise ValueError('armed must be boolean')
            sample = None
            if payload['armed']:
                if not getattr(self.mt5, 'connected', False) or not self.automation_watch or not self.automation_watch.is_running:
                    raise RuntimeError('automation_monitor_unavailable')
                if not payload.get('revision'):
                    raise ValueError('plan_revision_required')
                sample = self.mt5.get_automation_sample()
                if sample is not None and self.automation.plan.take_profit_enabled and self.automation.plan.take_profit_value is not None:
                    installed = self.mt5.install_aggregate_take_profit(self.automation.plan.take_profit_value)
                    if installed.get('success') is not True or installed.get('confirmed') is not True:
                        raise RuntimeError('server_side_tp_not_confirmed: ' + str(installed.get('errors') or installed.get('missing')))
            return self.automation.arm(payload['armed'], sample, revision=payload.get('revision'))
        if action == "AUTOMATION_RESET":
            return self.automation.reset()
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
        raise ValueError(f"Unsupported command: {action}")
