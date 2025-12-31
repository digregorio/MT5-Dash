"""Signal Analytics Service.

Computes analytics for completed signals:
- Overall TP/SL hit rates
- Performance by symbol
- Performance by strategy
- Performance by asset type
"""

from __future__ import annotations

import logging
from collections import defaultdict
from typing import Any, Dict, List

logger = logging.getLogger(__name__)


# Asset type classification patterns
ASSET_PATTERNS = {
    'Commodities': ['GOLD', 'XAU', 'SILVER', 'XAG', 'OIL', 'BRENT', 'WTI', 'COPPER', 'PLATINUM', 'PALLADIUM'],
    'Crypto': ['BTC', 'ETH', 'LTC', 'XRP', 'BCH', 'ADA', 'DOT', 'LINK', 'SOL', 'DOGE', 'SHIB', 'AVAX', 'MATIC'],
    'Indices': ['US30', 'US500', 'US100', 'DAX', 'FTSE', 'NIKKEI', 'NAS', 'SPX', 'DJI', 'NDX', 'VIX'],
    'Forex': []  # Default category for currency pairs
}


def classify_asset_type(symbol: str) -> str:
    """Classify a symbol into an asset type."""
    symbol_upper = symbol.upper()
    
    for asset_type, patterns in ASSET_PATTERNS.items():
        if asset_type == 'Forex':
            continue  # Forex is default
        for pattern in patterns:
            if pattern in symbol_upper:
                return asset_type
    
    # Default to Forex for currency pairs (contains two 3-letter codes)
    return 'Forex'


class SignalAnalyticsService:
    """Analytics service for completed signals."""
    
    def __init__(self, signals_service):
        self.signals_service = signals_service
    
    def _get_completed_signals(self) -> List[Dict[str, Any]]:
        """Get all completed signals from signals service."""
        try:
            vm = self.signals_service.build_view_model(limit=500)
            return vm.get('completed', [])
        except Exception as e:
            logger.error(f"Error fetching completed signals: {e}")
            return []
    
    def get_overall_stats(self) -> Dict[str, Any]:
        """Get overall statistics for completed signals.
        
        Returns:
            Dict with keys: total, tp_count, sl_count, tp_rate, sl_rate, avg_pnl
        """
        completed = self._get_completed_signals()
        
        if not completed:
            return {
                'total': 0,
                'tp_count': 0,
                'sl_count': 0,
                'tp_rate': 0.0,
                'sl_rate': 0.0,
                'avg_pnl': 0.0
            }
        
        total = len(completed)
        tp_count = sum(1 for s in completed if s.get('outcome') == 'tp')
        sl_count = sum(1 for s in completed if s.get('outcome') == 'sl')
        
        # Calculate average PnL
        pnl_values = [s.get('pnl_pct', 0) for s in completed if s.get('pnl_pct') is not None]
        avg_pnl = sum(pnl_values) / len(pnl_values) if pnl_values else 0.0
        
        return {
            'total': total,
            'tp_count': tp_count,
            'sl_count': sl_count,
            'tp_rate': (tp_count / total * 100) if total > 0 else 0.0,
            'sl_rate': (sl_count / total * 100) if total > 0 else 0.0,
            'avg_pnl': avg_pnl
        }
    
    def get_stats_by_symbol(self) -> List[Dict[str, Any]]:
        """Get stats grouped by symbol.
        
        Returns:
            List of dicts with keys: symbol, total, tp_count, sl_count, win_rate
        """
        completed = self._get_completed_signals()
        
        # Group by symbol
        by_symbol: Dict[str, Dict] = defaultdict(lambda: {'total': 0, 'tp': 0, 'sl': 0, 'pnl_sum': 0.0})
        
        for signal in completed:
            symbol = signal.get('symbol', 'Unknown')
            outcome = signal.get('outcome', '')
            pnl = signal.get('pnl_pct', 0) or 0
            
            by_symbol[symbol]['total'] += 1
            by_symbol[symbol]['pnl_sum'] += pnl
            if outcome == 'tp':
                by_symbol[symbol]['tp'] += 1
            elif outcome == 'sl':
                by_symbol[symbol]['sl'] += 1
        
        # Convert to list
        result = []
        for symbol, data in by_symbol.items():
            total = data['total']
            result.append({
                'symbol': symbol,
                'total': total,
                'tp_count': data['tp'],
                'sl_count': data['sl'],
                'win_rate': (data['tp'] / total * 100) if total > 0 else 0.0,
                'avg_pnl': (data['pnl_sum'] / total) if total > 0 else 0.0
            })
        
        # Sort by total signals descending
        result.sort(key=lambda x: x['total'], reverse=True)
        return result
    
    def get_stats_by_strategy(self) -> List[Dict[str, Any]]:
        """Get stats grouped by strategy.
        
        Returns:
            List of dicts with keys: strategy, total, tp_count, sl_count, win_rate
        """
        completed = self._get_completed_signals()
        
        # Group by strategy
        by_strategy: Dict[str, Dict] = defaultdict(lambda: {'total': 0, 'tp': 0, 'sl': 0, 'pnl_sum': 0.0})
        
        for signal in completed:
            strategy = signal.get('strategy_name', signal.get('strategy', 'Unknown'))
            outcome = signal.get('outcome', '')
            pnl = signal.get('pnl_pct', 0) or 0
            
            by_strategy[strategy]['total'] += 1
            by_strategy[strategy]['pnl_sum'] += pnl
            if outcome == 'tp':
                by_strategy[strategy]['tp'] += 1
            elif outcome == 'sl':
                by_strategy[strategy]['sl'] += 1
        
        # Convert to list
        result = []
        for strategy, data in by_strategy.items():
            total = data['total']
            result.append({
                'strategy': strategy,
                'total': total,
                'tp_count': data['tp'],
                'sl_count': data['sl'],
                'win_rate': (data['tp'] / total * 100) if total > 0 else 0.0,
                'avg_pnl': (data['pnl_sum'] / total) if total > 0 else 0.0
            })
        
        # Sort by total signals descending
        result.sort(key=lambda x: x['total'], reverse=True)
        return result
    
    def get_stats_by_asset_type(self) -> List[Dict[str, Any]]:
        """Get stats grouped by asset type.
        
        Returns:
            List of dicts with keys: asset_type, total, tp_count, sl_count, win_rate
        """
        completed = self._get_completed_signals()
        
        # Group by asset type
        by_type: Dict[str, Dict] = defaultdict(lambda: {'total': 0, 'tp': 0, 'sl': 0, 'pnl_sum': 0.0})
        
        for signal in completed:
            symbol = signal.get('symbol', 'Unknown')
            asset_type = classify_asset_type(symbol)
            outcome = signal.get('outcome', '')
            pnl = signal.get('pnl_pct', 0) or 0
            
            by_type[asset_type]['total'] += 1
            by_type[asset_type]['pnl_sum'] += pnl
            if outcome == 'tp':
                by_type[asset_type]['tp'] += 1
            elif outcome == 'sl':
                by_type[asset_type]['sl'] += 1
        
        # Convert to list
        result = []
        for asset_type, data in by_type.items():
            total = data['total']
            result.append({
                'asset_type': asset_type,
                'total': total,
                'tp_count': data['tp'],
                'sl_count': data['sl'],
                'win_rate': (data['tp'] / total * 100) if total > 0 else 0.0,
                'avg_pnl': (data['pnl_sum'] / total) if total > 0 else 0.0
            })
        
        # Sort by total signals descending
        result.sort(key=lambda x: x['total'], reverse=True)
        return result
