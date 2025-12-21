"""Score Optimizer Service - Find optimal confluence scores for assets"""
import logging
from typing import Dict, List, Optional, Tuple, Callable
from datetime import datetime
from services.backtest import BacktestService, BacktestResult

logger = logging.getLogger(__name__)


class ScoreOptimizer:
    """Service for optimizing confluence scores for trading strategies"""
    
    def __init__(self, backtest_service: BacktestService):
        """Initialize ScoreOptimizer
        
        Args:
            backtest_service: BacktestService instance for running backtests
        """
        self.backtest_service = backtest_service
    
    def optimize_confluence_score(self, symbol: str, timeframe: int,
                                  start_date: datetime, end_date: datetime,
                                  score_min: int = 10, score_max: int = 100,
                                  score_step: int = 5,
                                  initial_balance: float = 10000.0,
                                  volume: float = 0.01,
                                  commission: float = 0.0,
                                  spread_points: float = 0.0,
                                  progress_callback: Optional[Callable[[int, int, str], None]] = None,
                                  stop_flag: Optional[Callable[[], bool]] = None,
                                  result_callback: Optional[Callable[[Dict, int, int], None]] = None) -> List[Dict]:
        """Run backtests with multiple confluence scores to find optimal value
        
        Args:
            symbol: Symbol to test
            timeframe: MT5 timeframe constant
            start_date: Start date for backtest
            end_date: End date for backtest
            score_min: Minimum score to test (inclusive)
            score_max: Maximum score to test (inclusive)
            score_step: Step size between scores
            initial_balance: Starting balance
            volume: Volume per trade
            commission: Commission per trade
            spread_points: Spread in points
            progress_callback: Optional callback(score, total_scores, message) for progress
            
        Returns:
            List of dicts with backtest results for each score, sorted by score
        """
        logger.info(f"Starting score optimization for {symbol} from {score_min} to {score_max} (step {score_step})")
        
        # Generate list of scores to test
        scores_to_test = list(range(score_min, score_max + 1, score_step))
        total_scores = len(scores_to_test)
        
        results = []
        
        for idx, score in enumerate(scores_to_test):
            # Check stop flag
            if stop_flag and stop_flag():
                logger.info(f"Optimization stopped by user at score {score}")
                break
            
            # Create nested progress callback for this backtest
            # Use lambda with default args to properly capture variables in closure
            def create_backtest_progress_callback(score_val, score_idx, total_scores_val):
                def backtest_progress(candles_current, candles_total, backtest_message):
                    if progress_callback:
                        # Combine optimization level and backtest level progress
                        # The backtest_message already contains "Processing candle X/Y" info
                        combined_message = f"Score {score_val} ({score_idx+1}/{total_scores_val}) - {backtest_message}"
                        progress_callback(score_idx, total_scores_val, combined_message)
                return backtest_progress
            
            if progress_callback:
                progress_callback(idx, total_scores, f"Score {score} ({idx+1}/{total_scores}) - Starting backtest...")
            
            logger.info(f"Running backtest with score {score}")
            
            # Run backtest with this score
            try:
                # Create callback with current score and index values
                nested_progress = create_backtest_progress_callback(score, idx, total_scores)
                result = self.backtest_service.run_backtest(
                    symbol=symbol,
                    timeframe=timeframe,
                    start_date=start_date,
                    end_date=end_date,
                    initial_balance=initial_balance,
                    volume=volume,
                    min_confluence_score=score,
                    spread_points=spread_points,
                    progress_callback=nested_progress  # Show backtest progress with candle count
                )
                
                # Extract metrics from result
                result_dict = {
                    'score': score,
                    'total_trades': result.total_trades,
                    'winning_trades': result.winning_trades,
                    'losing_trades': result.losing_trades,
                    'win_rate': result.win_rate,
                    'total_profit': result.total_profit,
                    'total_profit_pct': result.total_profit_pct,
                    'avg_profit': result.avg_profit,
                    'avg_loss': result.avg_loss,
                    'profit_factor': result.profit_factor,
                    'max_drawdown': result.max_drawdown,
                    'max_drawdown_pct': result.max_drawdown_pct,
                    'sharpe_ratio': getattr(result, 'sharpe_ratio', 0.0),
                    'trades': [
                        {
                            'entry_time': t.entry_time.isoformat() if t.entry_time else None,
                            'exit_time': t.exit_time.isoformat() if t.exit_time else None,
                            'entry_price': t.entry_price,
                            'exit_price': t.exit_price,
                            'action': t.action,
                            'profit': t.profit,
                            'profit_pct': t.profit_pct,
                            # Add other fields if needed, or use asdict
                        } for t in result.trades
                    ]
                }
                
                results.append(result_dict)
                logger.info(f"Score {score}: {result.total_trades} trades, win_rate={result.win_rate:.2%}, profit_factor={result.profit_factor:.2f}")
                
                # Call result callback if provided
                if result_callback:
                    try:
                        result_callback(result_dict, idx, total_scores)
                    except Exception as e:
                        logger.warning(f"Error in result_callback: {e}")
                
            except Exception as e:
                logger.error(f"Error running backtest for score {score}: {e}", exc_info=True)
                # Add failed result
                results.append({
                    'score': score,
                    'total_trades': 0,
                    'winning_trades': 0,
                    'losing_trades': 0,
                    'win_rate': 0.0,
                    'total_profit': 0.0,
                    'total_profit_pct': 0.0,
                    'avg_profit': 0.0,
                    'avg_loss': 0.0,
                    'profit_factor': 0.0,
                    'max_drawdown': 0.0,
                    'max_drawdown_pct': 0.0,
                    'sharpe_ratio': 0.0,
                    'error': str(e)
                })
        
        # Sort by score
        results.sort(key=lambda x: x['score'])
        
        logger.info(f"Score optimization completed. Tested {len(results)} scores.")
        return results
    
    def find_optimal_score(self, results: List[Dict], 
                          criteria: str = 'profit_factor') -> Dict:
        """Find optimal score from optimization results based on criteria
        
        Args:
            results: List of result dicts from optimize_confluence_score
            criteria: Optimization criteria:
                - 'profit_factor': Highest profit factor
                - 'win_rate': Highest win rate
                - 'sharpe_ratio': Highest Sharpe ratio
                - 'total_profit': Highest total profit
                - 'balanced': Balanced score considering multiple factors
                
        Returns:
            Dict with optimal score and recommendation:
            {
                'optimal_score': int,
                'optimal_result': dict,
                'criteria': str,
                'reasoning': str
            }
        """
        if not results:
            return {
                'optimal_score': None,
                'optimal_result': None,
                'criteria': criteria,
                'reasoning': 'No results to analyze'
            }
        
        # Filter out results with errors or no trades
        valid_results = [r for r in results if r.get('total_trades', 0) > 0 and 'error' not in r]
        
        if not valid_results:
            return {
                'optimal_score': None,
                'optimal_result': None,
                'criteria': criteria,
                'reasoning': 'No valid results with trades'
            }
        
        if criteria == 'profit_factor':
            optimal = max(valid_results, key=lambda x: x.get('profit_factor', 0))
            reasoning = f"Highest profit factor: {optimal['profit_factor']:.2f}"
        elif criteria == 'win_rate':
            optimal = max(valid_results, key=lambda x: x.get('win_rate', 0))
            reasoning = f"Highest win rate: {optimal['win_rate']:.2%}"
        elif criteria == 'sharpe_ratio':
            optimal = max(valid_results, key=lambda x: x.get('sharpe_ratio', 0))
            reasoning = f"Highest Sharpe ratio: {optimal['sharpe_ratio']:.2f}"
        elif criteria == 'total_profit':
            optimal = max(valid_results, key=lambda x: x.get('total_profit', 0))
            reasoning = f"Highest total profit: ${optimal['total_profit']:.2f}"
        elif criteria == 'balanced':
            # Balanced: weight profit_factor (40%), win_rate (30%), sharpe_ratio (30%)
            for r in valid_results:
                pf = max(0, r.get('profit_factor', 0)) / 5.0  # Normalize to 0-1 (assuming max ~5)
                wr = r.get('win_rate', 0)
                sr = max(0, r.get('sharpe_ratio', 0)) / 3.0  # Normalize to 0-1 (assuming max ~3)
                r['balanced_score'] = (pf * 0.4) + (wr * 0.3) + (sr * 0.3)
            optimal = max(valid_results, key=lambda x: x.get('balanced_score', 0))
            reasoning = f"Balanced score considering profit factor, win rate, and Sharpe ratio"
        else:
            # Default to profit_factor
            optimal = max(valid_results, key=lambda x: x.get('profit_factor', 0))
            reasoning = f"Highest profit factor: {optimal['profit_factor']:.2f}"
        
        return {
            'optimal_score': optimal['score'],
            'optimal_result': optimal,
            'criteria': criteria,
            'reasoning': reasoning
        }

