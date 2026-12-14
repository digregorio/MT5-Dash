"""Notification Service - Background monitor for Alerts, UI Updates, and Signals.

This service handles non-critical background tasks:
1. Updating UI State Store (Profit, Account Info)
2. Checking Price Alerts
3. Scanning for Signals (Smart Money, Indicators)
4. Monitoring Trade History for TP fills
5. Managing Profit "Cross Zero" and flat-account alerts
"""

from __future__ import annotations

import atexit
import logging
import math
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Optional

import config
from services.circuit_breaker import CircuitBreaker, get_mt5_circuit_breaker
from services.events import (
    EventManager,
    ProfitUpdatedEvent,
)
from services.metrics import MetricsService, get_metrics_service
from services.state_store import StateStore, get_state_store

from services.economic_calendar_service import get_calendar_service

logger = logging.getLogger(__name__)


class NotificationService:
    """Daemon thread for Non-Critical monitoring and alerts."""
    
    def __init__(
        self,
        mt5_service: Any = None,
        operation_cycle: Any = None,
        alert_service: Any = None,
        price_alert_service: Any = None,
        data_storage: Any = None,
        history_service: Any = None,
        trade_journal: Any = None,
        smart_money_automation: Any = None,
        smart_money_service: Any = None,
        indicator_scanner: Any = None,
        realtime_scanner: Any = None,  # NEW: Multi-strategy scanner
        event_manager: Optional[EventManager] = None,
        state_store: Optional[StateStore] = None,
        check_interval: float = 1.0  # Can be slower than Safety Service
    ):
        self._mt5_service = mt5_service
        # Owner of the session extremes (OperationCycleTracker, fed by the
        # operational runtime). This service only reads it to announce new
        # extremes; it never decides when an operation starts or ends.
        self._operation_cycle = operation_cycle
        self._alert_service = alert_service
        self._price_alert_service = price_alert_service
        self._data_storage = data_storage
        self._history_service = history_service
        self._trade_journal = trade_journal
        self._smart_money_automation = smart_money_automation
        self._smart_money_service = smart_money_service
        self._indicator_scanner = indicator_scanner
        self._realtime_scanner = realtime_scanner  # Multi-strategy scanner
        
        self._event_manager = event_manager or EventManager()
        self._state_store = state_store or get_state_store()
        self._metrics = get_metrics_service()
        self._circuit_breaker = get_mt5_circuit_breaker()
        self._calendar_service = get_calendar_service()
        
        # Threading
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._check_interval = check_interval
        self._running = False
        
        # State
        self._last_alert_check_time = 0.0
        self._last_tp_check_time = 0.0
        # Time-ordered dedup: ticket -> monotonic first-seen time.  A sliding
        # 5-minute window keeps a deal visible for up to 5 minutes, so the
        # dedup must outlive that; pruning by age (6 hours) instead of an
        # arbitrary count also covers a broker-clock/query fault that could
        # replay a shifted history window.
        self._processed_tp_tickets: dict = {}
        # The first successful history read is a baseline, not a notification
        # source.  Otherwise every restart can replay an already-closed deal as
        # a brand new TP/SL event.
        self._tp_history_seeded = False
        
        # Unknown initial state must not generate a fake alert on the first poll.
        self._is_profit_positive: Optional[bool] = None
        self._last_profit_cross_0_time = 0.0
        self._profit_cross_cooldown = 60.0
        self._last_margin_warning_at = 0.0
        self._margin_warning_cooldown = 60.0
        
        self._last_signal_scan_time = 0.0
        self._signal_scan_interval = 60.0  # 60s for multi-strategy scan
        
        self._last_indicator_scan_time = 0.0
        self._indicator_scan_interval = 60.0
        
        self._last_calendar_check_time = 0.0
        self._calendar_check_interval = 60.0

        # Trade history persistence (only on meaningful change)
        self._last_trade_snapshot_time = 0.0
        self._last_trade_snapshot_tickets = set()
        self._last_trade_snapshot_profit = None

        # New max/min alerts follow the cycle tracker: a different cycle_id
        # re-seeds this baseline silently, so the first reading of a new
        # operation never beeps and no alert depends on which thread saw the
        # extreme first.
        self._alert_cycle_id: Optional[str] = None
        self._alert_max_profit: Optional[float] = None
        self._alert_min_profit: Optional[float] = None
        # Realized result accumulated from journal finalizations during the
        # current operation. Used when the account goes flat; restarts with
        # each new operation (not with a manual metrics reset).
        self._cycle_closed_count = 0
        self._cycle_closed_profit = 0.0
        self._last_positions_profit = 0.0
        # Realized P/L do DIA (calendário local): alimenta o consolidado do
        # open->flat, o contador de perdas seguidas e o lembrete de saque.
        self._day_realized_profit = 0.0
        self._day_realized_trades = 0
        self._day_realized_date: Optional[str] = None
        
        # Session transition tracking
        self._last_session_check_time = 0.0
        self._session_check_interval = 60.0  # Check every minute
        self._alerted_session_transitions: set = set()
        
        # Market-close / swap (carry) warnings for open positions.
        # Dedupe keys: f"{date}|{ticket}|{close_iso}|{marker}" -> persisted daily.
        self._market_close_check_interval = 30.0
        self._last_market_close_check_time = 0.0
        self._alerted_market_close: set = set()
        logger.info("NotificationService initialized")

    @property
    def is_running(self) -> bool:
        return self._running and self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        if self.is_running: return False
        
        if not self._mt5_service:
            logger.error("NotificationService: Missing core dependencies")
            return False
            
        self._stop_event.clear()
        self._running = True
        self._thread = threading.Thread(
            target=self._run_loop,
            name="NotificationService",
            daemon=True
        )
        self._thread.start()
        logger.info(f"NotificationService started (interval: {self._check_interval}s)")
        return True

    def stop(self, timeout: float = 2.0) -> bool:
        if not self.is_running: return True
        self._stop_event.set()
        self._running = False
        if self._thread:
            self._thread.join(timeout=timeout)
        logger.info("NotificationService stopped")
        return True

    def _cleanup(self):
        self.stop(timeout=1.0)
        if self._trade_journal:
            try:
                self._trade_journal.flush()
            except Exception:
                logger.exception("Failed to flush trade journal during shutdown")
        
    def _run_loop(self):
        logger.info("NotificationService monitoring loop running")
        while not self._stop_event.is_set():
            try:
                self._execute_cycle()
            except Exception as e:
                # Catch ALL exceptions to prevent thread death
                logger.error(f"Error in NotificationService: {e}", exc_info=True)
                self._metrics.record_error(f"Notification: {e}")
            self._stop_event.wait(self._check_interval)

    def _run_cycle_step(self, name: str, action: Callable[[], Any]) -> None:
        """Run one independent cycle stage without hiding its failure."""
        try:
            action()
        except Exception:
            logger.error("Notification cycle step failed: %s", name, exc_info=True)

    def _execute_cycle(self):
        # 1. Connection Check (skip if down)
        if not getattr(self._mt5_service, 'connected', False):
            return
            
        if not self._circuit_breaker.is_available():
            return

        account_info = None
        current_profit = None
        positions = None
        try:
            # 2. Update UI Data (Profit/Account)
            # PERF: Get account_info first and extract profit from it
            # This avoids calling get_global_profit() which internally calls get_account_info() again
            account_info = self._mt5_service.get_account_info()
            # Unknown reading (timeout/None from MT5) must stay None — never
            # 0.0. Defaulting to 0.0 made a 2s account_info timeout look like
            # a genuine drop to zero and fired a false "Profit Turned Red"
            # (observed: 03:15:32 timeout -> 03:15:35 red at $0.00 ->
            # 03:15:40 new max profit). See _check_profit_cross_zero.
            current_profit = account_info.get('profit') if account_info else None
            # Validity of THIS cycle's read. Captured next to the call so a
            # later successful read by another thread can never validate the
            # frame this cycle is holding (see _is_valid_positions_snapshot).
            positions_valid = False
            
            if account_info:
                # Fetch one valid position snapshot for this cycle.
                positions = self._mt5_service.get_positions(force_refresh=True)
                positions_valid = self._is_valid_positions_snapshot()
                if positions is not None and positions.empty and positions_valid:
                    # An empty list that contradicts the account reading is a
                    # bridge hiccup, not a flat account: MT5 answered
                    # positions_get() with () while account_info still reported
                    # open exposure (observed 2026-11-18 05:04: profit -26.31
                    # with 16 positions still open 25 s later). Fail closed —
                    # the next cycle re-evaluates with fresh data.
                    if not self._account_confirms_flat(account_info):
                        positions_valid = False
                        logger.warning(
                            "Empty positions snapshot contradicts the account "
                            "(profit=%s margin=%s) — treating as invalid, not flat",
                            account_info.get('profit'), account_info.get('margin'),
                        )
                if positions is not None and not positions.empty:
                    self._last_positions_profit = self._positions_total_profit(positions)
                # Session max/min belong to the operation cycle tracker; this
                # loop only announces new extremes.
                self._announce_session_extremes(current_profit)

                # Calculate total swap from open positions
                total_swap = 0.0
                if positions is not None and not positions.empty:
                    total_swap = positions['swap'].sum() if 'swap' in positions.columns else 0.0
                
                self._state_store.update_account_data(
                    balance=account_info.get('balance'),
                    equity=account_info.get('equity'),
                    margin=account_info.get('margin'),
                    free_margin=account_info.get('free_margin'),
                    margin_level=account_info.get('margin_level'),
                    credit=account_info.get('credit'),
                    total_swap=total_swap,
                    currency=account_info.get('currency'),
                    leverage=account_info.get('leverage'),
                    server=account_info.get('server')
                )
                
                # Cache positions for non-blocking UI access (fixes fragment blocking issue)
                self._state_store.update_positions_data(positions_df=positions if positions is not None else None)

                # The journal is driven only by a valid positions snapshot. It
                # finalizes tickets that disappeared and flushes closed entries
                # atomically for the operator's trade diary.
                journal_result = self._update_trade_journal(
                    account_info, positions, snapshot_valid=positions_valid)
                if journal_result and journal_result.get("closed_count"):
                    self._cycle_closed_count += int(journal_result["closed_count"])
                    self._cycle_closed_profit += float(journal_result.get("closed_profit") or 0.0)
                    self._accumulate_day_realized(
                        float(journal_result.get("closed_profit") or 0.0),
                        int(journal_result["closed_count"]),
                    )

                # Persist trade snapshots so the operator can review history.
                # Throttled inside _save_trade_snapshot_throttled: at most one
                # write per 5s, only when tickets change or profit moves >= 0.01
                # (no heartbeat when idle). The 60s cadence elsewhere in this
                # service is the multi-strategy signal scan, not snapshots.
                self._save_trade_snapshot_throttled(
                    account_info, positions, current_profit, snapshot_valid=positions_valid)

                # Critical Safety Check: Negative Margin
                if self._alert_service:
                    # Pass raw readings (None when missing): the checks ignore
                    # unknown data instead of treating it as 0.0, which fired
                    # phantom beeps on transient MT5 gaps.
                    self._alert_service.check_negative_margin(account_info.get('free_margin'))
                    now = time.time()
                    if now - self._last_margin_warning_at >= self._margin_warning_cooldown:
                        if self._alert_service.check_margin_warning(
                            account_info.get('margin_level'),
                            positions_open=positions is not None and not positions.empty,
                        ):
                            self._last_margin_warning_at = now
                    self._run_cycle_step(
                        "financial alerts",
                        lambda: self._alert_service.check_financial_alerts(
                            current_profit, account_info.get('equity')
                        ),
                    )
                
            # 3. Position transitions (new tickets or flat account).
            # check_new_positions diffs counts against the last valid snapshot;
            # the first snapshot only seeds the counter, so a worker restart
            # never replays pre-existing positions as new. The transition is
            # decided from THIS cycle's captured validity: an unknown read must
            # never be announced as "all positions closed".
            if account_info and positions is not None and positions_valid:
                try:
                    count = 0 if getattr(positions, 'empty', True) else len(positions)
                    closed_count = self._cycle_closed_count
                    closed_profit = (
                        self._cycle_closed_profit
                        if closed_count
                        else self._last_positions_profit
                    )
                    self._roll_day_realized_if_needed()
                    if count == 0 and getattr(self._alert_service, "last_position_count", None):
                        self._refresh_day_realized_from_history(account_info)
                    self._alert_service.check_new_positions(
                        count,
                        positions,
                        closed_profit=closed_profit,
                        closed_count=closed_count or None,
                        day_profit=self._day_realized_profit,
                        day_trades=self._day_realized_trades or None,
                        # Equity da leitura atual: é a base do resultado da
                        # operação (flat == balance) que decide o lembrete de saque.
                        equity=account_info.get('equity'),
                    )
                except (AttributeError, KeyError, TypeError, ValueError) as exc:
                    logger.debug("New-position check skipped: %s", exc)
                # Lembrete de saque: só consulta o MT5 quando a checagem vence.
                self._check_withdrawal_reminder_safe()
        except Exception as e:
            logger.error(f"Notification account/position stage failed: {e}", exc_info=True)

        # Independent stages run even when the account snapshot or one sibling
        # stage failed. Their own helpers log the exception with a stack trace.
        self._run_cycle_step("_check_price_alerts_safe", self._check_price_alerts_safe)

        # Only a known reading may move the cross-zero latch.
        if current_profit is not None:
            self._run_cycle_step(
                "_check_profit_cross_zero",
                lambda: self._check_profit_cross_zero(current_profit, positions=positions),
            )

        self._run_cycle_step("_check_tp_execution", self._check_tp_execution)
        self._run_cycle_step("_run_signal_scan_safe", self._run_signal_scan_safe)
        self._run_cycle_step("_run_indicator_scan_safe", self._run_indicator_scan_safe)
        self._run_cycle_step(
            "_check_economic_calendar",
            lambda: self._check_economic_calendar(positions=positions if account_info else None),
        )
        self._run_cycle_step("_check_session_transitions", self._check_session_transitions)
        self._run_cycle_step(
            "_check_market_close",
            lambda: self._check_market_close(positions if account_info else None),
        )

    def _update_trade_journal(self, account_info, positions, snapshot_valid: Optional[bool] = None) -> Optional[Dict[str, Any]]:
        """Observe positions and return the realized result of closed tickets.

        ``snapshot_valid`` is the validity of the frame being observed. When it
        is omitted the shared flag is read, which is only correct for callers
        that just made the read on this same thread.
        """
        if not self._trade_journal or positions is None:
            return None
        try:
            if snapshot_valid is None:
                snapshot_valid = bool(getattr(self._mt5_service, "last_positions_snapshot_valid", True))
            if not snapshot_valid:
                return None
            position_records = positions.to_dict(orient="records") if not positions.empty else []
            open_ids = self._trade_journal.open_trade_ids(account_info)
            current_ids = {
                self._trade_journal.position_trade_id(account_info, item)
                for item in position_records if item.get('ticket') is not None
            }
            closed_ids = open_ids - current_ids
            close_deals = self._load_trade_close_deals(closed_ids)
            result = self._trade_journal.observe(
                account_info,
                position_records,
                close_deals=close_deals,
                snapshot_valid=snapshot_valid,
            )
            closed = list((result or {}).get("closed") or [])
            if not closed:
                return {"closed_count": 0, "closed_profit": 0.0}
            closed_profit = 0.0
            for trade_id in closed:
                record = self._trade_journal.get_trade(trade_id)
                net_profit = (record or {}).get("result", {}).get("net_profit")
                closed_profit += float(net_profit or 0.0)
            return {"closed_count": len(closed), "closed_profit": closed_profit}
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            logger.error("Trade journal observation failed: %s", exc, exc_info=True)
            return None

    @staticmethod
    def _positions_total_profit(positions) -> float:
        """Aggregate floating P/L for the fallback when deals are unavailable."""
        if positions is None or getattr(positions, "empty", True):
            return 0.0
        total = 0.0
        for column in ("profit", "swap", "commission"):
            if column not in positions.columns:
                continue
            for value in positions[column].tolist():
                try:
                    total += float(value or 0.0)
                except (TypeError, ValueError):
                    continue
        return total

    def _load_trade_close_deals(self, closed_ids):
        """Fetch deals only when a position disappeared; idle cycles do no IO."""
        if not closed_ids or not self._history_service:
            return {}
        try:
            from datetime import timedelta, datetime
            entry_times = self._trade_journal.entry_times_for(closed_ids)
            date_from = min(entry_times) - timedelta(minutes=1) if entry_times else datetime.now() - timedelta(days=30)
            deals_df = self._history_service.get_deals(date_from=date_from, date_to=datetime.now())
            if deals_df is None or deals_df.empty or "position_id" not in deals_df.columns:
                return {}
            result = {}
            position_ids = self._trade_journal.position_ids_for(closed_ids)
            for trade_id in closed_ids:
                position_id = position_ids.get(trade_id, int(str(trade_id).split(":")[-1]))
                rows = deals_df[deals_df["position_id"].astype(str) == str(position_id)]
                if not rows.empty:
                    result[position_id] = {"deals": rows.to_dict(orient="records")}
            return result
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            logger.warning("Could not enrich closed trade with MT5 deals: %s", exc)
            return {}

    def _save_trade_snapshot_throttled(self, account_info, positions, current_profit: float,
                                       snapshot_valid: Optional[bool] = None):
        """Persist trade snapshots only when something actually changed.

        A snapshot is written when the set of open tickets changes (entry/exit)
        or when the floating profit moved meaningfully (>= 0.01). Idle cycles
        with no change write nothing — there is no heartbeat. A 5s minimum
        interval avoids hammering the disk when values change every cycle.

        A failed read is never persisted: writing its empty frame recorded a
        phantom "0 positions" point in the operational curve (2026-11-18
        05:04:29, account profit -26.31 with 16 positions still open).
        """
        if not self._data_storage:
            return
        if snapshot_valid is None:
            snapshot_valid = self._is_valid_positions_snapshot()
        if not snapshot_valid:
            return
        try:
            tickets = set()
            records = []
            if positions is not None and not positions.empty:
                position_records = positions.to_dict(orient="records")
                records = position_records
                tickets = {str(p.get("ticket")) for p in position_records}
            now = time.time()
            # Throttle disk writes to at most one per 5s even when values are
            # changing every cycle; idle cycles still produce zero writes.
            # A real entry/exit landing inside the window is picked up by the
            # next cycle past the throttle (max ~5s delay), never lost.
            if now - self._last_trade_snapshot_time < 5.0:
                return
            profit = float(current_profit or 0.0)
            profit_moved = (
                self._last_trade_snapshot_profit is None
                or abs(profit - self._last_trade_snapshot_profit) >= 0.01
            )
            if tickets != self._last_trade_snapshot_tickets or profit_moved:
                self._data_storage.save_trade_snapshot(account_info, records, current_profit)
                self._last_trade_snapshot_tickets = tickets
                self._last_trade_snapshot_profit = profit
                self._last_trade_snapshot_time = now
        except sqlite3.DatabaseError as exc:
            # DB write failure (e.g. locked beyond _write retries, malformed):
            # DataStorage spools the snapshot for replay; count here so the
            # loss window is visible even if spooling itself reported it.
            self._snapshot_write_errors = getattr(self, "_snapshot_write_errors", 0) + 1
            logger.error(
                f"Error saving trade snapshot (database write, count={self._snapshot_write_errors}): {exc}"
            )
        except OSError as exc:
            # Spool itself failed (e.g. disk full): the snapshot is lost, but
            # the poll tick must survive and the failure stays counted/visible.
            self._snapshot_write_errors = getattr(self, "_snapshot_write_errors", 0) + 1
            logger.error(
                f"Error saving trade snapshot (spool write, count={self._snapshot_write_errors}): {exc}"
            )
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            logger.error(f"Error saving trade snapshot: {exc}")

    def _is_valid_positions_snapshot(self):
        return bool(getattr(self._mt5_service, "last_positions_snapshot_valid", False))

    # An account with no open positions reports no floating profit and no
    # margin. Any meaningful deviation means the empty positions frame is not a
    # trustworthy flat reading.
    _FLAT_ACCOUNT_TOLERANCE = 0.01

    @classmethod
    def _account_confirms_flat(cls, account_info) -> bool:
        """True when the account reading is consistent with a flat book.

        Fails closed: an unknown profit/margin reading is not a confirmation, so
        an empty positions list is never announced as "all positions closed" on
        a contradictory or missing account reading.
        """
        if not account_info:
            return False
        profit = account_info.get('profit')
        if profit is None:
            return False
        try:
            if abs(float(profit)) > cls._FLAT_ACCOUNT_TOLERANCE:
                return False
        except (TypeError, ValueError):
            return False
        margin = account_info.get('margin')
        if margin is not None:
            try:
                if abs(float(margin)) > cls._FLAT_ACCOUNT_TOLERANCE:
                    return False
            except (TypeError, ValueError):
                pass
        return True

    def _announce_session_extremes(self, current_profit: float):
        """Alert on a new session max/min profit using the cycle tracker's values.

        The tracker alone decides when an operation starts and holds its
        extremes. Values are compared with the last announced ones of the same
        ``cycle_id``; a different id re-seeds the baseline without alerting.
        """
        tracker = self._operation_cycle
        if tracker is None:
            return
        try:
            cycle = tracker.public_state()
        except Exception as exc:  # noqa: BLE001 - alerts must never stop this loop
            logger.debug("Operation cycle unavailable for alerts: %s", exc)
            return
        cycle_id = cycle.get("cycle_id")
        extremes = cycle.get("extremes") or {}
        max_profit = extremes.get("max_profit")
        min_profit = extremes.get("min_profit")
        new_max = new_min = False
        if cycle_id != self._alert_cycle_id:
            if cycle.get("start_kind") != "manual_reset":
                # A new operation: its realized result starts from zero. A
                # manual metrics reset keeps the operation's realized result.
                self._cycle_closed_count = 0
                self._cycle_closed_profit = 0.0
            self._alert_cycle_id = cycle_id
            self._alert_max_profit = max_profit
            self._alert_min_profit = min_profit
        else:
            if max_profit is not None and (self._alert_max_profit is None or max_profit > self._alert_max_profit):
                previous = self._alert_max_profit
                self._alert_max_profit = max_profit
                if previous is not None and self._alert_service:
                    new_max = True
                    self._alert_service.alert_new_max_profit(max_profit, previous)
            if min_profit is not None and (self._alert_min_profit is None or min_profit < self._alert_min_profit):
                previous = self._alert_min_profit
                self._alert_min_profit = min_profit
                if previous is not None and self._alert_service:
                    new_min = True
                    self._alert_service.alert_new_min_profit(min_profit, previous)

        self._state_store.update_profit_data(
            current_profit=current_profit,
            max_profit=max_profit,
            min_profit=min_profit,
            new_max=new_max,
            new_min=new_min,
        )
        self._event_manager.publish(ProfitUpdatedEvent(
            current_profit=current_profit,
            max_profit=max_profit,
            min_profit=min_profit,
            timestamp=time.time(),
            new_max=new_max,
            new_min=new_min,
        ))
        # Flush extreme alerts after processing to apply debounce logic
        if self._alert_service:
            self._alert_service._flush_extreme_alerts()

    def _check_price_alerts_safe(self):
        if time.time() - self._last_alert_check_time < 2.0: return
        if not self._price_alert_service or not self._data_storage: return
        
        try:
            watchlist = self._data_storage.load_watchlist()
            if not watchlist: return
            
            # Collect prices for StateStore cache (fixes fragment blocking issue)
            prices_map = {}
            
            for symbol in watchlist:
                tick = self._mt5_service.get_symbol_tick(symbol)
                if tick:
                    price = tick.bid if tick.bid > 0 else tick.last
                    if price > 0:
                        self._price_alert_service.check_price_alerts(symbol, price)
                        # Cache price data for SignalsService (non-blocking UI access)
                        prices_map[symbol] = {
                            'symbol': symbol,
                            'bid': tick.bid,
                            'ask': tick.ask,
                            'last': tick.last,
                            'source': 'MT5'
                        }
            
            # Update StateStore price cache for SignalsService to use
            if prices_map:
                self._state_store.update_prices_data(prices_map=prices_map)
                
            self._last_alert_check_time = time.time()
        except (AttributeError, KeyError, TypeError) as exc:
            logger.debug("Price alert check skipped: %s", exc)

    def _check_profit_cross_zero(self, current_profit: float, positions: Any = None):
        # Unknown reading (MT5 timeout -> None account_info): ignore WITHOUT
        # touching the latched state or the cooldown. Same rule the margin
        # checks already follow — treating missing data as 0.0 fired phantom
        # red/green transitions.
        if current_profit is None:
            return
        # Zero is neutral, not red. ``profit > 0`` classified exactly 0.0 as
        # negative, so any transient/flat zero emitted "Profit Turned Red!
        # dropped below zero! Current: $0.00" (12 of 24 down alerts in
        # alert_history.json were at $0.00, each immediately followed by a
        # new-max-profit alert proving the zero was phantom). Keep the latch
        # as-is on zero; a later strictly-negative reading still crosses.
        if current_profit == 0:
            return
        now = time.time()
        if now - self._last_profit_cross_0_time < self._profit_cross_cooldown: return

        is_pos = current_profit > 0
        # Establish the baseline silently. A newly started worker must never
        # announce a transition merely because its initial profit is positive
        # or negative.
        if self._is_profit_positive is None:
            self._is_profit_positive = is_pos
            return
        if is_pos != self._is_profit_positive:
            # Cooldown applies only after a real transition, not to baseline.
            if now - self._last_profit_cross_0_time < self._profit_cross_cooldown:
                return
            direction = "up" if is_pos else "down"
            # A "down" crossing with NO open positions means the basket was
            # closed (profit realized, floating back to zero) — e.g. the equity
            # seeker closed a WINNING basket. That is not a loss warning; the
            # all-positions-closed alert already covers it.
            flat = positions is not None and len(positions) == 0
            if direction == "down" and flat:
                logger.info("profit crossed zero with flat book (basket closed) — suppressing loss warning")
            elif self._alert_service:
                self._alert_service.alert_profit_cross_zero(current_profit, direction)
            self._is_profit_positive = is_pos
            self._last_profit_cross_0_time = now

    # ------------------------------------------------------- day P/L + withdrawal
    def _roll_day_realized_if_needed(self) -> None:
        """Zera o realizado do dia quando a data local muda."""
        today = datetime.now().strftime("%Y-%m-%d")
        if self._day_realized_date != today:
            self._day_realized_date = today
            self._day_realized_profit = 0.0
            self._day_realized_trades = 0

    def _accumulate_day_realized(self, profit: float, count: int) -> None:
        self._roll_day_realized_if_needed()
        self._day_realized_profit += profit
        self._day_realized_trades += count

    def _refresh_day_realized_from_history(self, account_info: dict) -> bool:
        """Rebuild the day total from the same records used by Trade Analytics.

        The in-memory accumulator only knows closures observed by this process,
        so it omits trades closed before a worker restart. Refresh once on the
        open->flat transition, after the journal has persisted its closures.
        """
        if not self._data_storage:
            return False
        try:
            from services.instrument_identity import account_identity
            from services.trade_analytics_service import TradeAnalyticsService

            historical = list(self._data_storage.load_historical_trades() or [])
            journal = self._data_storage.load_trade_journal() or {}
            if not isinstance(journal, dict):
                return False
            records = journal.get("trades", [])
            # DataStorage returns this untouched empty schema when the journal
            # is missing/empty AND when its read fails. If this process already
            # realized trades, do not replace their newer result with a
            # historical-only total after a degraded journal read.
            if not records and journal.get("updated_at") is None and self._day_realized_trades:
                return False
            items = historical + [
                {**record, "account": record.get("account_identity") or {}, "source": "journal"}
                for record in records
                if isinstance(record, dict) and record.get("status") == "closed"
            ]
            today = datetime.now().strftime("%Y-%m-%d")
            items = TradeAnalyticsService.filter_trades(
                items,
                account_key=account_identity(account_info)["account_key"],
                date_from=today,
                date_to=today,
            )
            items = TradeAnalyticsService.deduplicate_trades(items)
            profit = round(sum(TradeAnalyticsService._profit(item) for item in items), 8)
        except Exception as exc:  # noqa: BLE001 - retain the live accumulator when storage is unavailable
            logger.warning("Could not rebuild realized day P/L from history: %s", exc)
            return False
        self._day_realized_date = today
        self._day_realized_profit = profit
        self._day_realized_trades = len(items)
        return True

    def _has_withdrawal_since(self, since: Optional[float]) -> Optional[bool]:
        """WD no histórico de deals de balance desde ``since`` (tri-state; None = MT5 falhou).

        ``history_deals_get`` roda no worker (dono do MT5) via fila serializada.
        A janela começa no fechamento da operação (com uma folga para um saque
        feito logo antes do último fechamento), não na meia-noite: um lembrete
        que sobreviveu ao restart precisa enxergar o saque feito no dia anterior.
        """
        if not self._mt5_service:
            return None
        try:
            from datetime import datetime as _dt, timedelta as _td

            tokens = tuple(getattr(config, 'WITHDRAWAL_COMMENT_TOKENS', ()) or ()) or (
                "wd", "withdraw", "withdrawal", "saque", "retirada",
            )
            grace = float(getattr(config, 'WITHDRAWAL_LOOKBACK_GRACE_SECONDS', 3600.0) or 0.0)
            start = _dt.now().replace(hour=0, minute=0, second=0, microsecond=0)
            if since:
                try:
                    # A janela começa no fechamento da operação (com folga), não
                    # na meia-noite: um saque feito de manhã não pode cancelar o
                    # lembrete de um lucro realizado à tarde, e um lembrete que
                    # sobreviveu ao restart ainda enxerga o saque de ontem.
                    start = _dt.fromtimestamp(float(since) - grace)
                except (OverflowError, OSError, ValueError):
                    pass

            def fetch():
                import MetaTrader5 as mt5
                deals = mt5.history_deals_get(start, _dt.now() + _td(days=1)) or ()
                for d in deals:
                    if getattr(d, "type", None) != 2:  # DEAL_TYPE_BALANCE
                        continue
                    comment = str(getattr(d, "comment", "") or "").lower()
                    if any(token in comment for token in tokens):
                        return True
                return False

            try:
                return bool(self._mt5_service.run_serialized(fetch, timeout=8.0, priority="bulk"))
            except TypeError:
                return bool(self._mt5_service.run_serialized(fetch, timeout=8.0))
        except Exception:  # noqa: BLE001 - lembrete é best effort
            logger.debug("withdrawal lookup failed", exc_info=True)
            return None

    def _has_withdrawal_today(self) -> Optional[bool]:
        """Compatibilidade: janela a partir da meia-noite local."""
        return self._has_withdrawal_since(None)

    def _check_withdrawal_reminder_safe(self) -> None:
        """Dispara o lembrete de saque apenas quando vencido; MT5 só nesses instantes."""
        if not self._alert_service or not self._alert_service.withdrawal_check_due():
            return
        try:
            state = self._alert_service.withdrawal_state()
            self._alert_service.check_withdrawal_reminder(
                self._has_withdrawal_since(state.get('scheduled_at'))
            )
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            logger.debug("withdrawal reminder skipped: %s", exc)

    def _check_tp_execution(self):
        if time.time() - self._last_tp_check_time < 5.0: return
        self._last_tp_check_time = time.time()
        
        if not self._history_service: return
        
        try:
            # Broker-anchored clock: the local machine clock can drift from
            # the broker (observed: several hours of drift).  Deriving the
            # window from the local wall clock can pull deals hours old into
            # the "live" range; anchoring to the broker tick clock prevents
            # that.  If the tick is unavailable, rebuild the same broker
            # frame from the measured offset or fail closed.  A raw UTC
            # fallback is unsafe because history timestamps use broker wall
            # time encoded as UTC.
            server_now = self._mt5_service.get_server_time_utc() if self._mt5_service else None
            if server_now is None:
                offset = None
                try:
                    offset_getter = getattr(self._mt5_service, "get_server_utc_offset_hours", None)
                    if callable(offset_getter):
                        offset = offset_getter()
                except Exception:  # noqa: BLE001 - no trustworthy broker clock
                    offset = None
                if offset is None:
                    logger.info("Skipping TP/SL history check: broker clock unavailable")
                    return
                try:
                    offset = float(offset)
                except (TypeError, ValueError):
                    logger.info("Skipping TP/SL history check: broker offset is invalid")
                    return
                if not math.isfinite(offset):
                    logger.info("Skipping TP/SL history check: broker offset is non-finite")
                    return
                try:
                    server_now = datetime.now(timezone.utc) + timedelta(hours=offset)
                except (OverflowError, ValueError):
                    logger.info("Skipping TP/SL history check: broker offset is out of range")
                    return
            end = server_now
            start = end - timedelta(minutes=5)
            # Fix: get_deals returns DataFrame, convert to records for iteration
            deals_df = self._history_service.get_deals(date_from=start, date_to=end)
            deal_rows = deals_df.to_dict('records')
            if not getattr(self, "_tp_history_seeded", False):
                # A worker restart must never replay the history window.  Keep
                # the ids so the next poll sees only executions that arrive
                # after this successful baseline.
                for deal in deal_rows:
                    self._mark_tp_seen(deal.get('ticket'))
                self._tp_history_seeded = True
                logger.info("TP/SL history baseline seeded with %d deal(s); no historical notifications sent", len(deal_rows))
                return
            if not deal_rows:
                return

            max_age = max(0.0, float(getattr(config, "DEAL_NOTIFICATION_MAX_AGE_SECONDS", 120.0)))
            # Freshness gate is also broker-anchored (same clock as the window),
            # so a deal's age is measured in broker time, not local wall time.
            now_utc = server_now
            new_deals: list[tuple[str, dict]] = []
            for deal in deal_rows:
                ticket = deal.get('ticket')
                if ticket in self._processed_tp_tickets: continue
                # Only exit/in-out deals can be an executed TP/SL.  An opening
                # deal with an arbitrary broker comment must not alert.
                if deal.get('entry') not in (1, 2, '1', '2'):
                    self._mark_tp_seen(ticket)
                    continue
                occurred_at = self._deal_time_utc(deal)
                if occurred_at is None or abs((now_utc - occurred_at).total_seconds()) > max_age:
                    self._mark_tp_seen(ticket)
                    logger.info("Suppressing stale TP/SL history deal ticket=%s symbol=%s occurred_at=%s", ticket, deal.get('symbol'), occurred_at)
                    continue
                comment = str(deal.get('comment', '')).lower()
                reason = deal.get('reason', 0)
                is_tp = 'tp' in comment or 'take profit' in comment
                # reason 4 == DEAL_REASON_SL, reason 6 == DEAL_REASON_SO (stop out);
                # the comment check catches broker variations. reason 3
                # (DEAL_REASON_EXPERT) is the EA/equity-seeker closing the basket —
                # it is NOT an SL even when one member closes negative, because the
                # aggregate close can still be a winning one.
                is_sl = ('sl' in comment or 'stop loss' in comment
                         or 'stop out' in comment or 'stopout' in comment or reason in (4, 6))
                is_automation = reason == 3 and not is_tp
                kind = ("tp" if (is_tp and deal.get('profit', 0) > 0)
                        else "sl" if (is_sl and deal.get('profit', 0) < 0)
                        else "automation" if is_automation else None)
                if kind:
                    new_deals.append((kind, deal))
                self._mark_tp_seen(ticket)

            # Batch guard: when the equity seeker (or the broker) closes MANY
            # positions at once, alerting per deal is spam (observed on HK50:
            # a winning basket repeated TP sounds non-stop). With 2+ deals in
            # the same pass, one combined desktop notification + history entry
            # replaces the per-deal sounds; the aggregate
            # ``all_positions_closed`` alert remains the audible summary.
            if len(new_deals) >= 2 and self._alert_service:
                total = sum(float(d.get('profit') or 0) for _, d in new_deals)
                symbols = ", ".join(sorted({str(d.get('symbol')) for _, d in new_deals}))
                title = f"📦 {len(new_deals)} posições encerradas em lote"
                message = f"{symbols} · resultado somado: {total:+.2f}"
                if hasattr(self._alert_service, 'add_alert'):
                    # ``add_alert(alert_type, message, data)`` — the extra fields
                    # (including the custom title) go in ``data``, which updates
                    # the history entry after the defaults are built.
                    self._alert_service.add_alert(
                        'batch_closed', message,
                        {'title': title, 'total_closed': len(new_deals), 'profit': total, 'symbol': symbols},
                    )
                logger.info("batch close: %s deals (%s) total %+.2f — individual sounds suppressed",
                            len(new_deals), symbols, total)
                for kind, deal in new_deals:
                    self._alert_service._add_to_history({
                        'type': f'{kind}_hit_batched', 'symbol': deal.get('symbol'),
                        'message': f"{deal.get('ticket')} {deal.get('symbol')}: {float(deal.get('profit') or 0):+.2f} (lote)",
                        'profit': deal.get('profit'), 'timestamp': self._alert_service._get_timestamp(),
                    })
                return

            for kind, deal in new_deals:
                if not self._alert_service:
                    continue
                ticket, symbol = deal.get('ticket'), deal.get('symbol')
                profit = deal.get('profit')
                if kind == "tp":
                    self._alert_service.alert_tp_hit(ticket, symbol, profit)
                elif kind == "sl":
                    # Loss is ONLY alerted on the open→flat transition
                    # (alert_all_positions_closed). Individual SL deals are
                    # logged but never toasted — a basket close of 40 SL deals
                    # must produce ZERO individual toasts, not 40.
                    logger.info("sl deal (suppressed toast, flat-transition alert covers it): "
                                "ticket=%s symbol=%s profit=%s", ticket, symbol, profit)
                else:
                    logger.info("automation close at loss: ticket=%s symbol=%s profit=%s (basket close, no SL sound)",
                                ticket, symbol, profit)
                    
            # Prune handled tickets by age (6 hours, well past the 5-minute
            # sliding window) instead of an arbitrary count, so a fresh ticket
            # is never evicted while it can still reappear in a later poll or
            # after a transient broker-clock/query fault.
            cutoff = time.monotonic() - 6 * 3600.0
            if len(self._processed_tp_tickets) > 100:
                self._processed_tp_tickets = {
                    t: ts for t, ts in self._processed_tp_tickets.items() if ts > cutoff
                }
        except (AttributeError, KeyError, ValueError) as e:
            logger.error(f"Error checking TP execution: {e}", exc_info=True)

    @staticmethod
    def _deal_time_utc(deal: Dict[str, Any]) -> Optional[datetime]:
        """Normalize a history deal time for the stale-execution gate.

        ``TradeHistoryService`` may return ISO server epochs as naive UTC wall
        clock values, native datetimes, or epoch floats.  Unknown timestamps
        fail closed: a desktop SL toast without a trustworthy execution time is
        worse than a missing duplicate toast.
        """
        value = deal.get('time_msc') or deal.get('time')
        if isinstance(value, datetime):
            stamp = value
        else:
            try:
                stamp = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
            except (TypeError, ValueError):
                # MT5 may return epoch floats (seconds since epoch); handle them.
                try:
                    stamp = datetime.fromtimestamp(float(value), tz=timezone.utc)
                except (TypeError, ValueError, OSError):
                    return None
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return stamp.astimezone(timezone.utc)

    def _mark_tp_seen(self, ticket) -> None:
        """Record a deal ticket as handled (time-stamped for age-based pruning)."""
        if ticket is None:
            return
        # Keep only the earliest sighting so age reflects first processing.
        self._processed_tp_tickets.setdefault(ticket, time.monotonic())

    def _run_signal_scan_safe(self):
        """Run multi-strategy signal scan using RealtimeScanner."""
        from config import ENABLE_SIGNALS
        if not ENABLE_SIGNALS:
            return  # Signal scanning disabled
        if time.time() - self._last_signal_scan_time < self._signal_scan_interval:
            return
        
        # Use RealtimeScanner for ALL strategies (preferred)
        if self._realtime_scanner:
            try:
                watchlist = self._data_storage.load_watchlist() if self._data_storage else []
                if watchlist:
                    threading.Thread(
                        target=self._realtime_scanner.run_watchlist_tasks,
                        name="MultiStrategyScanner",
                        daemon=True
                    ).start()
                    self._last_signal_scan_time = time.time()
                    return
            except (RuntimeError, AttributeError) as e:
                logger.error(f"Multi-strategy scan failed: {e}", exc_info=True)

        # Fallback to legacy SmartMoneyAutomation (only IVR/SMC)
        if self._smart_money_automation:
            try:
                threading.Thread(
                    target=self._smart_money_automation.scan_active_symbols,
                    name="SignalScanner",
                    daemon=True
                ).start()
                self._last_signal_scan_time = time.time()
            except (RuntimeError, AttributeError) as e:
                logger.error(f"Legacy signal scan failed: {e}", exc_info=True)

    def _run_indicator_scan_safe(self):
        """Indicator scanning is now handled by RealtimeScanner.run_watchlist_tasks
        which delegates to IndicatorScanner.scan_all(). This method is kept as a
        no-op for logging/debugging of the scan interval but performs no duplicate scan.
        """
        if time.time() - self._last_indicator_scan_time < self._indicator_scan_interval:
            return
        self._last_indicator_scan_time = time.time()

    def _check_economic_calendar(self, positions=None):
        """Check for economic events and trigger alerts"""
        if time.time() - self._last_calendar_check_time < self._calendar_check_interval:
            return
            
        try:
            # Reuse the position snapshot already fetched for this cycle.
            # Calendar alerts are non-critical and must not issue another MT5 call.
            if positions is None:
                positions = self._mt5_service.get_positions()
            has_open_positions = positions is not None and not positions.empty

            # D1: calendar is MT5-free and weekly. Never use the priority MT5
            # queue here; the dedicated job / API refresh owns native fetches.
            try:
                self._calendar_service.ensure_fresh_async(mt5_service=None)
            except (AttributeError, TypeError, ValueError) as exc:
                logger.error(f"Calendar refresh error: {exc}")

            alerts = self._calendar_service.check_upcoming_events(has_open_positions=has_open_positions)
            
            for alert in alerts:
                if self._alert_service:
                    is_urgent = alert.get('type') == 'economic_event_15m'
                    self._alert_service.alert_economic_event(
                        event_title=alert['event']['event'],
                        message=alert['message'],
                        is_urgent=is_urgent
                    )
            
            self._last_calendar_check_time = time.time()
            
        except (AttributeError, KeyError, ValueError) as e:
            logger.error(f"Error checking economic calendar: {e}", exc_info=True)

    def _check_session_transitions(self):
        """Check for upcoming session transitions and send notifications.
        
        Notifications:
        - 15 minutes before session START
        - 30 minutes before session END
        """
        if time.time() - self._last_session_check_time < self._session_check_interval:
            return
        
        self._last_session_check_time = time.time()
        
        try:
            from services.session_service import SessionService
            from datetime import datetime
            
            # Get transitions within next 35 minutes (to catch 30-min warnings)
            transitions = SessionService.get_upcoming_transitions(minutes_ahead=35)
            
            for t in transitions:
                minutes = t['minutes_until']
                session_name = t['label']
                emoji = t['emoji']
                transition_type = t['type']
                
                # Create unique key to avoid duplicate alerts
                # Include date to reset daily (use NY time for consistency)
                from core.time_service import TimeService
                today = TimeService.get_ny_time_from_mt5().strftime('%Y-%m-%d')
                alert_key = f"{today}_{t['session']}_{transition_type}_{t['mt5_hour']}"
                
                if alert_key in self._alerted_session_transitions:
                    continue
                
                # Determine if we should alert
                should_alert = False
                message = ""
                
                if transition_type == 'start' and 10 <= minutes <= 20:
                    # 15 min before start (window: 10-20 min)
                    should_alert = True
                    message = f"{emoji} {session_name} começa em ~15 min ({t['mt5_hour']:02d}:{t.get('mt5_minute', 0):02d} MT5)"
                    if t['session'] == 'overlap':
                        message = f"⚔️ KILLZONE (London/NY Overlap) começa em ~15 min!"
                
                elif transition_type == 'end' and 25 <= minutes <= 35:
                    # 30 min before end (window: 25-35 min)
                    should_alert = True
                    message = f"{emoji} {session_name} termina em ~30 min ({t['mt5_hour']:02d}:{t.get('mt5_minute', 0):02d} MT5)"
                    if t['session'] == 'overlap':
                        message = f"⚔️ KILLZONE termina em ~30 min - Prepare para reduzir exposição"
                
                if should_alert and self._alert_service:
                    self._alert_service.add_alert(
                        alert_type='session_transition',
                        message=message,
                        data={'session': t['session'], 'type': transition_type}
                    )
                    self._alerted_session_transitions.add(alert_key)
                    logger.info(f"Session transition alert: {message}")
            
            # Cleanup old alert keys (keep only today's)
            from core.time_service import TimeService
            today = TimeService.get_ny_time_from_mt5().strftime('%Y-%m-%d')
            self._alerted_session_transitions = {
                k for k in self._alerted_session_transitions 
                if k.startswith(today)
            }
            
        except (AttributeError, KeyError, ValueError) as e:
            logger.error(f"Error checking session transitions: {e}", exc_info=True)

    # =========================================================================
    # Market close / swap (carry) warnings for open positions
    # =========================================================================

    def _check_market_close(self, positions) -> None:
        """Warn per position when its market close/rollover is soon + carry cost.

        Milestones at 90 min and 60 min before the boundary (fail-safe windows so a
        30s poll never misses them). Each (ticket, close, milestone) fires once;
        a position held across days re-arms on the next boundary. Crypto is 24/7:
        the boundary is the nightly swap rollover (no market close). All assets
        — every symbol in the ICT watchlist — get a swap projection. Symbol info
        (swap mode/rates, 3-day rollover) comes from the broker via symbol_info.
        """
        import MetaTrader5 as mt5
        from datetime import datetime
        from services.market_close_service import position_close_brief
        from services.trade_enrichment import server_now as server_now_from_offset

        if positions is None:
            # Unknown reading (the caller passes None when the account read
            # timed out): keep the dedup memory. Clearing it here made the
            # next good poll refire every ticket after a transient MT5 hiccup.
            return
        if getattr(positions, "empty", True):
            # Confirmed flat: re-arm for the next position.
            self._alerted_market_close.clear()
            return
        if time.time() - self._last_market_close_check_time < self._market_close_check_interval:
            return
        self._last_market_close_check_time = time.time()

        try:
            records = positions.to_dict(orient="records")
        except Exception:
            return
        if not records:
            self._alerted_market_close.clear()
            return

        today = datetime.now().strftime("%Y-%m-%d")
        # Keys are stored as f"{today}|{ticket}|{close_at}|{milestone}"; prune
        # anything whose day prefix is older than today.
        self._alerted_market_close = {k for k in self._alerted_market_close if str(k).split("|", 1)[0] == today}

        # One offset probe (cached in mt5_service) per pass; the schedule uses
        # the server clock, not the local one.
        offset = getattr(self._mt5_service, "get_server_utc_offset_hours", lambda _s: None)(None)
        server_now = server_now_from_offset(float(offset) if offset is not None else 0.0)

        for p in records:
            symbol = str(p.get("symbol") or "").upper()
            ticket = p.get("ticket")
            if not symbol or ticket is None:
                continue
            try:
                vol = float(p.get("volume") or 0.0)
            except (TypeError, ValueError):
                vol = 0.0
            side = "long" if str(p.get("type")) == "Buy" else "short"

            def _info():
                info = mt5.symbol_info(symbol)
                if info is None:
                    return None
                if not info.visible:
                    mt5.symbol_select(symbol, True)
                tick = mt5.symbol_info_tick(symbol)
                return info, tick

            try:
                packed = self._mt5_service.run_serialized(_info, timeout=4.0, priority="bulk")
            except TypeError:
                packed = self._mt5_service.run_serialized(_info, timeout=4.0)
            except Exception:  # noqa: BLE001 - alerts must never break the loop
                continue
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
                "account_currency": (getattr(self._state_store, "account_data", lambda: {})() or {}).get("currency"),
            }
            brief = position_close_brief(symbol, side, vol, payload_info, server_now)
            is_24h = bool(brief.get("trades_24_7"))
            minutes = brief.get("close_in_minutes")
            close_at = brief.get("close_at")
            swap = brief.get("swap_one_night") or {}
            amount = swap.get("amount")
            currency = swap.get("currency") or ""
            triple = bool(brief.get("triple_swap_night"))
            exact = bool(swap.get("exact", True))

            for milestone, label in ((90, "1h30"), (60, "1h")):
                key = f"{today}|{ticket}|{close_at}|{milestone}"
                if key in self._alerted_market_close:
                    continue
                if minutes is None or not (milestone - 5 <= minutes <= milestone + 10):
                    continue
                self._alerted_market_close.add(key)
                swap_txt = (
                    "?" if not exact or amount is None else
                    f"swap {'+' if amount > 0 else ''}{amount:.2f} {currency}{' (3x hoje!)' if triple else ''}"
                )
                reopen = brief.get("reopen_minutes")
                reopen_txt = "" if is_24h else (f", reabre em ~{reopen} min" if reopen else "")
                if is_24h:
                    title = f"🌙 {symbol} rollover em {label} (24h)"
                    message = (
                        f"{side.upper()} {vol} {symbol}: rollover em {label} ({close_at} server, sem fechamento — mercado 24h). "
                        f"{swap_txt}.{reopen_txt}"
                    )
                else:
                    title = f"⏰ {symbol} fecha em {label}"
                    message = (
                        f"{side.upper()} {vol} {symbol}: mercado fecha em {label} ({close_at} server). "
                        f"{swap_txt}.{reopen_txt}"
                    )
                if self._alert_service:
                    try:
                        self._alert_service.send_desktop_notification(title, message)
                        self._alert_service.send_sound_alert(alert_type="market_close_warning", frequency=1200, duration=300)
                        self._alert_service.send_ntfy_notification(title, message, priority="high", tags=["hourglass", "chart"])
                        self._alert_service.add_alert("market_close_warning", message, data={
                            "symbol": symbol, "ticket": ticket, "close_at": close_at,
                            "swap_amount": amount, "triple_swap": triple, "milestone": milestone,
                            "trades_24_7": is_24h, "close_kind": brief.get("close_kind"),
                        })
                    except Exception:  # noqa: BLE001 - delivery failures never kill the loop
                        logger.debug("market-close notification delivery failed", exc_info=True)
                    logger.info("Market close warning: %s", message)

