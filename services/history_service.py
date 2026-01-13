"""History Service - Trading history retrieval and analysis"""
import MetaTrader5 as mt5
import pandas as pd
from typing import Optional, List, Dict, Any, Tuple
from datetime import datetime, timedelta
import logging

logger = logging.getLogger(__name__)


class HistoryService:
    """Service for retrieving and analyzing trading history from MT5"""
    
    def __init__(self):
        # MT5 should already be initialized by MT5Service
        # Just check if it's available
        pass
    
    def get_deals(self, 
                  date_from: Optional[datetime] = None, 
                  date_to: Optional[datetime] = None,
                  symbol: str = "*",
                  ticket: Optional[int] = None) -> pd.DataFrame:
        """
        Get deals history from MT5
        
        Args:
            date_from: Start date/time (default: 30 days ago)
            date_to: End date/time (default: now)
            symbol: Symbol filter (default: "*" for all)
            ticket: Filter by position/order ticket (optional)
        
        Returns:
            DataFrame with deals data
        """
        try:
            # Default to last 30 days if not specified
            # Use UTC for MT5 history queries (MT5 stores timestamps in server/UTC time)
            if date_to is None:
                from core.time_service import TimeService
                date_to = TimeService.get_current_utc()
            if date_from is None:
                date_from = date_to - timedelta(days=30)
            
            # Convert to UTC if needed (MT5 uses UTC)
            date_from_utc = date_from
            date_to_utc = date_to
            
            logger.info(f"Fetching deals from {date_from_utc} to {date_to_utc} for symbol: {symbol}")
            
            # Get deals from MT5
            if ticket:
                deals = mt5.history_deals_get(ticket=ticket)
            else:
                deals = mt5.history_deals_get(date_from_utc, date_to_utc, group=symbol)
            
            if deals is None:
                error = mt5.last_error()
                logger.warning(f"No deals found or error: {error}")
                return pd.DataFrame()
            
            if len(deals) == 0:
                logger.info("No deals found in the specified period")
                return pd.DataFrame()
            
            # Convert to list of dictionaries
            deals_list = []
            for deal in deals:
                deal_dict = {
                    'ticket': deal.ticket,
                    'order': deal.order,
                    # MT5 timestamps are in server time (not UTC!)
                    'time': datetime.fromtimestamp(deal.time),
                    'time_msc': datetime.fromtimestamp(deal.time_msc / 1000) if deal.time_msc else None,
                    'type': deal.type,
                    'entry': deal.entry,  # 0=IN, 1=OUT, 2=INOUT
                    'reason': deal.reason,  # Reason for deal
                    'position_id': deal.position_id,
                    'volume': deal.volume,
                    'price': deal.price,
                    'commission': 0.0, # Removed commission

                    'swap': deal.swap,
                    'profit': deal.profit,
                    'fee': deal.fee,
                    'symbol': deal.symbol,
                    'comment': deal.comment,
                    'external_id': deal.external_id,
                }
                deals_list.append(deal_dict)
            
            df = pd.DataFrame(deals_list)
            logger.info(f"Retrieved {len(df)} deals from MT5")
            return df
            
        except Exception as e:
            logger.error(f"Error getting deals: {e}")
            return pd.DataFrame()
    
    def get_closed_trades(self,
                         date_from: Optional[datetime] = None,
                         date_to: Optional[datetime] = None,
                         symbol: Optional[str] = None) -> pd.DataFrame:
        """
        Get closed trades (entry + exit pairs)
        
        Args:
            date_from: Start date/time
            date_to: End date/time
            symbol: Symbol filter (optional)
        
        Returns:
            DataFrame with closed trades (each row is a completed trade)
        """
        try:
            # Get all deals
            deals_df = self.get_deals(date_from=date_from, date_to=date_to, symbol=symbol or "*")
            
            if deals_df.empty:
                return pd.DataFrame()
            
            # Filter deals related to closed positions
            # entry: 0 = IN (opening), 1 = OUT (closing), 2 = INOUT
            # We need positions that have both entry and exit deals
            position_trades = []
            
            # Group by position_id to find entry/exit pairs
            for position_id in deals_df['position_id'].unique():
                if position_id == 0:  # Skip deals not associated with positions
                    continue
                    
                position_deals = deals_df[deals_df['position_id'] == position_id].copy()
                
                # Sort by time
                position_deals = position_deals.sort_values('time')
                
                # Check if position was closed (has OUT deal)
                exit_deals = position_deals[position_deals['entry'] == 1]  # OUT deals
                if exit_deals.empty:
                    # Position not closed yet, skip
                    continue
                
                # Find entry deal (first deal where entry is 0=IN or 2=INOUT)
                entry_deals = position_deals[position_deals['entry'].isin([0, 2])]
                if entry_deals.empty:
                    # No clear entry deal, skip
                    continue
                
                entry_deal = entry_deals.iloc[0]
                exit_deal = exit_deals.iloc[-1]  # Last OUT deal
                
                # Calculate trade metrics (sum all deals for this position)
                total_profit = position_deals['profit'].sum()
                total_commission = 0.0 # Removed commission

                total_swap = position_deals['swap'].sum()
                
                # Volume should be from entry deal
                entry_volume = entry_deal['volume']
                
                # Determine trade type based on entry deal type
                # MT5: 0 = DEAL_TYPE_BUY, 1 = DEAL_TYPE_SELL
                trade_type = 'Buy' if entry_deal['type'] == 0 else 'Sell'
                
                trade_info = {
                    'position_id': position_id,
                    'symbol': entry_deal['symbol'],
                    'type': trade_type,
                    'entry_time': entry_deal['time'],
                    'exit_time': exit_deal['time'],
                    'entry_price': entry_deal['price'],
                    'exit_price': exit_deal['price'],
                    'volume': entry_volume,
                    'profit': total_profit,
                    'commission': total_commission,
                    'swap': total_swap,
                    'net_profit': total_profit + total_swap, # Removed commission

                    'duration': exit_deal['time'] - entry_deal['time'],
                    'entry_ticket': entry_deal['ticket'],
                    'exit_ticket': exit_deal['ticket'],
                }
                
                position_trades.append(trade_info)
            
            if not position_trades:
                logger.info("No closed trades found")
                return pd.DataFrame()
            
            closed_trades_df = pd.DataFrame(position_trades)
            logger.info(f"Found {len(closed_trades_df)} closed trades")
            return closed_trades_df
            
        except Exception as e:
            logger.error(f"Error getting closed trades: {e}")
            return pd.DataFrame()
    
    def calculate_daily_profit(self,
                              date_from: Optional[datetime] = None,
                              date_to: Optional[datetime] = None,
                              symbol: Optional[str] = None) -> pd.DataFrame:
        """
        Calculate profit grouped by day
        
        Args:
            date_from: Start date/time
            date_to: End date/time
            symbol: Symbol filter (optional)
        
        Returns:
            DataFrame with daily profit summary
        """
        try:
            closed_trades = self.get_closed_trades(date_from=date_from, date_to=date_to, symbol=symbol)
            
            if closed_trades.empty:
                return pd.DataFrame()
            
            # Extract date from exit_time (when trade was closed)
            closed_trades['date'] = pd.to_datetime(closed_trades['exit_time']).dt.date
            
            # Group by date and calculate metrics
            daily_summary = closed_trades.groupby('date').agg({
                'net_profit': 'sum',
                'profit': 'sum',

                'swap': 'sum',
                'volume': 'sum',
            }).reset_index()
            
            # Add trade count
            trade_count = closed_trades.groupby('date').size().reset_index(name='trades_count')
            daily_summary = daily_summary.merge(trade_count, on='date')
            
            # Add winning/losing trades count
            closed_trades['is_winner'] = closed_trades['net_profit'] > 0
            winners = closed_trades.groupby('date')['is_winner'].sum().reset_index(name='winning_trades')
            daily_summary = daily_summary.merge(winners, on='date')
            daily_summary['losing_trades'] = daily_summary['trades_count'] - daily_summary['winning_trades']
            
            # Calculate win rate
            daily_summary['win_rate'] = (daily_summary['winning_trades'] / daily_summary['trades_count'] * 100).round(2)
            
            daily_summary = daily_summary.sort_values('date')
            return daily_summary
            
        except Exception as e:
            logger.error(f"Error calculating daily profit: {e}")
            return pd.DataFrame()
    
    def get_trade_statistics(self,
                            date_from: Optional[datetime] = None,
                            date_to: Optional[datetime] = None,
                            symbol: Optional[str] = None) -> Dict[str, Any]:
        """
        Calculate comprehensive trade statistics
        
        Args:
            date_from: Start date/time
            date_to: End date/time
            symbol: Symbol filter (optional)
        
        Returns:
            Dictionary with statistics
        """
        try:
            closed_trades = self.get_closed_trades(date_from=date_from, date_to=date_to, symbol=symbol)
            
            if closed_trades.empty:
                return {
                    'total_trades': 0,
                    'total_profit': 0.0,
                    'winning_trades': 0,
                    'losing_trades': 0,
                    'win_rate': 0.0,
                    'average_profit': 0.0,
                    'max_profit': 0.0,
                    'max_loss': 0.0,
                    'profit_factor': 0.0,
                }
            
            total_trades = len(closed_trades)
            total_profit = closed_trades['net_profit'].sum()
            
            winning_trades = closed_trades[closed_trades['net_profit'] > 0]
            losing_trades = closed_trades[closed_trades['net_profit'] <= 0]
            
            winning_count = len(winning_trades)
            losing_count = len(losing_trades)
            
            win_rate = (winning_count / total_trades * 100) if total_trades > 0 else 0.0
            
            avg_profit = closed_trades['net_profit'].mean()
            max_profit = closed_trades['net_profit'].max()
            max_loss = closed_trades['net_profit'].min()
            
            # Profit factor: total profit / total loss (in absolute value)
            total_profit_winners = winning_trades['net_profit'].sum() if not winning_trades.empty else 0
            total_loss_losers = abs(losing_trades['net_profit'].sum()) if not losing_trades.empty else 0
            profit_factor = (total_profit_winners / total_loss_losers) if total_loss_losers > 0 else (total_profit_winners if total_profit_winners > 0 else 0)
            
            return {
                'total_trades': total_trades,
                'total_profit': total_profit,
                'winning_trades': winning_count,
                'losing_trades': losing_count,
                'win_rate': round(win_rate, 2),
                'average_profit': round(avg_profit, 2),
                'max_profit': max_profit,
                'max_loss': max_loss,
                'profit_factor': round(profit_factor, 2),

                'total_swap': closed_trades['swap'].sum(),
            }
            
        except Exception as e:
            logger.error(f"Error calculating trade statistics: {e}")
            return {}
    
    def calculate_equity_curve(self,
                              date_from: Optional[datetime] = None,
                              date_to: Optional[datetime] = None,
                              initial_balance: Optional[float] = None) -> pd.DataFrame:
        """
        Calculate equity curve over time
        
        Args:
            date_from: Start date/time
            date_to: End date/time
            initial_balance: Starting balance (if None, will try to get from account)
        
        Returns:
            DataFrame with equity curve data
        """
        try:
            # Get all deals ordered by time
            deals_df = self.get_deals(date_from=date_from, date_to=date_to)
            
            if deals_df.empty:
                return pd.DataFrame()
            
            # Sort by time
            deals_df = deals_df.sort_values('time')
            
            # Get initial balance if not provided
            if initial_balance is None:
                account_info = mt5.account_info()
                if account_info:
                    initial_balance = account_info.balance
                else:
                    initial_balance = 0.0
            
            # Calculate cumulative profit
            deals_df['cumulative_profit'] = deals_df['profit'].cumsum()
            deals_df['equity'] = initial_balance + deals_df['cumulative_profit']
            
            # Calculate running balance (considering commissions and swaps)
            deals_df['cumulative_net'] = (deals_df['profit'] + deals_df['swap']).cumsum() # Removed commission

            deals_df['balance'] = initial_balance + deals_df['cumulative_net']
            
            # Calculate drawdown
            deals_df['running_max'] = deals_df['equity'].expanding().max()
            deals_df['drawdown'] = deals_df['equity'] - deals_df['running_max']
            deals_df['drawdown_pct'] = (deals_df['drawdown'] / deals_df['running_max'] * 100).fillna(0)
            
            # Keep only relevant columns
            equity_curve = deals_df[['time', 'equity', 'balance', 'drawdown', 'drawdown_pct', 'cumulative_profit']].copy()
            
            return equity_curve
            
        except Exception as e:
            logger.error(f"Error calculating equity curve: {e}")
            return pd.DataFrame()

