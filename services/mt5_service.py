"""MetaTrader 5 Service - Connection and basic operations"""
import MetaTrader5 as mt5
import pandas as pd
from typing import Optional, List, Dict, Any, Tuple
from datetime import datetime
import logging
import time
import threading
import queue
import math
from concurrent.futures import Future, TimeoutError as FutureTimeoutError
from typing import Optional, List, Dict, Any, Tuple, Callable
from services.instrument_identity import broker_from_server

logger = logging.getLogger(__name__)

MT5_TIMEOUT_SECONDS = 2.0  # Time to wait for MT5 calls before giving up


def _tp_tolerance(tick_size: float, tp_price: float) -> float:
    """Deadband for broker-side TP writes: skip re-sending when the current
    TP is already within this distance of the computed target. The old
    tick/2 band let live-price jitter re-modify every position on every
    install pass (tens of thousands of SLTP modifications/day, broker
    warning 2026-12-12). 10 ticks / 0.01% of price is economically
    negligible against the aggregate profit target.
    """
    return max(float(tick_size) * 10, abs(float(tp_price)) * 1e-4, 1e-12)


def _account_currency_sensitivity(position, info, cache=None, account=None):
    """Read-only MT5 projection; caller must be on the native owner thread.

    Foreign-profit instruments cannot assume trade_tick_value is converted.
    Probes a larger move/volume to avoid cent rounding returning zero, then
    scales linearly back to the position volume. The projection is a property
    of the SYMBOL, not of the position, so results are memoized per symbol
    (and rounded price bucket) inside ``cache`` to avoid an N+1 MT5 call
    storm on baskets of the same instrument. ``account`` is the caller's
    already-read account sample, reused instead of another account_info().
    """
    profit_currency = getattr(info, 'currency_profit', None)
    if not profit_currency:
        return {}
    if account is None:
        account = mt5.account_info()
    if account is not None and profit_currency == getattr(account, 'currency', None):
        return {}
    try:
        tick_size = float(info.trade_tick_size)
        price = float(position.price_current)
        volume = float(position.volume)
        digits = int(getattr(info, 'digits', 5))
    except (TypeError, ValueError, OverflowError):
        return {'account_sensitivity_required': True}
    if not all(math.isfinite(v) and v > 0 for v in (tick_size, price, volume)):
        return {'account_sensitivity_required': True}
    # Bucket the price so a moving market does not spam fresh projections
    # while still refreshing on real drift.
    price_bucket = round(price, max(0, min(digits, 6)))
    key = (position.symbol, price_bucket)
    cached = cache.get(key) if cache is not None else None
    if cached is None:
        cached = _project_symbol_sensitivity(position, info, probe_price=price,
                                             tick_size=tick_size, digits=digits)
        if cache is not None and cached.get('account_sensitivity_profit'):
            cache[key] = cached
    if not cached:
        return {'account_sensitivity_required': True}
    # Stored per lot; scale linearly to this position's volume.
    return {k: (v * volume if isinstance(v, float) and k.startswith('account_sensitivity_')
                else v) for k, v in cached.items()}


def _project_symbol_sensitivity(position, info, probe_price, tick_size, digits):
    """Per-lot account-currency sensitivity for one symbol (read-only)."""
    result = {'account_sensitivity_required': True}
    try:
        probe_volume = max(1.0, float(getattr(info, 'volume_min', 0.01) or 0.01))
        volume_max = float(getattr(info, 'volume_max', 0) or 0)
        if volume_max > 0:
            probe_volume = min(probe_volume, volume_max)
        distance = max(tick_size * 100, probe_price * .001)
        distance = max(tick_size, round(distance / tick_size) * tick_size)
        if distance >= probe_price:
            return result
        direction = 1 if position.type == mt5.ORDER_TYPE_BUY else -1
        for name, sign in [('profit', 1), ('loss', -1)]:
            close = round(probe_price + direction * sign * distance, digits)
            projected = mt5.order_calc_profit(position.type, position.symbol,
                                              probe_volume, probe_price, close)
            if projected is None or not math.isfinite(projected) or projected * sign <= 0:
                continue
            sensitivity = abs(projected / (close - probe_price)) / probe_volume
            if math.isfinite(sensitivity) and sensitivity > 0:
                result['account_sensitivity_' + name] = sensitivity
    except (TypeError, ValueError, AttributeError, ZeroDivisionError, OverflowError):
        pass
    return result



