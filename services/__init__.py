"""Services package for MetaTrader Dashboard"""
from .mt5_service import MT5Service
from .position_manager import PositionManager
from .profit_manager import ProfitManager
from .alert_service import AlertService
from .data_storage import DataStorage
from .trade_automation import TradeAutomation
from .history_service import HistoryService
from .asset_service import AssetService
from .price_alert_service import PriceAlertService
from .smart_money_service import SmartMoneyService
from .smart_money_visualizer import SmartMoneyVisualizer
from .smart_money_automation import SmartMoneyAutomation, TradingSignal
from .backtest_service import BacktestService
