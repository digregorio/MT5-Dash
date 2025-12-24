"""Asset Service - Market data retrieval from MT5 and external APIs"""
import MetaTrader5 as mt5
import pandas as pd
import logging
from typing import Optional, List, Dict, Any, Tuple
from datetime import datetime, timedelta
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
        
    def _is_mt5_connected(self) -> bool:
        """Check if MT5 is connected"""
        if self.mt5_service:
            return self.mt5_service.connected
        # Fallback: try to check MT5 directly
        try:
            account_info = mt5.account_info()
            return account_info is not None
        except:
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
                date_to = datetime.now()
                rates = mt5.copy_rates_from(symbol, timeframe, date_to, count)
            else:
                # For historical data, use copy_rates_range if we have end date
                # Otherwise use copy_rates_from which gets data forward from date_from
                date_to = datetime.now() if date_from < datetime.now() else date_from + timedelta(days=365)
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
                date_from = datetime.now() - timedelta(minutes=1)
            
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
        """Clear price cache"""
        self._price_cache.clear()