class MT5Service:
    """Service for interacting with MetaTrader 5 platform"""
    
    def __init__(self):
        self.connected = False
        # PERF: Short-lived cache for account info to reduce MT5 calls
        self._account_info_cache: Optional[Dict[str, Any]] = None
        self._account_info_cache_time: float = 0.0
        self._cache_ttl: float = 0.5  # 500ms cache
        self._positions_cache: Optional[pd.DataFrame] = None
        self._positions_cache_time: float = 0.0
        self._positions_cache_ttl: float = 0.2  # Share near-simultaneous monitor snapshots
        # Validity of the positions read must belong to the READ, not to the
        # service: several threads share this instance (poll, notification,
        # safety, commands) and each one gates a fail-closed decision on the
        # result of its own call. A single shared boolean let a successful read
        # by one thread validate a failed read held by another — that is how a
        # 3 s timeout on 2026-11-18 05:04 became a false "operação encerrada"
        # (16 positions announced as closed while they were still open).
        self._positions_valid_tls = threading.local()
        self._last_positions_snapshot_valid: bool = False  # last read by any thread (introspection only)
        
        # MT5 is process-global and should have exactly one owner thread. A
        # queue keeps initialization, safety, notification, snapshots, and
        # commands on the same native bridge context while callers retain a
        # bounded wait and fail closed on timeout.
        self._lock = threading.RLock()
        self._mt5_call_lock = threading.RLock()
        self._mt5_lifecycle_lock = threading.RLock()
        # D1-final: dual queues on the single owner thread. Safety/poll/commands
        # ride "high"; bulk ICT/GET_RATES/GET_TICKS/calendar/history ride "bulk"
        # and can never head-of-line-block safety: the loop always drains high
        # first and serves bulk at most 1:1 interleaved.
        self._mt5_queue: queue.Queue = queue.Queue()
        self._mt5_bulk_queue: queue.Queue = queue.Queue()
        self._mt5_owner_stop = threading.Event()
        self._mt5_owner_thread: Optional[threading.Thread] = None
        self._bulk_served = 0
        self._bulk_dropped = 0
        self._queue_wait_total = {"high": 0.0, "bulk": 0.0}
        self._queue_wait_count = {"high": 0, "bulk": 0}
        self._execution_total = {"high": 0.0, "bulk": 0.0}
        self._ensure_mt5_owner()

    def _ensure_mt5_owner(self) -> None:
        """Ensure exactly one live owner thread exists for this service."""
        with self._mt5_lifecycle_lock:
            if self._mt5_owner_thread is not None and self._mt5_owner_thread.is_alive():
                return
            self._mt5_queue = queue.Queue()
            if not hasattr(self, "_mt5_bulk_queue") or self._mt5_bulk_queue is None:
                self._mt5_bulk_queue = queue.Queue()
            self._mt5_owner_stop = threading.Event()
            self._mt5_owner_thread = threading.Thread(
                target=self._mt5_owner_loop,
                name="MT5Owner",
                daemon=True,
            )
            self._mt5_owner_thread.start()

    def run_serialized(self, func: Callable, *args, timeout: float = MT5_TIMEOUT_SECONDS, priority: str = "high") -> Any:
        """Run an MT5 bridge call through the single owner thread.

        priority="high": safety/poll/commands. priority="bulk": ICT GET_RATES /
        GET_TICKS, GET_ASSETS, native calendar, history sync. Bulk never blocks
        high: the owner loop drains high first.
        """
        return self._run_with_timeout(func, *args, timeout=timeout, priority=priority)

    def queue_depths(self) -> dict[str, Any]:
        try:
            return {"high": self._mt5_queue.qsize(), "bulk": self._mt5_bulk_queue.qsize(),
                    "bulk_dropped": int(getattr(self, "_bulk_dropped", 0)),
                    "bulk_served": int(getattr(self, "_bulk_served", 0)),
                    "queue_wait_ms": {name: round(self._queue_wait_total[name] * 1000 / max(1, self._queue_wait_count[name]), 2) for name in ("high", "bulk")},
                    "execution_ms": {name: round(self._execution_total[name] * 1000 / max(1, self._queue_wait_count[name]), 2) for name in ("high", "bulk")}}
        except Exception:
            return {"high": 0, "bulk": 0, "bulk_dropped": 0}

    def _take_next(self) -> tuple[dict[str, Any], queue.Queue] | None:
        # High first, always. If high has items, bulk waits.
        try:
            return (self._mt5_queue.get_nowait(), self._mt5_queue)
        except queue.Empty:
            pass
        try:
            return (self._mt5_bulk_queue.get(timeout=0.1), self._mt5_bulk_queue)
        except queue.Empty:
            pass
        try:
            # Idle: block briefly on high so the thread sleeps instead of spinning.
            return (self._mt5_queue.get(timeout=0.5), self._mt5_queue)
        except queue.Empty:
            return None
        except Exception:
            return None

    def _mt5_owner_loop(self) -> None:
        """Execute native MT5 calls on one stable thread context (dual queue).

        Bulletproof: malformed/poison items can never kill the owner thread.
        A dead owner used to wedge the whole worker silently (poll timeouts
        with no snapshot while the process looked alive).
        """
        while True:
            try:
                if self._mt5_owner_stop.is_set():
                    break
            except Exception:
                break
            try:
                taken = self._take_next()
            except Exception:
                logger.debug("Owner take failed", exc_info=True)
                continue
            if taken is None:
                continue
            try:
                item, source = taken
            except Exception:
                continue
            if not isinstance(item, dict):
                try:
                    source.task_done()
                except Exception:
                    pass
                if source is self._mt5_queue:
                    break
                continue
            try:
                func, args, future = item["func"], item["args"], item["future"]
            except Exception:
                try:
                    source.task_done()
                except Exception:
                    pass
                continue
            try:
                started = None
                try:
                    if not future.set_running_or_notify_cancel():
                        continue
                    lane = "bulk" if item.get("bulk") else "high"
                    self._queue_wait_total[lane] += max(0, time.monotonic() - item.get("queued_at", time.monotonic()))
                    self._queue_wait_count[lane] += 1
                    started = time.monotonic()
                    future.set_result(func(*args))
                    if item.get("bulk"):
                        self._bulk_served += 1
                except Exception as exc:
                    try:
                        if not future.cancelled():
                            future.set_exception(exc)
                    except Exception:
                        pass
                finally:
                    if started is not None:
                        self._execution_total[lane] += max(0, time.monotonic() - started)
            finally:
                try:
                    source.task_done()
                except Exception:
                    pass

    def _run_with_timeout(self, func: Callable, *args, timeout: float = MT5_TIMEOUT_SECONDS, priority: str = "high") -> Any:
        """Queue one MT5 call and fail closed if the owner does not answer.

        On timeout raises TimeoutError so callers can distinguish it from a
        legitimate ``None`` (e.g. ``account_info() is None`` means no account).
        Callers that historically treated timeout as ``None`` should catch it.
        """
        from services.circuit_breaker import get_mt5_circuit_breaker
        cb = get_mt5_circuit_breaker()
        if not cb.is_available():
            logger.warning("MT5 circuit OPEN — failing fast for %s", getattr(func, "__name__", repr(func)))
            raise TimeoutError(f"MT5 circuit open for {getattr(func, '__name__', repr(func))}")
        future: Future | None = None
        try:
            with self._mt5_call_lock:
                if not hasattr(self, "_mt5_queue"):
                    # Compatibility for lightweight object-based test doubles.
                    result = func(*args)
                    cb.record_success()
                    return result
                self._ensure_mt5_owner()
                future = Future()
                is_bulk = str(priority or "high").lower() == "bulk"
                item = {"func": func, "args": args, "future": future, "bulk": is_bulk, "queued_at": time.monotonic()}
                if is_bulk:
                    # Shed load: never let bulk pile up behind safety. Cap 50.
                    if self._mt5_bulk_queue.qsize() >= 50:
                        try:
                            dropped = self._mt5_bulk_queue.get_nowait()
                            old_future = dropped.get("future")
                            if old_future is not None and not old_future.done():
                                old_future.cancel()
                            self._mt5_bulk_queue.task_done()
                            self._bulk_dropped += 1
                        except queue.Empty:
                            pass
                    self._mt5_bulk_queue.put(item)
                else:
                    self._mt5_queue.put(item)
            result = future.result(timeout=timeout)
            cb.record_success()
            return result
        except FutureTimeoutError as exc:
            try:
                if future is not None:
                    future.cancel()
            except Exception:
                pass
            cb.record_failure()
            logger.warning("MT5 call to %s timed out after %.1fs", getattr(func, "__name__", repr(func)), timeout)
            raise TimeoutError(f"MT5 call {getattr(func, '__name__', repr(func))} timed out after {timeout:.1f}s") from exc
        except TimeoutError:
            raise
        except Exception as exc:
            cb.record_failure()
            logger.error("MT5 call to %s failed: %s", getattr(func, "__name__", repr(func)), exc)
            return None

    
    def initialize(self, path: str = "", login: Optional[int] = None, 
                   password: str = "", server: str = "") -> Tuple[bool, str]:
        """Initialize MT5 connection
        
        Returns:
            tuple: (success: bool, error_message: str)
        """
        self._ensure_mt5_owner()

        def _initialize_task():
            # This entire sequence runs on the MT5 owner thread.
            init_params = {}
            if path:
                init_params['path'] = path
            if login:
                init_params['login'] = login
            if password:
                init_params['password'] = password
            if server:
                init_params['server'] = server
            initialized = mt5.initialize(**init_params) if init_params else mt5.initialize()
            if not initialized:
                return False, f"MT5 initialization failed: {mt5.last_error()}"
            if mt5.account_info() is None:
                error = mt5.last_error()
                mt5.shutdown()
                return False, f"MT5 initialized but cannot get account info: {error}"
            return True, "Connection successful"

        try:
            result = self._run_with_timeout(_initialize_task, timeout=5.0)
        except TimeoutError:
            # Cold terminal: initialize() is retried by get_account_info() on the
            # next poll, so a timeout is a "not yet", not a crash.
            result = None
        if not result:
            self.connected = False
            return False, "MT5 initialization timed out or failed"
        success, message = result
        self.connected = bool(success)
        if success:
            info = self.get_account_info()
            if info:
                logger.info("MT5 connected. Login: %s, Server: %s", info.get("login"), info.get("server"))
        return success, message
    
    def shutdown(self):
        """Shutdown MT5 on the owner thread, then stop that owner."""
        with self._mt5_lifecycle_lock:
            try:
                try:
                    self._run_with_timeout(mt5.shutdown, timeout=MT5_TIMEOUT_SECONDS)
                except TimeoutError:
                    logger.warning("MT5 shutdown timed out — proceeding to close bridge")
            finally:
                self.connected = False
                self._mt5_owner_stop.set()
                if hasattr(self, "_mt5_queue"):
                    self._mt5_queue.put(None)
                logger.info("MT5 connection closed")
    
    def get_account_info(self) -> Optional[Dict[str, Any]]:
        """Get account information with short-lived cache"""
        # PERF: Return cached data if fresh (< 500ms old)
        now = time.time()
        with self._lock:
            if self._account_info_cache and (now - self._account_info_cache_time) < self._cache_ttl:
                return dict(self._account_info_cache)
        
        if not self.connected:
            success, error = self.initialize()
            if not success:
                logger.error(f"Failed to initialize MT5: {error}")
                return None
        
        try:
            # _run_with_timeout raises TimeoutError on timeout (P0-8), so None here
            # genuinely means "no account" — not a hung MT5 call.
            try:
                account_info = self._run_with_timeout(mt5.account_info)
            except TimeoutError as exc:
                logger.warning("get_account_info timed out: %s", exc)
                return None
            
            if account_info is None:
                return None
            
            result = {
                'login': account_info.login,
                'balance': account_info.balance,
                'equity': account_info.equity,
                'margin': account_info.margin,
                'free_margin': account_info.margin_free,
                'margin_level': account_info.margin_level,
                'profit': account_info.profit,
                'credit': account_info.credit,
                # Withdrawable equity excludes the non-withdrawable bonus:
                # equity (MT5) = balance + profit + credit, so the ex-credit
                # base is equity - credit (== balance + profit).
                'withdrawable_equity': float(account_info.equity or 0.0) - float(getattr(account_info, 'credit', 0.0) or 0.0),
                'currency': account_info.currency,
                'server': account_info.server,
                'broker': broker_from_server(account_info.server),
                'account_key': f"{broker_from_server(account_info.server)}:{account_info.login}:{account_info.server}",
                'leverage': account_info.leverage,
                'name': account_info.name,
            }
            
            # Cache the result
            with self._lock:
                self._account_info_cache = result
                self._account_info_cache_time = now
            
            return result
        except Exception as e:
            logger.error(f"Error getting account info: {e}")
            return None
    
    def get_server_utc_offset_hours(self, symbol: Optional[str] = None) -> Optional[float]:
        """Derive the MT5 server clock offset from UTC using a live tick.

        ``tick.time`` is server time encoded as a UTC epoch, so the difference to
        the real UTC clock is the broker offset (rounded to the half hour). The
        result is cached for an hour; None when no tick is available.
        """
        now = time.time()
        cached = getattr(self, "_server_offset_cache", None)
        if cached and now - cached[1] < 3600:
            return cached[0]
        if not self.connected:
            return None
        try:
            def _task():
                candidates = []
                if symbol:
                    candidates.append(symbol)
                positions = mt5.positions_get() or ()
                candidates.extend(getattr(p, "symbol", "") for p in positions)
                candidates.extend(["EURUSD", "XAUUSD", "GOLD", "US30", "BTCUSD"])
                for name in candidates:
                    if not name:
                        continue
                    tick = mt5.symbol_info_tick(name)
                    if tick and getattr(tick, "time", 0):
                        return float(tick.time)
                return None

            tick_time = self._run_with_timeout(_task)
            if tick_time is None:
                return None
            # A closed market leaves the last tick hours behind the clock, which
            # would masquerade as a huge negative offset. The tick is therefore
            # only trusted as a DST corrector: it must land within 1.5h of the
            # configured offset; otherwise the configured value stands.
            from config import MT5_SERVER_UTC_OFFSET_HOURS
            delta_hours = (tick_time - now) / 3600.0
            offset = round(delta_hours * 2) / 2.0
            if abs(offset - float(MT5_SERVER_UTC_OFFSET_HOURS)) > 1.5:
                return None
            self._server_offset_cache = (offset, now)
            return offset
        except Exception as e:  # noqa: BLE001
            logger.debug(f"Server offset unavailable: {e}")
            return None

    def get_server_time_utc(self) -> Optional[datetime]:
        """Broker's current time as an aware UTC datetime, from live ticks.

        The local machine clock can drift from the broker (observed: several
        hours of drift), so TP/SL freshness gating must be anchored to the
        broker clock, not the local wall clock.

        Returns an aware UTC datetime, or ``None`` when no consistent tick
        is available (offline, illiquid market, etc.).
        """
        if not self.connected:
            return None
        try:
            def _task():
                stamps = []
                for name in ("XAUUSD", "EURUSD", "GBPUSD", "US30", "BTCUSD"):
                    tick = mt5.symbol_info_tick(name)
                    if tick and getattr(tick, "time", 0):
                        stamps.append(float(tick.time))
                return stamps
            ticks = self._run_with_timeout(_task, timeout=5.0)
            if not ticks:
                return None
            # Use the freshest tick; require at least 2 symbols to agree
            # within 30 seconds so a single closed market doesn't skew the result.
            sorted_stamps = sorted(reversed(ticks))
            if len(sorted_stamps) >= 2 and (sorted_stamps[0] - sorted_stamps[1]) <= 30:
                server_now = datetime.fromtimestamp(sorted_stamps[0], tz=timezone.utc)
                # Sanity: must be within 12 hours of the local wall clock
                # (protects against absurdly stale ticks).
                if abs((server_now - datetime.now(timezone.utc)).total_seconds()) <= 12 * 3600:
                    return server_now
            return None
        except Exception as e:  # noqa: BLE001 - logged, never crashes the worker
            logger.debug(f"Server time unavailable: {e}")
            return None

    def get_positions(
        self,
        symbol: Optional[str] = None,
        force_refresh: bool = False,
    ) -> pd.DataFrame:
        """Get open positions, optionally filtered by symbol.

        The unfiltered result is shared briefly between operational monitors so
        concurrent safety/notification cycles do not issue duplicate MT5 calls.
        """
        now = time.time()
        if symbol is None and not force_refresh:
            with self._lock:
                if self._positions_cache is not None:
                    if now - self._positions_cache_time < self._positions_cache_ttl:
                        self._mark_positions_snapshot(True)
                        return self._positions_cache.copy()

        if not self.connected:
            success, _ = self.initialize()
            if not success:
                with self._lock:
                    self._mark_positions_snapshot(False)
                logger.warning("MT5 not connected, cannot get positions")
                return pd.DataFrame()
        
        try:
            # First check total positions count logic
            # Define inner task to run in thread
            def _get_positions_task():
                # positions_get() is the authoritative list. Avoid the old
                # symbols_get() + per-symbol scan on the normal hot path.
                positions = (
                    mt5.positions_get(symbol=symbol)
                    if symbol
                    else mt5.positions_get()
                )
                return positions

            # Execute with timeout — TimeoutError is distinct from "no positions"
            try:
                result = self._run_with_timeout(_get_positions_task, timeout=3.0)
            except TimeoutError:
                self._mark_positions_snapshot(False)
                logger.warning("get_positions timed out — treating as invalid snapshot, not flat")
                return pd.DataFrame()
            
            if result is None:
                self._mark_positions_snapshot(False)
                return pd.DataFrame()
                
            positions = result
            
            # None means MT5 failed to return a snapshot; do not run an
            # expensive symbol scan here. The next cycle will retry.
            if positions is None:
                # MT5 returned no snapshot. Keep this distinct from a valid
                # empty positions list so safety never disables protection on
                # a transient bridge failure.
                self._mark_positions_snapshot(False)
                return pd.DataFrame()
            
            if len(positions) == 0:
                empty = pd.DataFrame()
                self._mark_positions_snapshot(True)
                if symbol is None:
                    with self._lock:
                        self._positions_cache = empty
                        self._positions_cache_time = time.time()
                return empty
            
            # Convert to DataFrame
            positions_dict = []
            cache: dict = {}
            account = mt5.account_info()
            for pos in positions:
                # Read symbol economics in the same MT5 owner thread as the
                # position snapshot. The TP calculator must use the broker's
                # real tick values, not a generic pip assumption.
                symbol_info = mt5.symbol_info(pos.symbol)
                if symbol_info is not None:
                    tick_size = getattr(symbol_info, 'trade_tick_size', None)
                    tick_value = getattr(symbol_info, 'trade_tick_value', None)
                    tick_value_profit = getattr(symbol_info, 'trade_tick_value_profit', None)
                    tick_value_loss = getattr(symbol_info, 'trade_tick_value_loss', None)
                    digits = getattr(symbol_info, 'digits', None)
                else:
                    tick_size = tick_value = tick_value_profit = tick_value_loss = digits = None
                if pos.type == mt5.ORDER_TYPE_BUY:
                    position_type = 'Buy'
                elif pos.type == mt5.ORDER_TYPE_SELL:
                    position_type = 'Sell'
                else:
                    position_type = 'Sell'  # Default fallback
                
                positions_dict.append({
                    'ticket': pos.ticket,
                    'position_id': getattr(pos, 'identifier', pos.ticket),
                    'symbol': pos.symbol,
                    'type': position_type,
                    'volume': pos.volume,
                    'price_open': pos.price_open,
                    'price_current': pos.price_current,
                    'profit': pos.profit,
                    'swap': pos.swap,
                    'tick_size': tick_size,
                    'tick_value': tick_value,
                    'tick_value_profit': tick_value_profit,
                    'tick_value_loss': tick_value_loss,
                    'digits': digits,
                    # Defaults keep every row's keys homogeneous: without them
                    # pandas fills the missing sensitivity columns with NaN
                    # (same-currency rows return {}), which later breaks strict
                    # JSON serialization of snapshot positions (API 500).
                    'account_sensitivity_required': None,
                    'account_sensitivity_profit': None,
                    'account_sensitivity_loss': None,
                    **_account_currency_sensitivity(pos, symbol_info, cache=cache, account=account),
                    'comment': pos.comment,
                    'sl': getattr(pos, 'sl', None),
                    'tp': getattr(pos, 'tp', None),
                    # MT5 timestamps are already in server time (not UTC!)
                    'time': datetime.fromtimestamp(pos.time),
                    'time_update': datetime.fromtimestamp(pos.time_update) if getattr(pos, 'time_update', None) else None,
                    'magic': pos.magic,
                })
            
            result_df = pd.DataFrame(positions_dict)
            self._mark_positions_snapshot(True)
            if symbol is None:
                with self._lock:
                    self._positions_cache = result_df
                    self._positions_cache_time = time.time()
            return result_df
        except Exception as e:
            self._mark_positions_snapshot(False)
            logger.error(f"Error getting positions: {e}")
            return pd.DataFrame()

    def _mark_positions_snapshot(self, valid: bool) -> None:
        """Record the validity of the positions read made by THIS thread.

        The flag gates fail-closed decisions ("never treat a failed read as a
        flat account"), so it must describe the frame the caller is holding.
        Keeping it per thread stops one thread's successful read from
        validating another thread's failed one.
        """
        tls = getattr(self, "_positions_valid_tls", None)
        if tls is None:
            # Lightweight/test doubles may skip __init__.
            tls = threading.local()
            self._positions_valid_tls = tls
        tls.valid = bool(valid)
        self._last_positions_snapshot_valid = bool(valid)

    @property
    def last_positions_snapshot_valid(self) -> bool:
        """Whether the most recent unfiltered positions read by THIS thread was valid."""
        tls = getattr(self, "_positions_valid_tls", None)
        return bool(getattr(tls, "valid", False))
    
    def _invalidate_account_cache(self) -> None:
        """Invalidate account data after a trade command."""
        with self._lock:
            self._account_info_cache = None
            self._account_info_cache_time = 0.0

    def _invalidate_positions_cache(self) -> None:
        """Invalidate the short-lived position snapshot after a trade command."""
        with self._lock:
            self._positions_cache = None
            self._positions_cache_time = 0.0
        with self._lock:
            self._mark_positions_snapshot(False)

    def _confirm_tickets_closed(self, tickets: List[int], timeout: float = 3.0) -> bool:
        """Confirm tickets disappeared using only valid snapshots.

        MT5 may publish the post-trade position state slightly after
        ``order_send`` returns. Poll briefly, but never interpret an invalid
        snapshot as confirmation.
        """
        wanted = {int(ticket) for ticket in tickets}
        deadline = time.monotonic() + timeout
        while True:
            positions = self.get_positions(force_refresh=True)
            if self.last_positions_snapshot_valid:
                remaining = set()
                if not positions.empty and 'ticket' in positions.columns:
                    remaining = {int(item) for item in positions['ticket'].tolist()}
                if not wanted.intersection(remaining):
                    return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.1)

    def _confirm_no_positions(self, timeout: float = 3.0) -> bool:
        """Confirm the entire account is flat after a close-all operation."""
        deadline = time.monotonic() + timeout
        while True:
            positions = self.get_positions(force_refresh=True)
            if self.last_positions_snapshot_valid and positions.empty:
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.1)

    def _confirm_symbol_closed(self, symbol: str, timeout: float = 3.0) -> bool:
        """Confirm no position remains for the requested symbol."""
        deadline = time.monotonic() + timeout
        while True:
            positions = self.get_positions(force_refresh=True)
            if self.last_positions_snapshot_valid:
                if positions.empty or 'symbol' not in positions.columns or not (positions['symbol'] == symbol).any():
                    return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.1)

    def _send_close_order(self, ticket: int) -> bool:
        """Submit one close order; does not claim that the position is gone."""
        def _close_task() -> bool:
            try:
                position = mt5.positions_get(ticket=ticket)
                if position is None or len(position) == 0:
                    logger.error(f"Position {ticket} not found")
                    return False

                pos = position[0]
                request = {
                    "action": mt5.TRADE_ACTION_DEAL,
                    "symbol": pos.symbol,
                    "volume": pos.volume,
                    "type": mt5.ORDER_TYPE_SELL if pos.type == mt5.ORDER_TYPE_BUY else mt5.ORDER_TYPE_BUY,
                    "position": ticket,
                    "deviation": 20,
                    "magic": pos.magic,
                    "comment": "Close position",
                    "type_time": mt5.ORDER_TIME_GTC,
                    "type_filling": mt5.ORDER_FILLING_IOC,
                }
                result = mt5.order_send(request)
                if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
                    logger.error(f"Failed to close position {ticket}: {getattr(result, 'retcode', None)} - {getattr(result, 'comment', '')}")
                    return False
                self._invalidate_positions_cache()
                self._invalidate_account_cache()
                logger.info(f"Close order accepted for position {ticket}")
                return True
            except Exception as e:
                logger.error(f"Error closing position {ticket}: {e}")
                return False

        return bool(self._run_with_timeout(_close_task, timeout=3.0))

    def close_position(self, ticket: int) -> bool:
        """Close a single position and confirm it disappeared from MT5."""
        if type(ticket) is not int:
            logger.error("Invalid position ticket type: %r", ticket)
            return False
        if ticket <= 0:
            logger.error("Position ticket must be positive: %r", ticket)
            return False
        if not self.connected:
            success, _ = self.initialize()
            if not success:
                return False

        submitted = self._send_close_order(ticket)
        if not submitted:
            return False
        # order_send(DONE) means the request was accepted, not that the
        # position is absent from the authoritative account snapshot.
        return self._confirm_tickets_closed([ticket])
    
    def close_all_positions(self) -> Dict[str, Any]:
        """Close all positions as one serialized MT5 operation."""
        with self._mt5_call_lock:
            return self._close_all_positions_serialized()

    def _close_all_positions_serialized(self) -> Dict[str, Any]:
        results = {'success': True, 'closed': 0, 'failed': 0, 'errors': []}
        
        # Use one authoritative, forced snapshot. Do not fall back to direct
        # native calls: a failed read must never be confused with no positions.
        positions_df = self.get_positions(force_refresh=True)
        
        if positions_df.empty:
            if not self.last_positions_snapshot_valid:
                results['success'] = False
                results['errors'].append("Unable to retrieve position list - cannot close positions safely")
            return results

        tickets = [int(ticket) for ticket in positions_df['ticket'].tolist()]
        logger.info(f"Closing {len(tickets)} positions via get_positions()")
        accepted = []
        for ticket in tickets:
            if self._send_close_order(ticket):
                accepted.append(ticket)
            else:
                results['failed'] += 1
                results['errors'].append(f"Failed to submit close order for position {ticket}")
                results['success'] = False
        if accepted and self._confirm_no_positions():
            results['closed'] += len(accepted)
            results['confirmed'] = True
        elif accepted:
            results['failed'] += len(accepted)
            results['errors'].append("Close orders were accepted but a valid empty account snapshot was not confirmed")
            results['success'] = False
            results['confirmed'] = False
        return results
    
    def close_positions_by_symbol(self, symbol: str) -> Dict[str, Any]:
        """Close all positions for a specific symbol as one serialized operation."""
        symbol = str(symbol or '').strip()
        if not symbol or len(symbol) > 64 or any(character.isspace() for character in symbol):
            return {'success': False, 'closed': 0, 'failed': 0, 'errors': ['A valid symbol is required']}
        with self._mt5_call_lock:
            return self._close_positions_by_symbol_serialized(symbol)

    def _close_positions_by_symbol_serialized(self, symbol: str) -> Dict[str, Any]:
        positions_df = self.get_positions(symbol=symbol)
        
        if positions_df.empty:
            if not self.last_positions_snapshot_valid:
                return {'success': False, 'closed': 0, 'failed': 0, 'errors': ['Unable to retrieve position list safely']}
            return {'success': True, 'closed': 0, 'failed': 0, 'errors': []}
        
        results = {'success': True, 'closed': 0, 'failed': 0, 'errors': []}
        tickets = [int(ticket) for ticket in positions_df['ticket'].tolist()]
        accepted = [ticket for ticket in tickets if self._send_close_order(ticket)]
        failed = [ticket for ticket in tickets if ticket not in accepted]
        for ticket in failed:
            results['failed'] += 1
            results['errors'].append(f"Failed to submit close order for position {ticket}")
        if failed:
            results['success'] = False
        if accepted and self._confirm_symbol_closed(symbol):
            results['closed'] += len(accepted)
            results['confirmed'] = True
        elif accepted:
            results['failed'] += len(accepted)
            results['errors'].append("Close orders were accepted but a valid post-close symbol snapshot was not confirmed")
            results['success'] = False
            results['confirmed'] = False
        return results
    
    def close_selected_positions(self, tickets: List[int]) -> Dict[str, Any]:
        """Close multiple selected positions as one serialized operation."""
        with self._mt5_call_lock:
            return self._close_selected_positions_serialized(tickets)

    def _close_selected_positions_serialized(self, tickets: List[int]) -> Dict[str, Any]:
        """Close only tickets present in one fresh, valid position snapshot.

        A ticket supplied by a stale browser/UI must never be treated as an
        authorization to close an arbitrary position. Re-reading the complete
        position set also makes this path fail closed when MT5 is unavailable.
        """
        if not tickets:
            return {'success': True, 'closed': 0, 'failed': 0, 'errors': []}

        if any(type(ticket) is not int for ticket in tickets):
            return {'success': False, 'closed': 0, 'failed': len(tickets), 'errors': ['All tickets must be integers']}
        normalized = list(tickets)
        if any(ticket <= 0 for ticket in normalized):
            return {'success': False, 'closed': 0, 'failed': len(normalized), 'errors': ['All tickets must be positive integers']}
        if len(set(normalized)) != len(normalized):
            return {'success': False, 'closed': 0, 'failed': len(normalized), 'errors': ['Duplicate tickets are not allowed']}

        positions_df = self.get_positions(force_refresh=True)
        if not self.last_positions_snapshot_valid:
            return {
                'success': False,
                'closed': 0,
                'failed': len(normalized),
                'errors': ['Unable to retrieve a valid position snapshot; no positions were closed'],
            }
        available = set()
        if not positions_df.empty and 'ticket' in positions_df.columns:
            available = {int(ticket) for ticket in positions_df['ticket'].tolist()}
        unknown = [ticket for ticket in normalized if ticket not in available]
        if unknown:
            return {
                'success': False,
                'closed': 0,
                'failed': len(unknown),
                'errors': [f'Position ticket not present in the latest snapshot: {ticket}' for ticket in unknown],
            }

        results = {'success': True, 'closed': 0, 'failed': 0, 'errors': []}
        accepted = [ticket for ticket in normalized if self._send_close_order(ticket)]
        failed = [ticket for ticket in normalized if ticket not in accepted]
        for ticket in failed:
            results['failed'] += 1
            results['errors'].append(f"Failed to submit close order for position {ticket}")
        if failed:
            results['success'] = False
        if accepted and self._confirm_tickets_closed(accepted):
            results['closed'] += len(accepted)
            results['confirmed'] = True
        elif accepted:
            results['failed'] += len(accepted)
            results['errors'].append("Close orders were accepted but a valid post-close snapshot was not confirmed")
            results['success'] = False
            results['confirmed'] = False
        return results
    
    def get_global_profit(self) -> float:
        """Calculate total profit from all open positions"""
        account_info = self.get_account_info()
        if account_info:
            return account_info.get('profit', 0.0)
        return 0.0

    def install_aggregate_take_profit(self, target_profit: float, tickets: Optional[list[int]] = None) -> dict:
        """Install a broker-side TP for every open position in scope.

        The account target is converted into one price per position by the
        same live-sensitivity calculator exposed by the dashboard.  The MT5
        server then owns the primary exit; the worker remains responsible for
        reconciliation when positions or the target change. ``tickets`` is the
        current ticket set of the scoped assets (recomputed on every install),
        so positions opened later in a scoped asset are touched too — assets
        that appeared after the arm never receive an automated TP.
        """
        def install():
            from services.tp_calculator import calculate_aggregate_take_profit

            positions = mt5.positions_get()
            if positions is None:
                return {'success': False, 'installed': 0, 'errors': ['position_snapshot_unavailable']}
            if not positions:
                return {'success': True, 'installed': 0, 'confirmed': True, 'positions': []}
            if tickets is not None:
                wanted = {int(t) for t in tickets}
                positions = [p for p in positions if int(p.ticket) in wanted]
                if not positions:
                    # Scope positions are gone (closed elsewhere): nothing to do.
                    return {'success': True, 'installed': 0, 'confirmed': True, 'positions': []}

            rows = []
            cache: dict = {}
            account = mt5.account_info()
            for pos in positions:
                info = mt5.symbol_info(pos.symbol)
                if info is None:
                    rows.append({'ticket': int(pos.ticket), 'symbol': pos.symbol, 'type': 'Buy' if pos.type == mt5.ORDER_TYPE_BUY else 'Sell',
                                 'volume': pos.volume, 'price_open': pos.price_open, 'price_current': pos.price_current,
                                 'profit': pos.profit, 'swap': getattr(pos, 'swap', 0.0)})
                    continue
                rows.append({'ticket': int(pos.ticket), 'symbol': pos.symbol,
                             'type': 'Buy' if pos.type == mt5.ORDER_TYPE_BUY else 'Sell',
                             'volume': pos.volume, 'price_open': pos.price_open,
                             'price_current': pos.price_current, 'profit': pos.profit,
                             'swap': getattr(pos, 'swap', 0.0),
                             'tick_size': getattr(info, 'trade_tick_size', None),
                             'tick_value': getattr(info, 'trade_tick_value', None),
                             'tick_value_profit': getattr(info, 'trade_tick_value_profit', None),
                             'tick_value_loss': getattr(info, 'trade_tick_value_loss', None),
                             'digits': getattr(info, 'digits', None),
                             **_account_currency_sensitivity(pos, info, cache=cache, account=account)})

            calculation = calculate_aggregate_take_profit(rows, target_profit)
            if not calculation.get('valid'):
                return {'success': False, 'installed': 0, 'calculation': calculation,
                        'errors': calculation.get('warnings') or ['aggregate_tp_calculation_invalid']}
            if calculation.get('remaining_profit', 0) <= 0:
                return {'success': False, 'installed': 0, 'calculation': calculation,
                        'errors': ['target_already_reached_before_tp_installation']}

            by_ticket = {int(row['ticket']): row for row in calculation['positions'] if row.get('valid')}
            errors, changed = [], []
            for pos in positions:
                row = by_ticket.get(int(pos.ticket))
                if row is None:
                    errors.append(f'{pos.ticket}: no_valid_tp_calculation')
                    continue
                tp_price = float(row['recommended_tp'])
                # Defense in depth: refuse to send a nonsensical TP to MT5 even
                # if the calculator somehow produced one (negative price, wrong
                # side of the market for the position direction).
                is_buy = pos.type == mt5.ORDER_TYPE_BUY
                if tp_price <= 0:
                    errors.append(f'{pos.ticket}: tp_price_not_positive({tp_price})')
                    continue
                if is_buy and tp_price <= pos.price_current:
                    errors.append(f'{pos.ticket}: buy_tp_below_current({tp_price} <= {pos.price_current})')
                    continue
                if not is_buy and tp_price >= pos.price_current:
                    errors.append(f'{pos.ticket}: sell_tp_above_current({tp_price} >= {pos.price_current})')
                    continue
                request = {'action': mt5.TRADE_ACTION_SLTP, 'symbol': pos.symbol,
                           'position': int(pos.ticket), 'sl': float(getattr(pos, 'sl', 0.0) or 0.0),
                           'tp': tp_price}
                current_tp = float(getattr(pos, 'tp', 0.0) or 0.0)
                if current_tp and abs(current_tp - request['tp']) <= _tp_tolerance(row['tick_size'], request['tp']):
                    continue
                checked = mt5.order_check(request)
                if checked is None or getattr(checked, 'retcode', None) != 0:
                    errors.append(f'{pos.ticket}: sltp_order_check_rejected')
                    continue
                result = mt5.order_send(request)
                if result is None or getattr(result, 'retcode', None) != mt5.TRADE_RETCODE_DONE:
                    errors.append(f'{pos.ticket}: sltp_order_rejected')
                    continue
                changed.append({'ticket': int(pos.ticket), 'tp': request['tp']})

            after = mt5.positions_get() or ()
            after_by_ticket = {int(pos.ticket): float(getattr(pos, 'tp', 0.0) or 0.0) for pos in after}
            missing = [ticket for ticket, row in by_ticket.items()
                       if ticket not in after_by_ticket or abs(after_by_ticket[ticket] - float(row['recommended_tp'])) > _tp_tolerance(row['tick_size'], float(row['recommended_tp']))]
            confirmed = not errors and not missing
            return {'success': confirmed, 'confirmed': confirmed, 'installed': len(changed),
                    'changed': changed, 'missing': missing, 'calculation': calculation,
                    'errors': errors}

        result = self.run_serialized(install, timeout=10.0)
        return result or {'success': False, 'confirmed': False, 'installed': 0,
                          'errors': ['native_tp_installation_timeout']}

    def remove_aggregate_take_profit(self) -> dict:
        """Clear the broker-side TP of every open position (disarm cleanup).

        Only the TP field is touched; stop-loss values are preserved so a
        manual SL never disappears with the automation's TP.
        """
        def remove():
            positions = mt5.positions_get()
            if positions is None:
                return {'success': False, 'removed': 0, 'errors': ['position_snapshot_unavailable']}
            changed, errors = [], []
            for pos in positions:
                current_tp = float(getattr(pos, 'tp', 0.0) or 0.0)
                if current_tp == 0.0:
                    continue                       # nothing to clear
                request = {'action': mt5.TRADE_ACTION_SLTP, 'symbol': pos.symbol,
                           'position': int(pos.ticket), 'sl': float(getattr(pos, 'sl', 0.0) or 0.0), 'tp': 0.0}
                result = mt5.order_send(request)
                if result is None or getattr(result, 'retcode', None) != mt5.TRADE_RETCODE_DONE:
                    errors.append(f'{pos.ticket}: tp_clear_rejected')
                    continue
                changed.append(int(pos.ticket))
            return {'success': not errors, 'removed': len(changed), 'changed': changed, 'errors': errors}

        result = self.run_serialized(remove, timeout=10.0)
        return result or {'success': False, 'removed': 0, 'errors': ['native_tp_removal_timeout']}

    def get_automation_sample(self):
        """Read identity, account and ticket set in one owner-thread operation."""
        def sample():
            first = mt5.account_info()
            positions = mt5.positions_get()
            last = mt5.account_info()
            if first is None or positions is None or last is None:
                return None
            if (first.login, first.server) != (last.login, last.server):
                return None
            equity = float(last.equity)
            credit = float(getattr(last, 'credit', 0.0) or 0.0)
            return {'login': int(last.login), 'server': last.server,
                    'profit': float(last.profit), 'equity': equity,
                    'balance': float(getattr(last, 'balance', 0.0) or 0.0), 'credit': credit,
                    # Withdrawable base (ex-credit) used by every percentage
                    # and Equity Seeker calculation; gross equity is kept
                    # only for audit/display.
                    'withdrawable_equity': equity - credit,
                    'tickets': [int(p.ticket) for p in positions],
                    # Symbol per ticket lets the TP scope follow the ASSET
                    # instead of a ticket list frozen at arm time.
                    'positions': [{'ticket': int(p.ticket), 'symbol': str(p.symbol)} for p in positions],
                    'positions_count': len(positions), 'observed_at': time.time()}
        return self.run_serialized(sample, timeout=2.0)

    def execute_automation_close(self, intent):
        """One-shot close of the captured tickets, with broker reconciliation.

        This operation never retries order_send, including unknown/partial
        outcomes. It never expands the scope to positions opened after trigger.
        """
        def execute():
            from services.automation_domain import validate_sample
            sample = self.get_automation_sample_inline()
            if sample is None or validate_sample(sample) != intent['account_key']:
                raise RuntimeError('account_changed_before_execution')
            wanted = set(intent['tickets'])
            if not wanted or not wanted.issubset(set(sample['tickets'])):
                raise RuntimeError('position_set_changed_before_execution')
            errors, receipts = [], []
            for ticket in intent['tickets']:
                account = mt5.account_info()
                if account is None or f'{account.server}:{account.login}' != intent['account_key']:
                    errors.append('account_changed_during_execution')
                    break
                positions = mt5.positions_get(ticket=ticket)
                if positions is None:
                    errors.append(f'{ticket}: position read failed')
                    break
                if not positions: continue
                pos = positions[0]
                info, tick = mt5.symbol_info(pos.symbol), mt5.symbol_info_tick(pos.symbol)
                if info is None or tick is None:
                    errors.append(f'{ticket}: quote unavailable')
                    break
                price = tick.bid if pos.type == mt5.ORDER_TYPE_BUY else tick.ask
                import math
                if not math.isfinite(price) or price <= 0 or not 0 <= time.time() - tick.time <= 10:
                    errors.append(f'{ticket}: quote stale or invalid')
                    break
                # Filling mode is a bitmask on symbol_info, not an order enum.
                if info.filling_mode & 2:
                    filling = mt5.ORDER_FILLING_IOC
                elif info.filling_mode & 1:
                    filling = mt5.ORDER_FILLING_FOK
                elif info.trade_exemode != mt5.SYMBOL_TRADE_EXECUTION_MARKET:
                    filling = mt5.ORDER_FILLING_RETURN
                else:
                    errors.append(f'{ticket}: no supported filling policy')
                    break
                request = {'action': mt5.TRADE_ACTION_DEAL, 'symbol': pos.symbol,
                           'position': ticket, 'volume': pos.volume,
                           'type': mt5.ORDER_TYPE_SELL if pos.type == mt5.ORDER_TYPE_BUY else mt5.ORDER_TYPE_BUY,
                           'price': price, 'deviation': 20, 'magic': pos.magic,
                           'comment': 'protect-' + intent['attempt_id'][:16],
                           'type_time': mt5.ORDER_TIME_GTC, 'type_filling': filling}
                checked = mt5.order_check(request)
                if checked is None or checked.retcode != 0:
                    errors.append(f'{ticket}: order_check rejected')
                    break
                result = mt5.order_send(request)
                receipts.append({'ticket': ticket, 'retcode': getattr(result, 'retcode', None),
                                 'deal': getattr(result, 'deal', None)})
                if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
                    errors.append(f'{ticket}: close partial, rejected or unknown')
                    break
            after = self.get_automation_sample_inline()
            valid = after is not None and validate_sample(after) == intent['account_key']
            remaining = sorted(wanted.intersection(after['tickets'])) if valid else None
            self._invalidate_account_cache()
            self._invalidate_positions_cache()
            confirmed = valid and remaining == [] and not errors
            return {'success': confirmed, 'confirmed': confirmed, 'remaining_tickets': remaining,
                    'receipts': receipts, 'errors': errors}
        result = self.run_serialized(execute, timeout=10.0)
        if result is None:
            return {'success': False, 'confirmed': False, 'remaining_tickets': None,
                    'errors': ['execution_outcome_unknown; do not retry automatically']}
        return result

    @staticmethod
    def get_automation_sample_inline():
        account = mt5.account_info()
        positions = mt5.positions_get()
        verified = mt5.account_info()
        if account is None or positions is None or verified is None or (account.login, account.server) != (verified.login, verified.server):
            return None
        equity = float(verified.equity)
        credit = float(getattr(verified, 'credit', 0.0) or 0.0)
        return {'login': int(verified.login), 'server': verified.server,
                'profit': float(verified.profit), 'equity': equity,
                'balance': float(getattr(verified, 'balance', 0.0) or 0.0), 'credit': credit,
                'withdrawable_equity': equity - credit,
                'tickets': [int(p.ticket) for p in positions],
                'positions': [{'ticket': int(p.ticket), 'symbol': str(p.symbol)} for p in positions],
                'positions_count': len(positions),
                'observed_at': time.time()}


