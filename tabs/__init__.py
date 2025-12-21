"""Tabs package - UI tab render functions"""
from tabs.overview import render_overview_tab
from tabs.positions import render_positions_tab
from tabs.assets import render_assets_tab
from tabs.alerts import render_alerts_tab
from tabs.smart_money.main import render_smart_money_tab
from tabs.backtester.main import render_backtester_tab
from tabs.performance import render_performance_tab
from tabs.signals import render_signals_tab

__all__ = [
    'render_overview_tab',
    'render_positions_tab', 
    'render_assets_tab',
    'render_alerts_tab',
    'render_smart_money_tab',
    'render_backtester_tab',
    'render_performance_tab',
    'render_signals_tab',
]
