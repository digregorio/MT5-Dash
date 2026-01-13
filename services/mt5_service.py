"""MetaTrader 5 Service - Connection and basic operations"""
import MetaTrader5 as mt5
import pandas as pd
from typing import Optional, List, Dict, Any, Tuple
from datetime import datetime
import logging
import time

import logging
import time
import threading
import concurrent.futures
from typing import Optional, List, Dict, Any, Tuple, Callable, TypeVar

logger = logging.getLogger(__name__)

MT5_TIMEOUT_SECONDS = 2.0  # Time to wait for MT5 calls before giving up



class MT5Service:
    """Service for interacting with MetaTrader 5 platform"""
    
    def __init__(self):
        self.connected = False
        # PERF: Short-lived cache for account info to reduce MT5 calls
        self._account_info_cache: Optional[Dict[str, Any]] = None
        self._account_info_cache_time: float = 0.0
        self._cache_ttl: float = 0.5  # 500ms cache
        
        # Dedicated thread for MT5 calls to allow timeouts
        self._executor = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="MT5Worker")
        self._lock = threading.RLock()

    def _run_with_timeout(self, func: Callable, *args, timeout: float = MT5_TIMEOUT_SECONDS) -> Any:
        """Run a function with a timeout using the thread pool.
        
        Args:
            func: Function to execute
            *args: Arguments to pass to the function
            timeout: Maximum time to wait in seconds
            
        Returns:
            Result of the function or None if timed out/failed
        """
        try:
            future = self._executor.submit(func, *args)
            return future.result(timeout=timeout)
        except concurrent.futures.TimeoutError:
            logger.warning(f"MT5 call to {func.__name__} timed out after {timeout}s")
            return None
        except Exception as e:
            logger.error(f"MT5 call to {func.__name__} failed: {e}")
            return None

    
    def initialize(self, path: str = "", login: Optional[int] = None, 
                   password: str = "", server: str = "") -> Tuple[bool, str]:
        """Initialize MT5 connection
        
        Returns:
            tuple: (success: bool, error_message: str)
        """
        def _init_task():
            try:
                # Build initialization parameters - only include non-empty values
                init_params = {}
                if path: init_params['path'] = path
                if login: init_params['login'] = login
                if password: init_params['password'] = password
                if server: init_params['server'] = server
                
                if not init_params:
                    if not mt5.initialize():
                        return False, f"MT5 initialization failed: {mt5.last_error()}"
                else:
                    if not mt5.initialize(**init_params):
                        return False, f"MT5 initialization failed: {mt5.last_error()}"
                
                # Verify connection
                if mt5.account_info() is None:
                    mt5.shutdown()
                    return False, f"MT5 initialized but cannot get account info: {mt5.last_error()}"
                
                return True, "Connection successful"
            except Exception as e:
                return False, f"Exception during init: {str(e)}"

        # Run with timeout (init can be slow, give it 5s)
        try:
            result = self._run_with_timeout(_init_task, timeout=5.0)
            if result:
                success, msg = result
                if success:
                    self.connected = True
                    # Log success details outside the thread to verify it returns
                    try:
                        # Quick non-blocking read since we just verified it works
                        info = mt5.account_info()
                        if info:
                            logger.info(f"MT5 connected. Login: {info.login}, Server: {info.server}")
                    except:
                        pass
                return success, msg
            else:
                return False, "MT5 initialization timed out or crashed"
        except Exception as e:
             logger.error(f"Error initializing MT5 wrapper: {e}")
             return False, f"Wrapper error: {str(e)}"
    
    def shutdown(self):
        """Shutdown MT5 connection"""
        try:
            mt5.shutdown()
        except:
            pass
            
        self.connected = False
        
        # Shutdown thread pool
        if self._executor:
            self._executor.shutdown(wait=False)
            
        logger.info("MT5 connection closed")
    
    def get_account_info(self) -> Optional[Dict[str, Any]]:
        """Get account information with short-lived cache"""
        # PERF: Return cached data if fresh (< 500ms old)
        now = time.time()
        if self._account_info_cache and (now - self._account_info_cache_time) < self._cache_ttl:
            return self._account_info_cache
        
        if not self.connected:
            success, error = self.initialize()
            if not success:
                logger.error(f"Failed to initialize MT5: {error}")
                return None
        
        try:
            # Wrap blocking call
            account_info = self._run_with_timeout(mt5.account_info)
            
            if account_info is None:
                # Could be timeout or actual None return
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
                'currency': account_info.currency,
                'server': account_info.server,
                'leverage': account_info.leverage,
                'name': account_info.name,
            }
            
            # Cache the result
            self._account_info_cache = result
            self._account_info_cache_time = now
            
            return result
        except Exception as e:
            logger.error(f"Error getting account info: {e}")
            return None
    
    def get_positions(self, symbol: Optional[str] = None) -> pd.DataFrame:
        """Get open positions, optionally filtered by symbol"""
        if not self.connected:
            success, _ = self.initialize()
            if not success:
                logger.warning("MT5 not connected, cannot get positions")
                return pd.DataFrame()
        
        try:
            # First check total positions count logic
            # Define inner task to run in thread
            def _get_positions_task():
                total_positions = mt5.positions_total()
                
                positions = None
                if symbol:
                    positions = mt5.positions_get(symbol=symbol)
                else:
                    positions = mt5.positions_get()
                    # Fallback logics
                    if (positions is None or len(positions) == 0) and total_positions and total_positions > 0:
                        # Try group wildcard
                        try:
                            positions = mt5.positions_get(group="*")
                        except:
                            pass
                        
                        # Last resort - individual symbols
                        if (positions is None or len(positions) == 0) and total_positions and total_positions > 0:
                             # This is slow, so we definitely want this inside the timeout wrapper
                             try:
                                 orders = mt5.orders_get()
                                 if orders: pass # Just logging in original, skipping here for speed
                                 
                                 symbols = mt5.symbols_get() 
                                 if symbols:
                                     all_positions = []
                                     common_symbols = ['EURUSD', 'GBPUSD', 'USDJPY', 'AUDUSD', 'USDCAD', 'USDCHF', 'NZDUSD']
                                     symbols_to_check = common_symbols.copy()
                                     for sym in symbols[:30]:
                                         if sym.name not in symbols_to_check:
                                             symbols_to_check.append(sym.name)
                                     
                                     for sym_name in symbols_to_check:
                                         try:
                                             sym_positions = mt5.positions_get(symbol=sym_name)
                                             if sym_positions:
                                                 all_positions.extend(sym_positions)
                                         except:
                                             continue
                                     if all_positions:
                                         positions = tuple(all_positions)
                             except:
                                 pass
                
                return total_positions, positions

            # Execute with timeout
            # Give it slightly longer (3s) as positions_get can be slow with many positions
            result = self._run_with_timeout(_get_positions_task, timeout=3.0)
            
            if result is None:
                return pd.DataFrame()
                
            total_positions, positions = result
            
            # Check for errors
            if positions is None:
                # mt5.last_error() needs to be called on same thread... 
                # but since we returned None, we assume error or empty
                return pd.DataFrame()
            
            if len(positions) == 0:
                if total_positions > 0:
                     logger.warning(f"No positions retrieved but total={total_positions}")
                return pd.DataFrame()
            
            # Convert to DataFrame
            positions_dict = []
            for pos in positions:
                # ... same conversion logic ...
                if pos.type == mt5.ORDER_TYPE_BUY:
                    position_type = 'Buy'
                elif pos.type == mt5.ORDER_TYPE_SELL:
                    position_type = 'Sell'
                else:
                    position_type = 'Sell'  # Default fallback
                
                positions_dict.append({
                    'ticket': pos.ticket,
                    'symbol': pos.symbol,
                    'type': position_type,
                    'volume': pos.volume,
                    'price_open': pos.price_open,
                    'price_current': pos.price_current,
                    'profit': pos.profit,
                    'swap': pos.swap,
                    'comment': pos.comment,
                    # MT5 timestamps are already in server time (not UTC!)
                    'time': datetime.fromtimestamp(pos.time),
                    'magic': pos.magic,
                })
            
            return pd.DataFrame(positions_dict)
        except Exception as e:
            logger.error(f"Error getting positions: {e}")
            return pd.DataFrame()
    
    def close_position(self, ticket: int) -> bool:
        """Close a single position by ticket"""
        if not self.connected:
            success, _ = self.initialize()
            if not success:
                return False
        
        try:
            # Get position info
            position = mt5.positions_get(ticket=ticket)
            if position is None or len(position) == 0:
                logger.error(f"Position {ticket} not found")
                return False
            
            pos = position[0]
            
            # Prepare request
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
            
            # Send order
            result = mt5.order_send(request)
            if result.retcode != mt5.TRADE_RETCODE_DONE:
                logger.error(f"Failed to close position {ticket}: {result.retcode} - {result.comment}")
                return False
            
            logger.info(f"Position {ticket} closed successfully")
            return True
        except Exception as e:
            logger.error(f"Error closing position {ticket}: {e}")
            return False
    
    def close_all_positions(self) -> Dict[str, Any]:
        """Close all open positions - uses multiple fallback methods if needed"""
        results = {'success': True, 'closed': 0, 'failed': 0, 'errors': []}
        
        # Try method 1: Use get_positions() (our wrapper)
        positions_df = self.get_positions()
        
        if not positions_df.empty:
            logger.info(f"Closing {len(positions_df)} positions via get_positions()")
            for ticket in positions_df['ticket']:
                if self.close_position(int(ticket)):
                    results['closed'] += 1
                else:
                    results['failed'] += 1
                    results['errors'].append(f"Failed to close position {ticket}")
                    results['success'] = False
            return results
        
        # Method 2: Try direct API call (bypass our wrapper)
        try:
            total_positions = mt5.positions_total()
            if total_positions and total_positions > 0:
                logger.warning(f"get_positions() returned empty but positions_total()={total_positions}. Trying direct API call...")
                positions = mt5.positions_get()
                if positions and len(positions) > 0:
                    logger.info(f"Found {len(positions)} positions via direct positions_get() call")
                    for pos in positions:
                        if self.close_position(int(pos.ticket)):
                            results['closed'] += 1
                        else:
                            results['failed'] += 1
                            results['errors'].append(f"Failed to close position {pos.ticket}")
                            results['success'] = False
                    return results
        except Exception as e:
            logger.error(f"Error in close_all_positions direct API fallback: {e}")
        
        # Method 3: Try querying by symbol (last resort)
        try:
            total_positions = mt5.positions_total()
            if total_positions and total_positions > 0:
                logger.warning("Trying to close positions by querying symbols individually...")
                # Get common symbols
                common_symbols = ['EURUSD', 'GBPUSD', 'USDJPY', 'AUDUSD', 'USDCAD', 'USDCHF', 'NZDUSD', 'EURJPY', 'GBPJPY']
                symbols = mt5.symbols_get()
                if symbols:
                    symbols_to_check = common_symbols + [s.name for s in symbols[:20]]
                    for sym_name in symbols_to_check:
                        try:
                            sym_positions = mt5.positions_get(symbol=sym_name)
                            if sym_positions:
                                for pos in sym_positions:
                                    if self.close_position(int(pos.ticket)):
                                        results['closed'] += 1
                                    else:
                                        results['failed'] += 1
                                        results['errors'].append(f"Failed to close position {pos.ticket} ({sym_name})")
                                        results['success'] = False
                        except:
                            continue
                
                if results['closed'] > 0:
                    logger.info(f"Closed {results['closed']} positions via symbol-by-symbol method")
                    return results
        except Exception as e:
            logger.error(f"Error in close_all_positions symbol-by-symbol fallback: {e}")
        
        # If all methods failed
        if results['closed'] == 0:
            logger.error("Could not close any positions - all methods failed")
            results['errors'].append("Unable to retrieve position list - cannot close positions automatically")
        
        return results
    
    def close_positions_by_symbol(self, symbol: str) -> Dict[str, Any]:
        """Close all positions for a specific symbol"""
        positions_df = self.get_positions(symbol=symbol)
        
        if positions_df.empty:
            return {'success': True, 'closed': 0, 'failed': 0, 'errors': []}
        
        results = {'success': True, 'closed': 0, 'failed': 0, 'errors': []}
        
        for ticket in positions_df['ticket']:
            if self.close_position(int(ticket)):
                results['closed'] += 1
            else:
                results['failed'] += 1
                results['errors'].append(f"Failed to close position {ticket}")
                results['success'] = False
        
        return results
    
    def close_selected_positions(self, tickets: List[int]) -> Dict[str, Any]:
        """Close multiple selected positions"""
        if not tickets:
            return {'success': True, 'closed': 0, 'failed': 0, 'errors': []}
        
        results = {'success': True, 'closed': 0, 'failed': 0, 'errors': []}
        
        for ticket in tickets:
            if self.close_position(ticket):
                results['closed'] += 1
            else:
                results['failed'] += 1
                results['errors'].append(f"Failed to close position {ticket}")
                results['success'] = False
        
        return results
    
    def get_global_profit(self) -> float:
        """Calculate total profit from all open positions"""
        account_info = self.get_account_info()
        if account_info:
            return account_info.get('profit', 0.0)
        return 0.0


