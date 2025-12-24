"""Shared constants for MetaTrader Dashboard"""
import MetaTrader5 as mt5

# Alert type icon mapping - used for displaying alerts in UI
ALERT_ICON_MAP = {
    'profit_threshold': '💰',
    'financial_alert': '💰',
    'all_positions_closed': '🔄',
    'margin_warning': '⚠️',
    'new_position': '📊',
    'profit_drop': '📉',
    'new_max_profit': '🎉',
    'new_min_profit': '⚠️',
    'price_alert': '🔔',
    'loss_threshold': '📉',
}

# Positive alert types (shown in green/success styling)
POSITIVE_ALERT_TYPES = ['new_max_profit', 'profit_threshold', 'financial_alert']

# Negative alert types (shown in red/error styling)  
NEGATIVE_ALERT_TYPES = ['new_min_profit', 'margin_warning', 'loss_threshold']

# MT5 Timeframe mapping
TIMEFRAME_MAP = {
    'M1': mt5.TIMEFRAME_M1,
    'M5': mt5.TIMEFRAME_M5,
    'M15': mt5.TIMEFRAME_M15,
    'M30': mt5.TIMEFRAME_M30,
    'H1': mt5.TIMEFRAME_H1,
    'H4': mt5.TIMEFRAME_H4,
    'D1': mt5.TIMEFRAME_D1,
    'W1': mt5.TIMEFRAME_W1,
    'MN1': mt5.TIMEFRAME_MN1,
}

# Common timeframe options for UI dropdowns
COMMON_TIMEFRAMES = ['M1', 'M5', 'M15', 'H1', 'H4']
