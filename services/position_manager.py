"""Position Manager - Filtering and position management operations"""
import pandas as pd
from typing import Optional, List, Dict, Any
from services.mt5_service import MT5Service
import logging

logger = logging.getLogger(__name__)


class PositionManager:
    """Manages position filtering and bulk operations"""
    
    def __init__(self, mt5_service: MT5Service):
        self.mt5_service = mt5_service
    
    def get_filtered_positions(self, 
                              symbol: Optional[str] = None,
                              position_type: Optional[str] = None,
                              min_profit: Optional[float] = None,
                              max_profit: Optional[float] = None,
                              profitable_only: Optional[bool] = None) -> pd.DataFrame:
        """
        Get positions with various filters applied
        
        Args:
            symbol: Filter by asset symbol (e.g., 'EURUSD')
            position_type: 'Buy' or 'Sell'
            min_profit: Minimum profit value
            max_profit: Maximum profit value
            profitable_only: True for profitable positions, False for losing positions
        
        Returns:
            DataFrame with filtered positions
        """
        # Get positions from MT5
        positions_df = self.mt5_service.get_positions(symbol=symbol)
        
        if positions_df.empty:
            return pd.DataFrame()
        
        # Apply filters
        if position_type:
            positions_df = positions_df[positions_df['type'] == position_type]
        
        if min_profit is not None:
            positions_df = positions_df[positions_df['profit'] >= min_profit]
        
        if max_profit is not None:
            positions_df = positions_df[positions_df['profit'] <= max_profit]
        
        if profitable_only is not None:
            if profitable_only:
                positions_df = positions_df[positions_df['profit'] > 0]
            else:
                positions_df = positions_df[positions_df['profit'] <= 0]
        
        return positions_df
    
    def get_available_symbols(self) -> List[str]:
        """Get list of all symbols with open positions"""
        positions_df = self.mt5_service.get_positions()
        
        if positions_df.empty:
            return []
        
        return sorted(positions_df['symbol'].unique().tolist())
    
    def get_profit_by_symbol(self) -> Dict[str, float]:
        """Calculate total profit grouped by symbol"""
        positions_df = self.mt5_service.get_positions()
        
        if positions_df.empty:
            return {}
        
        profit_by_symbol = positions_df.groupby('symbol')['profit'].sum().to_dict()
        return profit_by_symbol
    
    def close_profitable_positions(self) -> Dict[str, Any]:
        """Close all profitable positions"""
        profitable_df = self.get_filtered_positions(profitable_only=True)
        
        if profitable_df.empty:
            return {'success': True, 'closed': 0, 'failed': 0, 'errors': []}
        
        tickets = profitable_df['ticket'].astype(int).tolist()
        return self.mt5_service.close_selected_positions(tickets)
    
    def close_losing_positions(self) -> Dict[str, Any]:
        """Close all losing positions"""
        losing_df = self.get_filtered_positions(profitable_only=False)
        
        if losing_df.empty:
            return {'success': True, 'closed': 0, 'failed': 0, 'errors': []}
        
        tickets = losing_df['ticket'].astype(int).tolist()
        return self.mt5_service.close_selected_positions(tickets)
    
    def get_position_statistics(self) -> Dict[str, Any]:
        """Get statistics about open positions"""
        positions_df = self.mt5_service.get_positions()
        
        if positions_df.empty:
            logger.debug("No positions found for statistics")
            return {
                'total_positions': 0,
                'total_profit': 0.0,
                'buy_positions': 0,
                'sell_positions': 0,
                'profitable_count': 0,
                'losing_count': 0,
                'symbols_count': 0,
            }
        
        # Debug: Log position types found
        if 'type' in positions_df.columns:
            unique_types = positions_df['type'].unique()
            logger.debug(f"Position types found: {unique_types.tolist()}")
            logger.debug(f"Total positions: {len(positions_df)}")
        else:
            logger.error("'type' column not found in positions DataFrame!")
            logger.error(f"Available columns: {positions_df.columns.tolist()}")
        
        buy_count = len(positions_df[positions_df['type'] == 'Buy']) if 'type' in positions_df.columns else 0
        sell_count = len(positions_df[positions_df['type'] == 'Sell']) if 'type' in positions_df.columns else 0
        
        return {
            'total_positions': len(positions_df),
            'total_profit': positions_df['profit'].sum() if 'profit' in positions_df.columns else 0.0,
            'buy_positions': buy_count,
            'sell_positions': sell_count,
            'profitable_count': len(positions_df[positions_df['profit'] > 0]) if 'profit' in positions_df.columns else 0,
            'losing_count': len(positions_df[positions_df['profit'] <= 0]) if 'profit' in positions_df.columns else 0,
            'symbols_count': positions_df['symbol'].nunique() if 'symbol' in positions_df.columns else 0,
        }


