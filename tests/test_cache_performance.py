"""Test cache performance - simulates batch backtest with 5 symbols"""
import sys
sys.path.insert(0, r'd:\Downloads\MetaTrader Dash')

import time
import logging
logging.getLogger('services.backtest.engine').setLevel(logging.INFO)
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

import MetaTrader5 as mt5
from datetime import datetime

def run_test():
    if not mt5.initialize():
        print(f"MT5 init failed")
        return

    from services.backtest.engine import BacktestEngine
    from services.strategy_factory import StrategyFactory

    class MockService: pass
    engine = BacktestEngine(MockService(), MockService())

    # Clear any existing cache
    BacktestEngine.clear_context_cache()

    symbols = ["AUS200Cash", "EURUSD", "BTCUSD", "EURUSD", "AUS200Cash"]  # Intentional duplicates
    
    start_dt = datetime(2025, 11, 1)
    end_dt = datetime(2025, 12, 25)
    
    strategy = StrategyFactory.create_strategy(
        "SMCLiquidityRaidsStrategy",
        mode_name="SMC Liquidity Raids (4H/M15)"
    )

    print("=" * 60)
    print("CACHE PERFORMANCE TEST")
    print("=" * 60)
    print(f"Symbols: {symbols}")
    print()

    total_start = time.time()
    
    for i, sym in enumerate(symbols):
        print(f"\n[{i+1}/{len(symbols)}] Testing {sym}...")
        sym_start = time.time()
        
        try:
            result = engine.run(
                symbol=sym,
                timeframe=mt5.TIMEFRAME_M15,
                start_date=start_dt,
                end_date=end_dt,
                strategy=strategy,
                volume=0.1
            )
            sym_time = time.time() - sym_start
            print(f"  Result: {result.total_trades} trades in {sym_time:.2f}s")
        except Exception as e:
            sym_time = time.time() - sym_start
            print(f"  Error: {e} in {sym_time:.2f}s")
    
    total_time = time.time() - total_start
    
    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)
    print(f"Total time: {total_time:.2f}s")
    print(f"Cache entries: {len(BacktestEngine._context_cache)}")
    print(f"Average per symbol: {total_time/len(symbols):.2f}s")
    
    mt5.shutdown()

if __name__ == "__main__":
    run_test()
