"""Smart Money tab package - Smart Money Analysis with backtesting and optimization

This package provides the Smart Money Analysis tab functionality, organized into:
- main.py: Core rendering logic, sidebar controls, chart display
- backtest.py: Backtesting functionality
- optimization.py: Score optimization functionality
"""
from .main import render_smart_money_tab

__all__ = ['render_smart_money_tab']
