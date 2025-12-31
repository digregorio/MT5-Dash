"""MetaTrader 5 Service - Connection and basic operations"""
import MetaTrader5 as mt5
import pandas as pd
from typing import Optional, List, Dict, Any, Tuple
from datetime import datetime
import logging
import time

logger = logging.getLogger(__name__)


class MT5Service:
    """Service for interacting with MetaTrader 5 platform"""
    
    def __init__(self):
        self.connected = False
        # PERF: Short-lived cache for account info to reduce MT5 calls
        self._account_info_cache: Optional[Dict[str, Any]] = None
        self._account_info_cache_time: float = 0.0
        self._cache_ttl: float = 0.5  # 500ms cache
    
    def initialize(self, path: str = "", login: Optional[int] = None, 
                   password: str = "", server: str = "") -> Tuple[bool, str]:
        """Initialize MT5 connection
        
        Returns:
            tuple: (success: bool, error_message: str)
        """
        try:
            # Build initialization parameters - only include non-empty values
            # If parameters are empty/None, don't pass them to use logged-in account
            init_params = {}
            if path:
                init_params['path'] = path
            if login:
                init_params['login'] = login
            if password:
                init_params['password'] = password
            if server:
                init_params['server'] = server
            
            # If no parameters provided, initialize with default (uses logged-in account)
            if not init_params:
                if not mt5.initialize():
                    error_info = mt5.last_error()
                    error_msg = f"MT5 initialization failed. Error: {error_info}"
                    logger.error(error_msg)
                    return False, error_msg
            else:
                if not mt5.initialize(**init_params):
                    error_info = mt5.last_error()
                    error_msg = f"MT5 initialization failed. Error: {error_info}"
                    logger.error(error_msg)
                    return False, error_msg
            
            # Verify connection by getting account info
            account_info = mt5.account_info()
            if account_info is None:
                error_info = mt5.last_error()
                error_msg = f"MT5 initialized but cannot retrieve account info. Error: {error_info}"
                logger.error(error_msg)
                mt5.shutdown()
                return False, error_msg
            
            self.connected = True
            logger.info(f"MT5 connection initialized successfully. Login: {account_info.login}, Server: {account_info.server}")
            return True, "Connection successful"
        except Exception as e:
            error_msg = f"Error initializing MT5: {str(e)}"
            logger.error(error_msg)
            return False, error_msg
    
    def shutdown(self):
        """Shutdown MT5 connection"""
        mt5.shutdown()
        self.connected = False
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
            account_info = mt5.account_info()
            if account_info is None:
                logger.error(f"Failed to get account info: {mt5.last_error()}")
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
            # First check total positions count
            total_positions = mt5.positions_total()
            # logger.info(f"MT5 positions_total() returned: {total_positions}")
            
            # Try to get positions - try multiple approaches if needed
            positions = None
            
            if symbol:
                # Try with symbol filter first
                positions = mt5.positions_get(symbol=symbol)
                logger.debug(f"Getting positions for symbol: {symbol}, found: {len(positions) if positions else 0}")
            else:
                # Try without any parameters first (should get all positions)
                positions = mt5.positions_get()
                # logger.info(f"positions_get() (no params) returned: {len(positions) if positions else 0} positions")
                
                # If we got None or empty but positions_total() says there are positions, try alternative approaches
                if (positions is None or len(positions) == 0) and total_positions > 0:
                    logger.warning(f"positions_get() returned empty but positions_total() reports {total_positions} positions. Trying alternative methods...")
                    
                    # Try getting positions by looping through group parameter
                    # First, get all available symbols from account
                    try:
                        # Try to get positions using group filter (wildcard)
                        positions = mt5.positions_get(group="*")
                        logger.info(f"positions_get(group='*') returned: {len(positions) if positions else 0} positions")
                    except Exception as e:
                        logger.debug(f"positions_get(group='*') failed: {e}")
                    
                    # If still empty, try to get symbols from account and query each
                    if (positions is None or len(positions) == 0) and total_positions > 0:
                        logger.info("Attempting to retrieve positions by querying account symbols...")
                        try:
                            # Get account symbols - try to get symbols from open positions/orders
                            # First try orders_get to see if positions appear as orders
                            orders = mt5.orders_get()
                            if orders:
                                logger.info(f"Found {len(orders)} orders via orders_get()")
                                # Check if any orders are actually positions
                                for order in orders:
                                    logger.debug(f"Order: ticket={order.ticket}, type={order.type}, symbol={order.symbol}, volume={order.volume_initial}")
                            
                            # Get account symbols from symbols_total
                            symbols_total = mt5.symbols_total()
                            logger.info(f"Total symbols available: {symbols_total}")
                            
                            # Try to get symbols from the market watch or recent positions
                            symbols = mt5.symbols_get()
                            if symbols:
                                all_positions = []
                                # Try first with most common trading symbols
                                common_symbols = ['EURUSD', 'GBPUSD', 'USDJPY', 'AUDUSD', 'USDCAD', 'USDCHF', 'NZDUSD']
                                
                                # Add common symbols to search list
                                symbols_to_check = common_symbols.copy()
                                # Also add first 30 symbols from available list
                                for sym in symbols[:30]:
                                    if sym.name not in symbols_to_check:
                                        symbols_to_check.append(sym.name)
                                
                                logger.info(f"Checking {len(symbols_to_check)} symbols for positions...")
                                for sym_name in symbols_to_check:
                                    try:
                                        sym_positions = mt5.positions_get(symbol=sym_name)
                                        if sym_positions:
                                            all_positions.extend(sym_positions)
                                            logger.info(f"Found {len(sym_positions)} positions for {sym_name}")
                                    except Exception as e:
                                        logger.debug(f"Error checking symbol {sym_name}: {e}")
                                        continue
                                
                                if all_positions:
                                    positions = tuple(all_positions)
                                    logger.info(f"Successfully retrieved {len(positions)} positions by querying individual symbols")
                                    logger.info(f"Symbols with positions: {set(p.symbol for p in positions)}")
                        except Exception as e:
                            logger.error(f"Alternative retrieval method failed: {e}", exc_info=True)
            
            # Check for errors
            if positions is None:
                error_info = mt5.last_error()
                logger.error(f"MT5 positions_get returned None. Error code: {error_info[0]}, Error message: {error_info[1]}")
                return pd.DataFrame()
            
            if len(positions) == 0:
                # Only warn if we expected positions but didn't get any
                if total_positions > 0:
                    logger.warning(f"No positions retrieved. positions_total()={total_positions}, positions_get() returned empty list")
                    # Verify with account info and positions_total
                    account_info = mt5.account_info()
                    if account_info:
                        logger.info(f"Account profit: {account_info.profit}, Equity: {account_info.equity}")
                        logger.error(f"DISCREPANCY: positions_total() reports {total_positions} but positions_get() returned empty!")
                        logger.error("Possible causes:")
                        logger.error("1. API permission issue - check MT5 terminal settings")
                        logger.error("2. Positions may be in a state not accessible via standard API")
                        logger.error("3. Try restarting MT5 terminal or checking API access settings")
                else:
                    # Normal state - no positions
                    # logger.debug("No open positions found")
                    pass
                return pd.DataFrame()
            
            # Verify count matches
            if total_positions != len(positions):
                logger.warning(f"Count mismatch: positions_total()={total_positions}, positions_get()={len(positions)}")
                logger.warning("Using positions returned by positions_get() but counts don't match")
            
            # Convert to DataFrame
            positions_dict = []
            for pos in positions:
                # Determine position type - MT5 uses ORDER_TYPE_BUY (0) and ORDER_TYPE_SELL (1) for positions
                if pos.type == mt5.ORDER_TYPE_BUY:
                    position_type = 'Buy'
                elif pos.type == mt5.ORDER_TYPE_SELL:
                    position_type = 'Sell'
                else:
                    # Log unexpected type for debugging
                    logger.warning(f"Unexpected position type: {pos.type} for ticket {pos.ticket}, defaulting to 'Sell'")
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
                    'time': datetime.fromtimestamp(pos.time),
                    'magic': pos.magic,
                })
            
            logger.info(f"Successfully converted {len(positions_dict)} positions to DataFrame")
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
            if total_positions > 0:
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
            if total_positions > 0:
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


