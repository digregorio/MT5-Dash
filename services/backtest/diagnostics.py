"""Backtest Diagnostics - Data availability and connection checks"""
import logging
import MetaTrader5 as mt5
import pandas as pd
from typing import Dict
from datetime import datetime

logger = logging.getLogger(__name__)

def diagnose_data_issue(symbol: str, timeframe: int, 
                       start_date: datetime, end_date: datetime) -> Dict:
    """Diagnose data availability issues
    
    Returns:
        Dict with diagnosis information
    """
    diagnosis = {
        'symbol': symbol,
        'timeframe': timeframe,
        'date_range': f"{start_date} to {end_date}",
        'mt5_connected': False,
        'symbol_exists': False,
        'data_available': False,
        'candles_retrieved': 0,
        'errors': []
    }
    
    # FAKE DATA BYPASS
    if "FAKE_DATA" in symbol:
        diagnosis['mt5_connected'] = True
        diagnosis['symbol_exists'] = True
        diagnosis['data_available'] = True
        diagnosis['candles_retrieved'] = 5000
        return diagnosis
    
    try:
        # Check MT5 connection
        account_info = mt5.account_info()
        diagnosis['mt5_connected'] = account_info is not None
        
        if not diagnosis['mt5_connected']:
            diagnosis['errors'].append("MT5 not connected")
            return diagnosis
        
        # Check if symbol exists - CRITICAL: First try to add to Market Watch
        # CFD/stock symbols often aren't visible by default
        if not mt5.symbol_select(symbol, True):
            # If select failed, might be case sensitivity. Try to find match.
            # Get all symbols that match case-insensitively
            available = [s.name for s in (mt5.symbols_get() or [])]
            match = next((s for s in available if s.upper() == symbol.upper()), None)
            
            if match:
                logger.info(f"Auto-corrected symbol case: {symbol} -> {match}")
                symbol = match
                diagnosis['symbol'] = match  # Update diagnosis with correct name
                mt5.symbol_select(symbol, True)
                
        symbol_info = mt5.symbol_info(symbol)
        diagnosis['symbol_exists'] = symbol_info is not None
        
        if not diagnosis['symbol_exists']:
            # Get available symbols to help user find correct name
            available = [s.name for s in (mt5.symbols_get() or []) if symbol.upper() in s.name.upper()][:5]
            hint = f" Similar: {', '.join(available)}" if available else ""
            diagnosis['errors'].append(f"Symbol {symbol} not found{hint}")
            return diagnosis
        
        # Ensure dates are timezone-naive for MT5
        if start_date.tzinfo is not None:
            start_date = start_date.replace(tzinfo=None)
        if end_date.tzinfo is not None:
            end_date = end_date.replace(tzinfo=None)
            
        # Try to retrieve data
        rates = mt5.copy_rates_range(symbol, timeframe, start_date, end_date)
        if rates is None or len(rates) == 0:
            diagnosis['errors'].append(f"No data returned from copy_rates_range")
            return diagnosis
        
        diagnosis['data_available'] = True
        diagnosis['candles_retrieved'] = len(rates)
        
        # Convert to DataFrame for additional checks
        df = pd.DataFrame(rates)
        if 'time' in df.columns:
            df['time'] = pd.to_datetime(df['time'], unit='s')
            diagnosis['data_start'] = df['time'].min().isoformat()
            diagnosis['data_end'] = df['time'].max().isoformat()
        
    except Exception as e:
        diagnosis['errors'].append(f"Error during diagnosis: {str(e)}")
        logger.error(f"Error in data diagnosis: {e}", exc_info=True)
    
    return diagnosis
