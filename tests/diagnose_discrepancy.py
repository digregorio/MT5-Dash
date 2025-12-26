"""Diagnostic script to investigate backtest trade discrepancy

Compares 1-month vs 1-year backtest for the same Nov-Dec period
to identify why trade counts differ.
"""
import sys
sys.path.insert(0, r'd:\Downloads\MetaTrader Dash')

import logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')

from datetime import datetime, timedelta
import MetaTrader5 as mt5
import pandas as pd

def run_diagnostic():
    print("=" * 60)
    print("BACKTEST DISCREPANCY DIAGNOSTIC")
    print("=" * 60)
    
    from services.backtest.engine import BacktestEngine
    from services.strategy_factory import StrategyFactory
    
    # Mock services
    class MockService:
        pass
    
    engine = BacktestEngine(MockService(), MockService())
    
    # Dates
    nov_start = datetime(2025, 11, 25)
    dec_end = datetime(2025, 12, 25)
    jan_start = datetime(2025, 1, 1)
    
    symbol = "AUS200Cash"
    timeframe = mt5.TIMEFRAME_M15
    
    # === TEST 1: 1-Month Backtest ===
    print("\n" + "=" * 60)
    print("TEST 1: 1-MONTH BACKTEST (Nov 25 - Dec 25)")
    print("=" * 60)
    
    strategy1 = StrategyFactory.create_strategy(
        "SMCLiquidityRaidsStrategy",
        mode_name="SMC Liquidity Raids (4H/M15)"
    )
    
    result1 = engine.run(
        symbol=symbol,
        timeframe=timeframe,
        start_date=nov_start,
        end_date=dec_end,
        strategy=strategy1,
        volume=0.1
    )
    
    print(f"\n1-Month Result:")
    print(f"  Total Trades: {result1.total_trades}")
    print(f"  Trades in Nov-Dec:")
    for t in result1.trades:
        exit_str = f"{t.exit_price:.2f}" if t.exit_price else "open"
        print(f"    {t.entry_time} -> {t.exit_time}: {t.action} @ {t.entry_price:.2f} -> {exit_str}")
    
    # === TEST 2: 1-Year Backtest ===
    print("\n" + "=" * 60)
    print("TEST 2: 1-YEAR BACKTEST (Jan 1 - Dec 25)")
    print("=" * 60)
    
    strategy2 = StrategyFactory.create_strategy(
        "SMCLiquidityRaidsStrategy",
        mode_name="SMC Liquidity Raids (4H/M15)"
    )
    
    result2 = engine.run(
        symbol=symbol,
        timeframe=timeframe,
        start_date=jan_start,
        end_date=dec_end,
        strategy=strategy2,
        volume=0.1
    )
    
    print(f"\n1-Year Result:")
    print(f"  Total Trades: {result2.total_trades}")
    print(f"  Trades in Nov-Dec period:")
    nov_dec_trades = [t for t in result2.trades if t.entry_time >= nov_start]
    for t in nov_dec_trades:
        exit_str = f"{t.exit_price:.2f}" if t.exit_price else "open"
        print(f"    {t.entry_time} -> {t.exit_time}: {t.action} @ {t.entry_price:.2f} -> {exit_str}")
    
    # === ANALYSIS ===
    print("\n" + "=" * 60)
    print("DISCREPANCY ANALYSIS")
    print("=" * 60)
    
    print(f"\n1-Month trades: {result1.total_trades}")
    print(f"1-Year trades in Nov-Dec: {len(nov_dec_trades)}")
    print(f"DISCREPANCY: {result1.total_trades - len(nov_dec_trades)} missing trades")
    
    # Check strategy states after runs
    print("\n--- Strategy State After Runs ---")
    print(f"Strategy1 (1-month) final state:")
    print(f"  _swing_trend: {strategy1._swing_trend}")
    print(f"  _daily_trade_count: {strategy1._daily_trade_count}")
    print(f"  _last_choch_time: {strategy1._last_choch_time}")
    
    print(f"\nStrategy2 (1-year) final state:")
    print(f"  _swing_trend: {strategy2._swing_trend}")
    print(f"  _daily_trade_count: {strategy2._daily_trade_count}")
    print(f"  _last_choch_time: {strategy2._last_choch_time}")

if __name__ == "__main__":
    if not mt5.initialize():
        print(f"MT5 initialization failed: {mt5.last_error()}")
        sys.exit(1)
    
    try:
        run_diagnostic()
    finally:
        mt5.shutdown()
