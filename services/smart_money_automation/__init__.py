from .facade import SmartMoneyAutomation
from .models import TradingSignal
from .state import SMCState
from .engine import SMCEngine
from .strategy import StandardSMCStrategy
from .strategy_ivr import IVRStrategy, IVRSignal, IVRLiveAdapter
from .models_smc import Bias, Pivot, OrderBlock, FairValueGap, Structure

# Backtest classes now live in services.backtest
# Import stubs for backward compatibility
try:
    from services.backtest.engine import BacktestEngine
    from services.backtest.models import Trade as BacktestTrade
    from services.backtest.models import BacktestResult as BacktestMetrics
    
    # Stub for BacktestConfig (not used in new architecture)
    class BacktestConfig:
        pass
    
    def run_quick_backtest(*args, **kwargs):
        raise NotImplementedError("run_quick_backtest moved to services.backtest")
except ImportError:
    BacktestEngine = None
    BacktestTrade = None
    BacktestMetrics = None
    BacktestConfig = None
    run_quick_backtest = None

__all__ = [
    'SmartMoneyAutomation', 
    'TradingSignal',
    'SMCState',
    'SMCEngine',
    'StandardSMCStrategy',
    # IVR Strategy
    'IVRStrategy',
    'IVRSignal',
    'IVRLiveAdapter',
    # SMC Models
    'Bias',
    'Pivot',
    'OrderBlock',
    'FairValueGap',
    'Structure',
    # Backtesting (stubs)
    'BacktestEngine',
    'BacktestTrade',
    'BacktestMetrics',
    'BacktestConfig',
    'run_quick_backtest'
]
