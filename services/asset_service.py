"""Asset Service - Market data retrieval from MT5 and external APIs"""
try:
    import MetaTrader5 as mt5
except ImportError:  # CI / EdgeFinder clone without MT5
    mt5 = None  # type: ignore[assignment]
import pandas as pd
import logging
from typing import Optional, List, Dict, Any, Tuple
from datetime import datetime, timedelta, timezone
import time

logger = logging.getLogger(__name__)


class AssetService:
    """Service for retrieving asset/market data from MT5 and external APIs"""
    
    def __init__(self, mt5_service=None):
        """Initialize AssetService
        
        Args:
            mt5_service: Optional MT5Service instance (for connection status check)
        """
        self.mt5_service = mt5_service
        # Cache for prices (symbol -> {price_data, timestamp})
        self._price_cache = {}
        self._cache_duration = 2  # seconds
        # Cache for market hours (symbol -> {is_open, timestamp})
        self._market_hours_cache = {}
        self._market_hours_cache_duration = 30  # seconds
        
    def _is_mt5_connected(self) -> bool:
        """Check if MT5 is connected"""
        if self.mt5_service:
            return self.mt5_service.connected
        # Fallback: try to check MT5 directly
        if mt5 is None:
            return False
        try:
            account_info = mt5.account_info()
            return account_info is not None
        except (AttributeError, RuntimeError, OSError):
            return False
    
    def _ensure_symbol_visible(self, symbol: str) -> Tuple[bool, str]:
        """Ensure symbol is visible in Market Watch and resolve correct case.
        
        Args:
            symbol: Symbol name
            
        Returns:
            Tuple (success, corrected_symbol_name)
        """
        try:
            # 1. Try exact match first
            info = mt5.symbol_info(symbol)
            
            if info is not None:
                if not info.visible:
                    if not mt5.symbol_select(symbol, True):
                        logger.warning(f"Failed to select symbol {symbol}")
                        return False, symbol
                return True, symbol
            
            # 2. If not found, try case-insensitive lookup
            # This handles HK50CASH vs HK50Cash
            logger.info(f"Symbol {symbol} not found, trying case-insensitive search...")
            all_symbols = mt5.symbols_get()
            if not all_symbols:
                return False, symbol
                
            input_upper = symbol.upper()
            match = next((s.name for s in all_symbols if s.name.upper() == input_upper), None)
            
            if match:
                logger.info(f"Auto-corrected symbol: {symbol} -> {match}")
                # Try to select the corrected symbol
                if mt5.symbol_select(match, True):
                    return True, match
                return False, match
                
            return False, symbol
            
        except Exception as e:
            logger.error(f"Error ensuring symbol visibility for {symbol}: {e}")
            return False, symbol
    
    def is_market_open(self, symbol: str) -> bool:
        """Check if market is open for trading.
        
        Uses session_trade/session_quote from MT5 to determine if the symbol is 
        currently within an active trading session. This is more accurate than
        just checking trade_mode, which only indicates broker permissions.
        
        IMPORTANT: trade_mode indicates what the BROKER allows (permissions),
        while session_trade indicates actual MARKET hours. A symbol can have
        trade_mode=FULL (broker allows 24h trading) but still have the market
        closed (no active session).
        
        Trade Mode Values (broker permissions):
        - 0 (SYMBOL_TRADE_MODE_DISABLED): Trading disabled → Market CLOSED
        - 1 (SYMBOL_TRADE_MODE_LONGONLY): Long only → Check sessions
        - 2 (SYMBOL_TRADE_MODE_SHORTONLY): Short only → Check sessions
        - 3 (SYMBOL_TRADE_MODE_CLOSEONLY): Close only → Market CLOSED
        - 4 (SYMBOL_TRADE_MODE_FULL): Full trading → Check sessions
        
        Caches results for 30 seconds to minimize MT5 API calls.
        
        Args:
            symbol: Symbol name (e.g., 'EURUSD', 'AAPL')
            
        Returns:
            True if market is open and trading enabled, False otherwise
        """
        # Check cache first
        if symbol in self._market_hours_cache:
            cached_data = self._market_hours_cache[symbol]
            if time.time() - cached_data['timestamp'] < self._market_hours_cache_duration:
                return cached_data['is_open']
        
        # Default to True if MT5 not connected (fail-open to avoid blocking)
        if not self._is_mt5_connected():
            logger.debug(f"MT5 not connected, assuming market open for {symbol}")
            return True
        
        try:
            # Ensure symbol is visible
            success, corrected_symbol = self._ensure_symbol_visible(symbol)
            if not success:
                logger.debug(f"Symbol {symbol} not available, assuming market closed")
                self._market_hours_cache[symbol] = {
                    'is_open': False,
                    'timestamp': time.time()
                }
                return False
            
            # Get symbol info
            symbol_info = mt5.symbol_info(corrected_symbol)
            if symbol_info is None:
                logger.debug(f"No symbol info for {corrected_symbol}, assuming market closed")
                self._market_hours_cache[symbol] = {
                    'is_open': False,
                    'timestamp': time.time()
                }
                return False
            
            # Check 1: trade_mode (quick filter for disabled/close-only)
            trade_mode = symbol_info.trade_mode
            if trade_mode in (0, 3):  # DISABLED or CLOSEONLY
                logger.debug(f"Market closed for {corrected_symbol} (trade_mode={trade_mode})")
                self._market_hours_cache[symbol] = {
                    'is_open': False,
                    'timestamp': time.time()
                }
                return False
            
            # Check 2: Trading sessions (actual market hours)
            # This is the critical check that was missing!
            is_open = self._is_in_trading_session(symbol_info, corrected_symbol)
            
            # Cache the result
            self._market_hours_cache[symbol] = {
                'is_open': is_open,
                'timestamp': time.time()
            }
            
            return is_open
            
        except Exception as e:
            # On error, fail-open (return True) to avoid blocking valid symbols
            logger.warning(f"Error checking market hours for {symbol}: {e}, assuming open")
            return True
    
    def _is_in_trading_session(self, symbol_info, symbol: str) -> bool:
        """Check if current time is within symbol's trading session.
        
        Uses session_trade and session_quote from symbol_info to determine
        if the market is currently in an active trading session.
        
        Returns:
            True if in trading session, False otherwise
        """
        from datetime import datetime, time as dt_time
        import MetaTrader5 as mt5
        import time as time_module
        
        # CRITICAL FIX: Determine Server Time dynamically relative to NOW
        # Do NOT rely on tick.time as "current time" because it freezes when market is closed.
        
        utc_now = datetime.now(timezone.utc)
        
        # Estimate Server Offset (default to UTC+2 for EET Winter/Standard)
        # Most MT5 brokers are UTC+2 (Winter) / UTC+3 (Summer)
        server_offset_sec = 2 * 3600 
        
        try:
            # Try to calibrate offset using a tick (if available and sane)
            ref_tick = mt5.symbol_info_tick("EURUSD")
            if ref_tick and ref_tick.time > 0:
                # Calculate difference between Tick Time (Server) and System Time (UTC)
                # Note: This assumes tick was received reasonably recently relative to ITS generation time
                # If tick is from Friday and now is Monday, this delta will be negative days.
                
                # Check theoretical offset: tick.time (Server) - utc_now (UTC)
                # Should be roughly 7200 (UTC+2) or 10800 (UTC+3)
                # Allow tolerance 0 to 12 hours to catch valid timezones
                
                raw_offset = ref_tick.time - utc_now.timestamp()
                
                # Valid offsets: typically 0 (UTC) to +12h (NZ)
                # We accept specific EET range (UTC+2/3) loosely: 1h to 4h
                if 0 <= raw_offset <= 14 * 3600: 
                    # Consider this a "live" or "recent" offset and usage
                    server_offset_sec = raw_offset
                    # logger.debug(f"Calibrated Server Offset: {server_offset_sec/3600:.2f}h")
                else:
                    # Tick is likely stale (e.g. from Friday), ignore it for offset calc
                    pass
                    
        except Exception:
            pass
            
        # Calculate Current Server Time using the Offset
        current_time = utc_now + timedelta(seconds=int(server_offset_sec))
        
        # Debug log for sanity check (throttle this in production)
        # logger.debug(f"Server Time Est: {current_time} (Offset: {server_offset_sec/3600:.2f}h)")
        
        current_weekday = current_time.weekday()  # 0=Monday, 6=Sunday
        current_time_of_day = current_time.time()
        
        # Check if we have session_trade (preferred for trading hours)
        # session_trade returns array of tuples: [(from_seconds, to_seconds), ...]
        # where seconds are from start of day (0-86400)
        
        # Try to get trade sessions
        # Note: Not all brokers provide this data, so we need fallbacks
        has_sessions = hasattr(symbol_info, 'session_trade') and symbol_info.session_trade
        
        if has_sessions:
            # Get sessions for current day (0-6, Monday-Sunday)
            try:
                sessions = mt5.symbol_info_sessiontrade(symbol, current_weekday)
                
                if sessions is None or len(sessions) == 0:
                    # No sessions for this weekday → Market closed (e.g., weekend)
                    logger.debug(f"No trading sessions for {symbol} on weekday {current_weekday}")
                    return False
                
                # Check if current time is within any session
                current_seconds = (current_time_of_day.hour * 3600 + 
                                 current_time_of_day.minute * 60 + 
                                 current_time_of_day.second)
                
                for session_from, session_to in sessions:
                    if session_from <= current_seconds < session_to:
                        logger.debug(f"Market OPEN for {symbol} (in session {session_from}-{session_to})")
                        return True
                
                # Not in any session → Market closed
                logger.debug(f"Market CLOSED for {symbol} (outside all sessions)")
                return False
                
            except Exception as e:
                logger.debug(f"Error checking sessions for {symbol}: {e}")
                # Fall through to heuristic
        
        
        # FALLBACK: Heuristic for common market types
        # If broker doesn't provide session data, use educated guesses
        
        # Identify symbol type more accurately
        symbol_upper = symbol.upper()
        
        # Crypto/Bitcoin: NEVER closes (24/7/365)
        # BTC, ETH, crypto pairs - trade continuously
        is_crypto = any(x in symbol_upper for x in ['BTC', 'ETH', 'CRYPTO', 'USDT', 'BUSD', 'BITCOIN', 'ETHEREUM', 'LITECOIN'])
        
        if is_crypto:
            # Crypto never closes
            logger.debug(f"Market OPEN for {symbol} (crypto 24/7)")
            return True
        
        # Forex pairs: Contains "/" OR known forex pairs pattern
        is_forex = ('/' in symbol or 
                   any(symbol_upper.startswith(pair) for pair in ['EUR', 'GBP', 'USD', 'JPY', 'AUD', 'NZD', 'CAD', 'CHF']))
        
        # Metals/Commodities: GOLD, SILVER, XAU, XAG, OIL, etc.
        # These trade 24/5 like forex
        is_metal_or_commodity = any(x in symbol_upper for x in ['GOLD', 'SILVER', 'XAU', 'XAG', 'OIL', 'WTI', 'BRENT'])
        
        # Combine forex + metals/commodities → 24/5 markets
        is_24_5_market = is_forex or is_metal_or_commodity
        
        if is_24_5_market:
            # 24/5 markets: closed only on weekends
            # Weekend = Saturday (5) and Sunday (6)
            if current_weekday >= 5:
                # logger.debug(f"Market CLOSED for {symbol} (24/5 market, weekend)")
                return False
            # logger.debug(f"Market OPEN for {symbol} (24/5 market, weekday)")
            return True
        
        # Stocks: Symbols without special indicators, now supporting full names (e.g. "Palantir")
        # Exclude if contains numbers (futures), "/" (pairs), or known commodity keywords
        is_likely_stock = (len(symbol) <= 20 and 
                          not is_forex and 
                          not is_metal_or_commodity and
                          not any(c.isdigit() for c in symbol))
        
        if is_likely_stock:
            # US Stock market heuristic
            # IMPORTANT: Must use same timezone as MT5 server!
            # Most brokers use UTC+2 or UTC+3 (Europe time)
            
            # Calculate based on MT5 server time (current_time already in server TZ)
            hour = current_time.hour
            weekday = current_weekday
            
            # Weekend check
            if weekday >= 5:
                logger.debug(f"Market CLOSED for {symbol} (stock, weekend)")
                return False
            
            # US market in MT5 server time (UTC+2/+3):
            # 9:30 ET = 14:30 UTC = 16:30 UTC+2 or 17:30 UTC+3
            # 16:00 ET = 21:00 UTC = 23:00 UTC+2 or 00:00 UTC+3
            
            # Conservative approach: Assume server is UTC+2 (most common)
            # US hours: 16:30 - 23:00 server time
            # If server is UTC+3, it would be 17:30 - 00:00
            
            # Simple check: Between 16:00 and 23:59 server time on weekdays
            if hour < 16 or hour >= 24:
                logger.debug(f"Market CLOSED for {symbol} (stock, outside hours, server hour={hour})")
                return False
            
            logger.debug(f"Market OPEN for {symbol} (stock hours heuristic, server hour={hour})")
            return True
        
        # Default: If we can't determine, assume open (fail-open for unknown types)
        # trade_mode already filtered out DISABLED/CLOSEONLY above
        logger.debug(f"Market status UNKNOWN for {symbol}, assuming OPEN (trade_mode={symbol_info.trade_mode})")
        return True


    def get_symbol_info(self, symbol: str) -> Optional[Dict[str, Any]]:
        """Get symbol information from MT5
        
        Args:
            symbol: Symbol name (e.g., 'EURUSD', 'BTCUSD')
            
        Returns:
            Dict with symbol info or None if not found
        """
        if not self._is_mt5_connected():
            logger.warning(f"MT5 not connected, cannot get symbol info for {symbol}")
            return None
        
        try:
            # Ensure symbol is visible in Market Watch
            success, symbol = self._ensure_symbol_visible(symbol)
            
            symbol_info = mt5.symbol_info(symbol)
            if symbol_info is None:
                logger.warning(f"Symbol {symbol} not found in MT5")
                return None
            
            return {
                'name': symbol_info.name,
                'description': symbol_info.description,
                'digits': symbol_info.digits,
                'spread': symbol_info.spread,
                'trade_mode': symbol_info.trade_mode,
                'trade_stops_level': symbol_info.trade_stops_level,
                'trade_freeze_level': symbol_info.trade_freeze_level,
                'point': symbol_info.point,
                'volume_min': symbol_info.volume_min,
                'volume_max': symbol_info.volume_max,
                'volume_step': symbol_info.volume_step,
                'currency_base': symbol_info.currency_base,
                'currency_profit': symbol_info.currency_profit,
                'currency_margin': symbol_info.currency_margin,
            }
        except Exception as e:
            logger.error(f"Error getting symbol info for {symbol}: {e}")
            return None
    
    def get_spread(self, symbol: str) -> Optional[int]:
        """Get current spread for a symbol in points.
        
        Note: The spread returned is in POINTS (integer), not price units.
        To convert to price units, multiply by symbol's point value:
            spread_price = spread_points * symbol_info.point
        
        Args:
            symbol: Symbol name (e.g., 'EURUSD', 'XAUUSD')
            
        Returns:
            Spread in points, or None if unavailable
        """
        if not self._is_mt5_connected():
            logger.debug(f"MT5 not connected, cannot get spread for {symbol}")
            return None
        
        try:
            success, symbol = self._ensure_symbol_visible(symbol)
            if not success:
                return None
            
            symbol_info = mt5.symbol_info(symbol)
            if symbol_info is None:
                return None
            
            return symbol_info.spread
            
        except Exception as e:
            logger.debug(f"Error getting spread for {symbol}: {e}")
            return None
    
    def get_current_price(self, symbol: str) -> Optional[Dict[str, Any]]:
        """Get current price (bid, ask, last) for a symbol
        
        Args:
            symbol: Symbol name
            
        Returns:
            Dict with bid, ask, last, time, or None if error
        """
        # Check cache first
        if symbol in self._price_cache:
            cached_data = self._price_cache[symbol]
            if time.time() - cached_data['timestamp'] < self._cache_duration:
                return cached_data['data']
        
        if not self._is_mt5_connected():
            logger.warning(f"MT5 not connected, cannot get price for {symbol}")
            # Try external API fallback
            return self._get_price_from_external_api(symbol)
        
        try:
            # Ensure symbol is visible in Market Watch (critical for CFD/stock symbols)
            success, symbol = self._ensure_symbol_visible(symbol)
            
            tick = mt5.symbol_info_tick(symbol)
            if tick is None:
                logger.warning(f"Could not get tick for {symbol}, trying external API")
                return self._get_price_from_external_api(symbol)
            
            price_data = {
                'symbol': symbol,
                'bid': tick.bid,
                'ask': tick.ask,
                'last': tick.last,
                'volume': tick.volume,
                # MT5 timestamps are in server time (not UTC!)
                'time': datetime.fromtimestamp(tick.time),
                'time_msc': tick.time_msc,
                'flags': tick.flags,
                'source': 'MT5'
            }
            
            # Update cache
            self._price_cache[symbol] = {
                'data': price_data,
                'timestamp': time.time()
            }
            
            return price_data
        except Exception as e:
            logger.error(f"Error getting current price for {symbol}: {e}")
            # Try external API fallback
            return self._get_price_from_external_api(symbol)
    
    def get_batch_prices(self, symbols: List[str]) -> Dict[str, Dict[str, Any]]:
        """Get current prices for multiple symbols in batch.
        
        Optimized method that fetches prices for all symbols efficiently,
        using cache where available.
        
        Args:
            symbols: List of symbol names
            
        Returns:
            Dict mapping symbol -> price data dict
        """
        result = {}
        
        for symbol in symbols:
            if not symbol:
                continue
            try:
                price_data = self.get_current_price(symbol)
                if price_data:
                    result[symbol] = price_data
            except Exception as e:
                logger.debug(f"Error getting price for {symbol}: {e}")
                continue
        
        return result
    
    def get_historical_rates(self, symbol: str, timeframe: int, count: int = 200, 
                            date_from: Optional[datetime] = None) -> pd.DataFrame:
        """Get historical OHLCV data
        
        Args:
            symbol: Symbol name
            timeframe: MT5 timeframe constant (e.g., mt5.TIMEFRAME_M1, mt5.TIMEFRAME_H1)
            count: Number of bars to retrieve
            date_from: Start date (if None, uses count from current time)
            
        Returns:
            DataFrame with columns: time, open, high, low, close, tick_volume, spread, real_volume
        """
        if not self._is_mt5_connected():
            logger.warning(f"MT5 not connected, cannot get historical rates for {symbol}")
            return pd.DataFrame()
        
        try:
            # CRITICAL: Ensure symbol is visible in Market Watch
            # Stock/CFD symbols won't return data unless selected first
            success, symbol = self._ensure_symbol_visible(symbol)
            if not success:
                logger.warning(f"Symbol {symbol} not available or cannot be selected")
                return pd.DataFrame()
            
            if date_from is None:
                # Get rates from current time backwards
                # CRITICAL: Use MT5 server time, not local computer time!
                from core.time_service import TimeService
                date_to = TimeService.get_mt5_server_time().replace(tzinfo=None)  # MT5 expects naive datetime
                rates = mt5.copy_rates_from(symbol, timeframe, date_to, count)
            else:
                # For historical data, use copy_rates_range if we have end date
                # Otherwise use copy_rates_from which gets data forward from date_from
                from core.time_service import TimeService
                now_mt5 = TimeService.get_mt5_server_time().replace(tzinfo=None)
                date_to = now_mt5 if date_from < now_mt5 else date_from + timedelta(days=365)
                # Try copy_rates_range first (more reliable for ranges)
                rates = mt5.copy_rates_range(symbol, timeframe, date_from, date_to)
                if rates is None or len(rates) == 0:
                    # Fallback to copy_rates_from
                    rates = mt5.copy_rates_from(symbol, timeframe, date_from, count)
            
            if rates is None or len(rates) == 0:
                logger.warning(f"No historical rates found for {symbol} from {date_from}")
                return pd.DataFrame()
            
            # Convert to DataFrame
            df = pd.DataFrame(rates)
            df['time'] = pd.to_datetime(df['time'], unit='s')
            
            # Sort by time to ensure chronological order
            df = df.sort_values('time').reset_index(drop=True)
            
            logger.info(f"Retrieved {len(df)} historical candles for {symbol}")
            return df
        except Exception as e:
            logger.error(f"Error getting historical rates for {symbol}: {e}", exc_info=True)
            return pd.DataFrame()
    
    def get_realtime_ticks(self, symbol: str, count: int = 100, 
                          date_from: Optional[datetime] = None) -> pd.DataFrame:
        """Get recent ticks data
        
        Args:
            symbol: Symbol name
            count: Number of ticks to retrieve
            date_from: Start date (if None, uses count from current time)
            
        Returns:
            DataFrame with tick data
        """
        if not self._is_mt5_connected():
            logger.warning(f"MT5 not connected, cannot get ticks for {symbol}")
            return pd.DataFrame()
        
        try:
            if date_from is None:
                # CRITICAL: Use MT5 server time, not local computer time!
                from core.time_service import TimeService
                date_from = TimeService.get_mt5_server_time().replace(tzinfo=None) - timedelta(minutes=1)
            
            ticks = mt5.copy_ticks_from(symbol, date_from, count, mt5.COPY_TICKS_ALL)
            
            if ticks is None or len(ticks) == 0:
                logger.warning(f"No ticks found for {symbol}")
                return pd.DataFrame()
            
            # Convert to DataFrame
            df = pd.DataFrame(ticks)
            df['time'] = pd.to_datetime(df['time'], unit='s')
            
            return df
        except Exception as e:
            logger.error(f"Error getting ticks for {symbol}: {e}")
            return pd.DataFrame()
    
    def get_available_symbols(self, group: str = "*") -> List[str]:
        """Get list of available symbols from MT5
        
        Args:
            group: Symbol group filter (default: "*" for all)
            
        Returns:
            List of symbol names
        """
        if not self._is_mt5_connected():
            logger.warning("MT5 not connected, cannot get available symbols")
            return []
        
        try:
            symbols = mt5.symbols_get(group)
            if symbols is None:
                return []
            
            return [sym.name for sym in symbols]
        except Exception as e:
            logger.error(f"Error getting available symbols: {e}")
            return []
    
    def _get_price_from_external_api(self, symbol: str) -> Optional[Dict[str, Any]]:
        """Fallback method to get price from external API (yfinance)
        
        Args:
            symbol: Symbol name
            
        Returns:
            Dict with price data or None if error
        """
        try:
            import yfinance as yf
            
            # Convert MT5 symbol format to yfinance format if needed
            # For forex: EURUSD -> EURUSD=X
            # For crypto: BTCUSD -> BTC-USD
            yf_symbol = symbol
            
            # Check if it's forex (usually 6 chars, no dash)
            if len(symbol) == 6 and '-' not in symbol:
                # Try as forex pair
                yf_symbol = f"{symbol}=X"
            
            # Try to get ticker
            ticker = yf.Ticker(yf_symbol)
            info = ticker.info
            
            # Get current price
            current_price = info.get('regularMarketPrice') or info.get('previousClose')
            
            if current_price is None:
                # Try getting recent data
                hist = ticker.history(period="1d", interval="1m")
                if not hist.empty:
                    current_price = hist['Close'].iloc[-1]
                else:
                    logger.warning(f"Could not get price for {symbol} from external API")
                    return None
            
            # Create price data structure similar to MT5
            price_data = {
                'symbol': symbol,
                'bid': current_price,  # Approximate
                'ask': current_price,  # Approximate
                'last': current_price,
                'volume': info.get('volume', 0),
                'time': datetime.now(),
                'time_msc': int(time.time() * 1000),
                'flags': 0,
                'source': 'External API'
            }
            
            # Update cache
            self._price_cache[symbol] = {
                'data': price_data,
                'timestamp': time.time()
            }
            
            return price_data
        except ImportError:
            logger.warning("yfinance not installed, cannot use external API fallback")
            return None
        except Exception as e:
            logger.error(f"Error getting price from external API for {symbol}: {e}")
            return None
    
    def clear_cache(self):
        """Clear price and market hours caches"""
        self._price_cache.clear()
        self._market_hours_cache.clear()

