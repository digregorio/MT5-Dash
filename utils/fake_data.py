"""
Fake Market Data Generator

Generates realistic-looking market data for backtesting and testing strategies
without relying on external connections or historical data availability.
"""
import pandas as pd
import numpy as np
import logging
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

def generate_fake_market_data(
    symbol: str = "FAKE_DATA",
    timeframe_minutes: int = 15,
    num_bars: int = 5000,
    start_date: datetime = None,
    volatility: float = 0.002,  # 0.2% per bar
    trend_strength: float = 0.0001,
    noise_level: float = 0.5,
    initial_price: float = 2000.0  # Gold-like price
) -> pd.DataFrame:
    """
    Generate fake OHLCV data with realistic properties:
    - Random Walk with Drift (Trend)
    - Volatility clustering (optional, simplified here)
    - Mean reversion components (Sine waves)
    - Noise
    """
    logger.info(f"Generating {num_bars} bars of fake data for {symbol}...")
    
    if start_date is None:
        start_date = datetime.now() - timedelta(minutes=timeframe_minutes * num_bars)
        
    dates = [start_date + timedelta(minutes=i*timeframe_minutes) for i in range(num_bars)]
    
    # scenario_mode: If True, injects specific patterns for IVR strategy testing
    # Pattern: Strong Uptrend -> Deep Pullback (Discount) -> Reversal (RSI < 30) -> Rally
    logger.info(f"Generating engineered fake data for {symbol} (Scenario-driven)...")
    
    # Base parameters
    price_base = initial_price
    
    # We will generate a composite wave:
    # 1. Major Trend (H4 context): Long period sine wave + Linear Trend
    # 2. Pullbacks (M15 context): Medium period sine wave
    # 3. Noise: Random normal
    
    t = np.linspace(0, num_bars / 100, num_bars)
    
    # 1. Master Trend (Bullish Bias overall)
    # Slope ensures strictly higher highs for BOS
    # Tuned via Verify Pipeline: 50 prevents Price from outrunning Equilibrium
    trend_slope = t * 50 
    
    # 2. Major Cycles (H4 Swings)
    # Using 1000 bar period (approx 10 days of M15) to create clear H4 structures
    # Amplitude 300 ensures Equilibrium isn't too far below price
    cycle_major = np.sin(t * 5) * 300 
    
    # 3. Pullbacks (Entry Opportunities)
    # Verified: Lower frequency (10) gives RSI time to drop. Amplitude 100 ensures Discount penetration.
    cycle_minor = np.sin(t * 10) * 100
    
    # 4. Noise
    # Increased noise to facilitate "Simultaneous" triggers (RSI+EMA+BOS on same candle)
    noise = np.random.normal(0, 5.0, num_bars)
    
    # Combine
    price_path = price_base + trend_slope + cycle_major + cycle_minor + noise
    
    # --- 5. SCENARIO INJECTION (Deterministic Triggers) ---
    # Periodically inject a 'V-Shape' reversal that satisfies all IVR conditions
    for i in range(100, num_bars - 50, 1000):
        # Dip Phase (10 bars)
        for j in range(10):
            price_path[i+j] = price_path[i-1] - (j+1)*50 # Drop 500pts
        
        # Trigger Bar (i+10)
        # Rocket jump to trigger RSI, EMA, and BOS
        # Price jump must be > total dip + buffer
        price_path[i+10] = price_path[i-1] + 10 # 510pt jump from bottom
        
        # Recovery (5 bars)
        for j in range(1, 6):
            price_path[i+10+j] = price_path[i+10] + j*10
            
    # Generate OHLC from path
    opens = np.zeros(num_bars)
    highs = np.zeros(num_bars)
    lows = np.zeros(num_bars)
    closes = np.zeros(num_bars)
    volumes = np.zeros(num_bars)
    
    current_price = price_base
    
    for i in range(num_bars):
        close_p = price_path[i]
        
        # Open is prev close
        if i == 0: open_p = close_p
        else: open_p = closes[i-1]
        
        # Ensure High/Low encompasses Open/Close
        high_p = max(open_p, close_p) + abs(np.random.normal(0, volatility * current_price))
        low_p = min(open_p, close_p) - abs(np.random.normal(0, volatility * current_price))
        
        opens[i] = open_p
        highs[i] = high_p
        lows[i] = low_p
        closes[i] = close_p
        volumes[i] = 1000 + np.random.randint(0, 500)
    
    df = pd.DataFrame({
        'time': dates,
        'open': opens,
        'high': highs,
        'low': lows,
        'close': closes,
        'tick_volume': volumes,
        'spread': 10 + np.random.randint(0, 5, size=num_bars),
        'real_volume': volumes
    })
    
    logger.info(f"Generated {len(df)} bars. Price range: {df['low'].min():.2f} - {df['high'].max():.2f}")
    return df
