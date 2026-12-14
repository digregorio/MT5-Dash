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
from services.automation_domain import equity_seeker_profit_target
from services.automation_watch import AutomationWatch
from services.position_manager import PositionManager
from services.operation_cycle import OperationCycleTracker
from services.alert_service import AlertService
from services.price_alert_service import PriceAlertService
from services.notification_service import NotificationService
from services.operational_bridge import OperationalBridge
from services.trade_history_service import TradeHistoryService
from services import pre_trade_risk
import config as _operational_config
from config import OPERATIONAL_BRIDGE_DIR

logger = logging.getLogger(__name__)


@dataclass
class OperationalRuntime:
    storage: DataStorage
    mt5: MT5Service
    positions: PositionManager
    alerts: AlertService
    automation: AutomationControl
    journal: TradeJournalService
    automation_watch: AutomationWatch | None = None
    notifications: Optional[NotificationService] = None
    bridge: Optional[OperationalBridge] = None
    history: Optional[TradeHistoryService] = None
    # Single owner of the operation cycle and the session extremes
    # ("Métricas e extremos da sessão"). Built from ``storage`` when omitted.
    cycle: Optional[OperationCycleTracker] = None
    running: bool = False
    state: str = "STOPPED"
    last_error: Optional[str] = None
    _thread: Optional[threading.Thread] = field(default=None, init=False, repr=False)
    _stop: threading.Event = field(default_factory=threading.Event, init=False, repr=False)
    _lock: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False)
    _last_good_account: Optional[dict[str, Any]] = field(default=None, init=False, repr=False)
    _last_good_positions: list = field(default_factory=list, init=False, repr=False)
    _last_ok_time: Optional[float] = field(default=None, init=False, repr=False)
    _last_publish_time: Optional[float] = field(default=None, init=False, repr=False)
    _last_status_sections: dict[str, Any] = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self) -> None:
        if self.cycle is None:
            self.cycle = OperationCycleTracker(self.storage)

    @classmethod
    def create(cls) -> "OperationalRuntime":
        storage = DataStorage()
        mt5 = MT5Service()
        positions = PositionManager(mt5)
        cycle = OperationCycleTracker(storage)
        alerts = AlertService(storage)
        automation = AutomationControl(on_disarm=lambda: mt5.remove_aggregate_take_profit())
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
            price_alert_service=price_alerts,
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
            operation_cycle=cycle,
            alert_service=alerts,
            price_alert_service=price_alerts,
            data_storage=storage,
            history_service=history,
            trade_journal=journal,
            smart_money_automation=smart_money_automation,
            indicator_scanner=indicator_scanner,
            realtime_scanner=realtime_scanner,
        )
        return cls(
            storage=storage, mt5=mt5, positions=positions, alerts=alerts, automation=automation,
            journal=journal, automation_watch=automation_watch, notifications=notifications,
            bridge=bridge, history=history, cycle=cycle,
        )

    def _reconcile_on_boot(self):
        """Clear only a plan that belonged to an operation that already ended.

        A plan pre-configured while flat has ``operation_started`` false and is
        intentionally preserved for the next operation.
        """
        try:
            if not hasattr(self, 'automation'):
                return
            plan = self.automation.plan
            if not (plan.enabled and plan.operation_started):
                return
            try:
                positions = self.mt5.get_positions(force_refresh=False)
                # A missing/invalid snapshot is not proof of a flat account.
                # Keep the saved intent until a confirmed flat read arrives.
                if positions is None or not getattr(self.mt5, "last_positions_snapshot_valid", False):
                    return
                count = 0 if getattr(positions, "empty", False) else len(positions)
                if count == 0:
                    logger.info("Reconciliation on boot: clearing plan left by a finished operation")
                    self.automation.revert_to_disabled()
            except Exception:
                # Without an authoritative position read, keep the saved intent.
                logger.debug("Boot reconciliation could not read positions", exc_info=True)
        except Exception:
            logger.debug("Boot reconciliation failed", exc_info=True)

    def _last_ok_age(self) -> Optional[float]:
        if self._last_ok_time is None:
            return None
        import time as _time
        return max(0.0, _time.time() - self._last_ok_time)

    def _mt5_connection_status(self) -> dict[str, Any]:
        """Publish session health independently of retained last-good values."""
        try:
            status = self.mt5.connection_status()
            if isinstance(status, dict):
                return status
        except (AttributeError, TypeError):
            pass
        connected = bool(getattr(self.mt5, "connected", False))
        return {"state": "connected" if connected else "disconnected", "connected": connected}

    def _publish_status(self) -> None:
        # Never raises: a status publish must never kill the poll thread.
        try:
            if not self.bridge:
                return
            import time as _time
            now = _time.time()
            self._last_publish_time = now
            poll_alive = bool(self._thread is not None and self._thread.is_alive())
            previous = self._last_status_sections or self.bridge.read_snapshot(max_age=None) or {}
            account = self._last_good_account or previous.get("account", {})
            operation_cycle, profit_stats, account_stats = self._cycle_sections(account)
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
                "mt5_connection": self._mt5_connection_status(),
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
                "profit_statistics": profit_stats or previous.get("profit_statistics", {}),
                "account_statistics": account_stats or previous.get("account_statistics", {}),
                "journal": previous.get("journal", {"items": [], "statistics": {}}),
            }
            self.bridge.publish_snapshot(payload)
            self._last_status_sections = payload
        except Exception:
            logger.warning("Status publish failed", exc_info=True)

    def _cycle_sections(self, account: Any) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        """``operation_cycle``, ``profit_statistics`` and ``account_statistics``.

        All three come from the operation cycle tracker, so the extremes shown
        always belong to the cycle shown next to them.
        """
        empty_cycle = {"schema_version": 2, "status": "none", "started_at": None, "reason": "none"}
        tracker = getattr(self, "cycle", None)
        if tracker is None:
            return empty_cycle, {}, {}
        try:
            current_profit = float((account or {}).get("profit", 0) or 0)
        except (AttributeError, TypeError, ValueError):
            current_profit = None
        try:
            return tracker.public_state(), tracker.profit_statistics(current_profit), tracker.account_statistics()
        except Exception:
            logger.warning("Operation cycle unavailable for the snapshot", exc_info=True)
            return empty_cycle, {}, {}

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
            try:
                connected, message = self.mt5.initialize(
                    path=MT5_PATH, login=MT5_LOGIN, password=MT5_PASSWORD, server=MT5_SERVER
                )
            except TimeoutError as exc:
                # A cold MT5 terminal can take longer than the 5 s init timeout to answer
                # (first launch, login prompt, updates). Never die: retry inside the poll loop.
                connected, message = False, f"MT5 initialize timed out: {exc}"
            except Exception as exc:  # noqa: BLE001 - boot must never crash the worker
                connected, message = False, f"MT5 initialize failed: {exc}"
            if not connected:
                # D0: never die — stay alive publishing MT5_UNAVAILABLE with last-good.
                self.state = "MT5_UNAVAILABLE"
                self.last_error = message
                self._publish_status()
                # The notification monitor must not depend on MT5 being reachable at
                # boot. It is the only writer of the operational curve snapshots and
                # of the session min/max alerts, and its loop already no-ops while the
                # terminal is down; poll_once() restarts it if the thread ever dies.
                self._start_notification_monitor()
                self._start_poll_thread()
                return True, f"Worker alive, MT5 unavailable: {message}"
            # L6: Reconciliacao no boot - clear stale armed plans
            self._reconcile_on_boot()
            # Best-effort auxiliary monitors: failure degrades, never kills the worker.
            try:
                if not self.automation_watch.start():
                    logger.warning("Automation watch could not start; continuing DEGRADED")
            except Exception:
                logger.exception("Safety start failed; continuing DEGRADED")
            self._start_notification_monitor()
            self.state = "MONITORING"
            self._start_poll_thread()
            return True, "Runtime started"

    def _start_notification_monitor(self) -> None:
        """Best-effort start of the notification monitor.

        Never raises: an unavailable monitor degrades the worker instead of
        killing it. Safe to call repeatedly — ``is_running`` short-circuits when
        the thread is already alive, so the recovery path can call it every poll.
        """
        try:
            if self.notifications and not self.notifications.is_running and not self.notifications.start():
                logger.warning("Notification monitor could not start; continuing DEGRADED")
        except Exception:
            logger.exception("Notification start failed; continuing DEGRADED")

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
            if self.cycle is not None:
                try:
                    self.cycle.flush()
                except Exception:
                    logger.warning("Operation cycle flush failed on stop", exc_info=True)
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
        # Same recovery for the notification monitor. Without it, a boot with MT5
        # unavailable (or a silently dead thread) silences the operational curve
        # snapshots and the session min/max alerts for the process's whole life.
        if self.notifications and not self.notifications.is_running:
            self._start_notification_monitor()
        self._last_good_account = dict(account) if isinstance(account, dict) else account
        try:
            records = positions.to_dict(orient="records") if positions is not None and not positions.empty else []
        except Exception:
            records = []
        self._last_good_positions = list(records)
        self._last_ok_time = _time.time()
        # NotificationService owns journal observations and closure deal lookup.
        # Independent snapshots from this poll can arrive out of order and
        # falsely close/reopen positions already observed by that service.
        # Session metrics: the tracker decides from the position tickets whether
        # this reading is the same operation, a new one or a finished one, and
        # only then updates the extremes. Failures are logged loudly: a silent
        # failure here is how the panel used to keep a finished operation.
        if self.cycle is not None:
            try:
                self.cycle.observe(account, positions)
            except Exception:
                logger.warning("Operation cycle observation failed", exc_info=True)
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
        operation_cycle, profit_stats, account_stats = self._cycle_sections(account)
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
        return {
            "state": self.state,
            "running": self.running,
            "worker_alive": bool(self.running and poll_alive),
            "connected": bool(getattr(self.mt5, "connected", False)),
            "mt5_connection": self._mt5_connection_status(),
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
        ``start`` pages backwards (bar offset from the present) for history
        backfills such as the value-profile 90-day window.
        """
        import MetaTrader5 as mt5
        symbol = str(payload.get("symbol", "")).strip()
        timeframe = str(payload.get("timeframe", "M15")).strip().upper()
        count = max(20, min(int(payload.get("count", 400) or 400), 1000))
        start = max(0, int(payload.get("start", 0) or 0))
        if not symbol:
            raise ValueError("symbol is required")
        tf_const = getattr(mt5, f"TIMEFRAME_{timeframe}", None)
        if tf_const is None:
            raise ValueError(f"Unsupported timeframe: {timeframe}")
        cache = getattr(self, "_rates_cache", None)
        if cache is None:
            cache = self._rates_cache = {}
        key = (symbol, timeframe, count, start)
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
            return mt5.copy_rates_from_pos(symbol, tf_const, start, count + 1)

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

    def _market_close_info(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Per-symbol close schedule + projected carry (swap) for the UI banner.

        Everything the dashboard needs to answer "can I hold this position
        through the close, and what will it cost me?" — mined from the broker
        (symbol_info): swap mode/rates, tick values, contract size, 3-day
        rollover weekday. Read-only; safe to call on every poll.

        Swap amounts are PER LOT in the account currency; the caller multiplies
        by the real position volume (and the UI shows long/short separately).
        """
        import MetaTrader5 as mt5
        from datetime import datetime
        from services.market_close_service import position_close_brief, swap_one_night

        symbols = payload.get("symbols") or []
        if not isinstance(symbols, list) or not symbols or len(symbols) > 50:
            raise ValueError("symbols must be a non-empty list (max 50)")
        first = str(symbols[0]).strip().upper()
        offset = self.mt5.get_server_utc_offset_hours(first)
        from services.trade_enrichment import server_now as server_now_from_offset
        server_now = server_now_from_offset(float(offset) if offset is not None else 0.0)
        account_currency = (self._last_good_account or {}).get("currency")

        items: dict[str, Any] = {}
        for raw_name in symbols[:50]:
            name = str(raw_name).strip().upper()
            if not name or name in items:
                continue

            def _info():
                info = mt5.symbol_info(name)
                if info is None:
                    return None
                if not info.visible:
                    mt5.symbol_select(name, True)
                tick = mt5.symbol_info_tick(name)
                return info, tick

            try:
                packed = self.mt5.run_serialized(_info, timeout=4.0, priority="bulk")
            except TypeError:
                packed = self.mt5.run_serialized(_info, timeout=4.0)
            if packed is None:
                continue
            info, tick = packed
            price = None
            if tick is not None:
                price = float(getattr(tick, "bid", 0.0) or 0.0) or float(getattr(tick, "last", 0.0) or 0.0) or None
            payload_info = {
                "point": getattr(info, "point", None),
                "trade_tick_size": getattr(info, "trade_tick_size", None),
                "trade_tick_value": getattr(info, "trade_tick_value", None),
                "trade_contract_size": getattr(info, "trade_contract_size", None),
                "currency_base": getattr(info, "currency_base", None),
                "currency_profit": getattr(info, "currency_profit", None),
                "swap_mode": int(getattr(info, "swap_mode", 0) or 0),
                "swap_long": getattr(info, "swap_long", None),
                "swap_short": getattr(info, "swap_short", None),
                "swap_rollover3days": getattr(info, "swap_rollover3days", None),
                "price": price,
                "account_currency": account_currency,
            }
            # Neutral brief (side/volume irrelevant for the schedule part).
            brief = position_close_brief(name, "long", 1.0, payload_info, server_now)
            long_swap = swap_one_night(payload_info, "long", 1.0)
            short_swap = swap_one_night(payload_info, "short", 1.0)
            items[name] = {
                "symbol": name,
                "class": brief.get("class"),
                "trades_24_7": brief.get("trades_24_7", False),
                "close_at": brief.get("close_at"),
                "close_in_minutes": brief.get("close_in_minutes"),
                "close_kind": brief.get("close_kind"),
                "reopen_minutes": brief.get("reopen_minutes"),
                "triple_swap_night": brief.get("triple_swap_night"),
                "swap_mode": long_swap.get("mode"),
                "swap_currency": long_swap.get("currency"),
                "swap_per_lot": {"long": long_swap.get("amount"), "short": short_swap.get("amount")},
                "swap_exact": bool(long_swap.get("exact", True) and short_swap.get("exact", True)),
            }
        return {"items": items, "server_utc_offset_hours": offset,
                "generated_at": datetime.now().isoformat(timespec="seconds")}

    def _pre_trade_peak(self, sample: Optional[dict[str, Any]]) -> Optional[float]:
        """Pico de equity (base sacável) da operação EM CURSO, ou None.

        Só o ciclo aberto vale: os extremos de um ciclo encerrado pertencem à
        operação anterior e bloqueariam o armamento da próxima. Sem pico
        confiável o gate cai para o saldo atual (conta flat => 0%).
        """
        if not isinstance(sample, dict) or not sample.get("positions_count"):
            return None
        tracker = getattr(self, "cycle", None)
        if tracker is None:
            return None
        try:
            state = tracker.public_state()
        except Exception:
            logger.debug("Pre-trade peak unavailable", exc_info=True)
            return None
        if state.get("status") != "open":
            return None
        try:
            peak = float((state.get("extremes") or {}).get("max_equity"))
            credit = float(sample.get("credit") or 0.0)
        except (TypeError, ValueError):
            return None
        peak -= credit  # o extremo do ciclo é equity bruta; a base é ex-crédito
        return peak if peak > 0 else None

    def _revert_plan_after_arm_failure(self) -> None:
        try:
            self.automation.revert_to_disabled()
        except Exception:
            logger.exception("Failed to revert plan after install/arm failure")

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
            symbols = self.mt5.get_symbols()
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
        if action == "GET_MARKET_CLOSE_INFO":
            return self._market_close_info(payload)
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
            _was_armed_before_replace = bool(getattr(getattr(self.automation, 'runtime', None), 'armed', False))
            plan_snapshot = self.automation.replace_plan(payload)
            # A saved protection is not operational until the worker arms it
            # against a fresh account sample.
            if self.automation.plan.enabled and self.automation.plan.rules():
                try:
                    if not self.automation_watch or not self.automation_watch.is_running:
                        raise RuntimeError("automation_monitor_unavailable")
                    sample = self.mt5.get_automation_sample()
                    if sample is None:
                        raise RuntimeError("account_sample_unavailable; protection_not_armed")
                except Exception:
                    # Falha de infraestrutura: o plano não pode ficar com regras
                    # ativas que nunca armaram.
                    self._revert_plan_after_arm_failure()
                    raise
                _risk_issues = pre_trade_risk.check(sample, {
                    'max_positions': getattr(_operational_config, 'PRE_TRADE_MAX_POSITIONS', 0),
                    'max_dd_pct': getattr(_operational_config, 'PRE_TRADE_MAX_DD_PCT', 0.0),
                    'peak_equity': self._pre_trade_peak(sample)})
                if _risk_issues:
                    # Recusa de risco: o plano salvo é do operador e fica
                    # intacto (switches e valores), mas travado — o watch não
                    # pode re-armar por fora do gate. O próximo save/arm
                    # explícito refaz a verificação.
                    message = 'PRE_TRADE_RISK: ' + '; '.join(_risk_issues)
                    try:
                        self.automation.block_auto_arm(message)
                    except Exception:
                        logger.exception("Failed to latch the pre-trade risk block")
                    if _was_armed_before_replace:
                        # O replace_plan manteve o TP agregado do plano anterior
                        # esperando a instalação do novo; como o armamento foi
                        # recusado, esse TP antigo não pode sobreviver no broker.
                        try:
                            removed = self.mt5.remove_aggregate_take_profit()
                            if isinstance(removed, dict) and not removed.get('success', True):
                                logger.warning("Stale aggregate TP removal failed after risk block: %s", removed)
                        except Exception:
                            logger.warning("Stale aggregate TP removal failed after risk block", exc_info=True)
                    raise RuntimeError(message)
                try:
                    tp_target = None
                    if self.automation.plan.take_profit_enabled and self.automation.plan.take_profit_value is not None:
                        tp_target = self.automation.plan.take_profit_value
                    elif self.automation.plan.equity_seeker_enabled and self.automation.plan.equity_seeker_target is not None:
                        # Equity Seeker target is withdrawable equity (ex-credit)
                        # and balance is already ex-credit: profit needed is
                        # target - balance. The bonus is excluded by
                        # construction; subtracting credit again would start
                        # the TP too early.
                        tp_target = equity_seeker_profit_target(
                            self.automation.plan.equity_seeker_target, sample.get('balance', 0.0) or 0.0)
                    if tp_target is not None:
                        installed = self.mt5.install_aggregate_take_profit(tp_target)
                        if installed.get('success') is not True or installed.get('confirmed') is not True:
                            raise RuntimeError('server_side_tp_not_confirmed: ' + str(installed.get('errors') or installed.get('missing')))
                    armed = self.automation.arm(True, sample, revision=self.automation.revision)
                    if armed.get("armed") is not True:
                        raise RuntimeError("protection_not_armed")
                except Exception:
                    # Falha no armamento: revoga as regras persistidas (mantém os
                    # valores, desliga os switches) para o próximo trade não
                    # herdar proteção stale de uma operação que nunca armou.
                    self._revert_plan_after_arm_failure()
                    raise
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
                # Pré-trade risk (Fase 2): só armamento; CLOSE_* nunca é barrado.
                if payload['armed']:
                    _issues = pre_trade_risk.check(sample, {
                        'max_positions': getattr(_operational_config, 'PRE_TRADE_MAX_POSITIONS', 0),
                        'max_dd_pct': getattr(_operational_config, 'PRE_TRADE_MAX_DD_PCT', 0.0),
                        'peak_equity': self._pre_trade_peak(sample)})
                    if _issues:
                        # Mesma trava do PLAN_REPLACE: sem ela o watch re-armaria
                        # o plano salvo 0.5 s depois, por fora do gate.
                        message = 'PRE_TRADE_RISK: ' + '; '.join(_issues)
                        try:
                            self.automation.block_auto_arm(message)
                        except Exception:
                            logger.exception("Failed to latch the pre-trade risk block")
                        raise RuntimeError(message)
                if sample is not None and self.automation.plan.take_profit_enabled and self.automation.plan.take_profit_value is not None:
                    installed = self.mt5.install_aggregate_take_profit(self.automation.plan.take_profit_value)
                    if installed.get('success') is not True or installed.get('confirmed') is not True:
                        raise RuntimeError('server_side_tp_not_confirmed: ' + str(installed.get('errors') or installed.get('missing')))
            return self.automation.arm(payload['armed'], sample, revision=payload.get('revision'))
        if action == "AUTOMATION_RESET":
            return self.automation.reset()
        if action in {"RESET_TRACKING", "RESET_METRICS"}:
            # "Zerar métricas": a new cycle seeded from a fresh, valid reading.
            if self.cycle is None:
                raise RuntimeError("operation cycle tracker unavailable")
            account = self.mt5.get_account_info()
            positions = self.mt5.get_positions(force_refresh=True)
            if account is None or not bool(getattr(self.mt5, "last_positions_snapshot_valid", False)):
                raise RuntimeError("POSITION_SNAPSHOT_INVALID: metrics reset rejected")
            cycle = self.cycle.reset(account, positions)
            return {"reset": True, "action": action, "cycle": cycle}
        raise ValueError(f"Unsupported command: {action}")
