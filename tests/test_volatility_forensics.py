
import unittest
import pandas as pd
import numpy as np
from services.smart_money_automation.strategy_volatility_breakout import VolatilityBreakoutStrategy, VOLATILITY_BREAKOUT_CONFIG

class TestVolatilityForensics(unittest.TestCase):
    def setUp(self):
        self.strategy = VolatilityBreakoutStrategy(config=VOLATILITY_BREAKOUT_CONFIG)

    def test_low_volatility_entry(self):
        """
        Forensic replication of the failed trade.
        Scenario: Price ~1.17771 (EURUSD), but ATR is tiny (~0.00027 or lower).
        Hypothesis: Strategy triggers entry despite noise-level volatility.
        """
        # Create synthetic data simulating a "Dead" market squeeze
        length = 200
        dates = pd.date_range(start="2025-01-01", periods=length, freq="1h")
        
        # Base price flatline with tiny noise
        base_price = 1.17771
        np.random.seed(42)
        noise = np.random.normal(0, 0.0001, length) # Standard dev 1 pip
        close = base_price + noise
        
        # Make a tiny "breakout" at the end
        close[-1] = base_price + 0.0005 # 5 pips up
        close[-2] = base_price + 0.0004
        
        df = pd.DataFrame({
            "time": dates,
            "open": close,
            "high": close + 0.0001,
            "low": close - 0.0001,
            "close": close,
            "tick_volume": 1000
        })
        
        # Prepare data (calculates indicators)
        df_entry, _ = self.strategy.prepare_data(df)
        
        # Check signal on last bar
        signal = self.strategy.check_entry(df_entry, idx=-1)
        
        # Get ATR and Close for context
        last_bar = df_entry.iloc[-1]
        atr = last_bar['atr']
        price = last_bar['close']
        atr_pct = (atr / price) * 100
        
        print(f"\n--- Forensic Data ---")
        print(f"Price: {price:.5f}")
        print(f"ATR: {atr:.6f}")
        print(f"ATR %: {atr_pct:.4f}%")
        
        if signal:
            print(f"Signal Generated: {signal.action} @ {signal.entry_price}")
            print(f"Stop Loss Distance: {abs(signal.entry_price - signal.stop_loss):.5f}")
        else:
            print("No Signal Generated (Filtered)")

        # In current flawed state, we EXPECT a signal even with tiny ATR
        # After fix, we verify this is None or filtered
        return signal, atr_pct

if __name__ == '__main__':
    unittest.main()
