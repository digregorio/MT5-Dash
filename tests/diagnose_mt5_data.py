"""
███████╗ ██████╗ ██████╗ ███████╗███╗   ██╗███████╗██╗ ██████╗
██╔════╝██╔═══██╗██╔══██╗██╔════╝████╗  ██║██╔════╝██║██╔════╝
█████╗  ██║   ██║██████╔╝█████╗  ██╔██╗ ██║███████╗██║██║     
██╔══╝  ██║   ██║██╔══██╗██╔══╝  ██║╚██╗██║╚════██║██║██║     
██║     ╚██████╔╝██║  ██║███████╗██║ ╚████║███████║██║╚██████╗
╚═╝      ╚═════╝ ╚═╝  ╚═╝╚══════╝╚═╝  ╚═══╝╚══════╝╚═╝ ╚═════╝

MT5 Data Forensic Diagnostic Script
====================================
Systematically diagnoses why MT5 data produces zero trades while synthetic data works.

Steps:
  STEP 1: MT5 Data Ingestion Validation
  STEP 2: MT5 Data Integrity & Preprocessing
  STEP 3: Indicator Layer on MT5 Data
  STEP 4: Boolean Conditions and Signal Generation
  STEP 5: Execution Path & Trade Gatekeepers
"""

import sys
import os
import logging
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple
import MetaTrader5 as mt5

# Path Setup
if os.getcwd() not in sys.path:
    sys.path.append(os.getcwd())
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

# Configure Logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)-7s | %(name)s | %(message)s'
)
logger = logging.getLogger("MT5_DIAGNOSTIC")


class MT5DataDiagnostic:
    """Comprehensive MT5 Data Diagnostic Suite"""
    
    def __init__(self, symbol: str = "XAUUSD", timeframe_m15: int = mt5.TIMEFRAME_M15):
        self.symbol = symbol
        self.tf_m15 = timeframe_m15
        self.tf_h4 = mt5.TIMEFRAME_H4
        self.results: Dict = {}
        
    def run_full_diagnostic(self) -> Dict:
        """Run all diagnostic steps"""
        logger.info("=" * 60)
        logger.info(f"MT5 DATA FORENSIC DIAGNOSTIC FOR {self.symbol}")
        logger.info("=" * 60)
        
        # Step 0: Prove System Works
        self.results['step0'] = self._step0_prove_system_works()
        
        # Step 1: MT5 Data Ingestion
        self.results['step1'] = self._step1_data_ingestion()
        
        if self.results['step1'].get('success'):
            # Step 2: Data Integrity
            self.results['step2'] = self._step2_data_integrity()
            
            # Step 3: Indicator Layer
            self.results['step3'] = self._step3_indicator_layer()
            
            # Step 4: Boolean Conditions
            self.results['step4'] = self._step4_boolean_conditions()
            
            # Step 5: Execution Path
            self.results['step5'] = self._step5_execution_path()
        
        self._print_summary()
        return self.results
    
    def _step0_prove_system_works(self) -> Dict:
        """STEP 0: Prove system works with synthetic data"""
        logger.info("\n" + "=" * 40)
        logger.info("STEP 0: PROVE SYSTEM WORKS (SYNTHETIC DATA)")
        logger.info("=" * 40)
        
        result = {'success': False, 'trades': 0, 'errors': []}
        
        try:
            from utils.fake_data import generate_fake_market_data
            from services.smart_money_automation.strategy_ivr import IVRStrategy
            
            # Generate fake data
            df_fake = generate_fake_market_data(symbol="DIAG_FAKE", timeframe_minutes=15, num_bars=5000)
            
            # Resample to H4
            df_h4_fake = df_fake.resample('240min', on='time').agg({
                'open': 'first', 'high': 'max', 'low': 'min', 'close': 'last',
                'tick_volume': 'sum'
            }).dropna().reset_index()
            
            # Calculate indicators
            strategy = IVRStrategy(warmup_bars=100)  # Reduced warmup for test
            df_m15 = strategy.calculate_m15_indicators(df_fake)
            df_h4 = strategy.calculate_h4_indicators(df_h4_fake)
            
            # Scan for signals
            signals_found = 0
            for i in range(200, len(df_m15)):  # Start after warmup
                signal = strategy.check_entry(df_m15, df_h4, "DIAG_FAKE", i)
                if signal:
                    signals_found += 1
                    if signals_found == 1:
                        logger.info(f"  First synthetic signal at bar {i}: {signal.action} @ {signal.entry_price:.2f}")
                        
            result['success'] = signals_found > 0
            result['trades'] = signals_found
            logger.info(f"  ✓ Synthetic data signals: {signals_found}")
            
        except Exception as e:
            result['errors'].append(str(e))
            logger.error(f"  ✗ STEP 0 FAILED: {e}", exc_info=True)
            
        return result
    
    def _step1_data_ingestion(self) -> Dict:
        """STEP 1: Validate MT5 Data Ingestion"""
        logger.info("\n" + "=" * 40)
        logger.info("STEP 1: MT5 DATA INGESTION VALIDATION")
        logger.info("=" * 40)
        
        result = {
            'success': False,
            'mt5_connected': False,
            'symbol_exists': False,
            'm15_bars': 0,
            'h4_bars': 0,
            'errors': [],
            'data_quality': {}
        }
        
        try:
            # Check MT5 connection
            if not mt5.initialize():
                result['errors'].append(f"MT5 init failed: {mt5.last_error()}")
                logger.error(f"  ✗ MT5 not initialized: {mt5.last_error()}")
                return result
                
            result['mt5_connected'] = True
            logger.info(f"  ✓ MT5 Connected")
            
            # Check symbol
            symbol_info = mt5.symbol_info(self.symbol)
            if not symbol_info:
                result['errors'].append(f"Symbol {self.symbol} not found")
                logger.error(f"  ✗ Symbol {self.symbol} not found")
                return result
                
            result['symbol_exists'] = True
            logger.info(f"  ✓ Symbol {self.symbol} exists")
            logger.info(f"    Digits: {symbol_info.digits}, Point: {symbol_info.point}")
            
            # Fetch M15 data
            end_date = datetime.now()
            start_date = end_date - timedelta(days=30)
            
            logger.info(f"  Fetching M15 data: {start_date} to {end_date}")
            rates_m15 = mt5.copy_rates_range(self.symbol, self.tf_m15, start_date, end_date)
            
            if rates_m15 is None or len(rates_m15) == 0:
                result['errors'].append(f"No M15 data returned: {mt5.last_error()}")
                logger.error(f"  ✗ No M15 data returned: {mt5.last_error()}")
                return result
                
            result['m15_bars'] = len(rates_m15)
            df_m15 = pd.DataFrame(rates_m15)
            df_m15['time'] = pd.to_datetime(df_m15['time'], unit='s')
            logger.info(f"  ✓ M15 bars retrieved: {len(rates_m15)}")
            
            # Fetch H4 data
            h4_start = start_date - timedelta(days=20)
            logger.info(f"  Fetching H4 data: {h4_start} to {end_date}")
            rates_h4 = mt5.copy_rates_range(self.symbol, self.tf_h4, h4_start, end_date)
            
            if rates_h4 is None or len(rates_h4) == 0:
                result['errors'].append(f"No H4 data returned: {mt5.last_error()}")
                logger.error(f"  ✗ No H4 data returned: {mt5.last_error()}")
                return result
                
            result['h4_bars'] = len(rates_h4)
            df_h4 = pd.DataFrame(rates_h4)
            df_h4['time'] = pd.to_datetime(df_h4['time'], unit='s')
            logger.info(f"  ✓ H4 bars retrieved: {len(rates_h4)}")
            
            # DATA QUALITY CHECKS
            logger.info("\n  --- DATA QUALITY CHECKS ---")
            
            # 1. Check timezone/timestamp alignment
            m15_first_ts = df_m15['time'].iloc[0]
            m15_last_ts = df_m15['time'].iloc[-1]
            h4_first_ts = df_h4['time'].iloc[0]
            h4_last_ts = df_h4['time'].iloc[-1]
            
            result['data_quality']['m15_time_range'] = f"{m15_first_ts} to {m15_last_ts}"
            result['data_quality']['h4_time_range'] = f"{h4_first_ts} to {h4_last_ts}"
            
            logger.info(f"  M15 time range: {m15_first_ts} to {m15_last_ts}")
            logger.info(f"  H4 time range: {h4_first_ts} to {h4_last_ts}")
            
            # 2. Check for gaps in M15 data
            df_m15['time_diff'] = df_m15['time'].diff()
            expected_gap = pd.Timedelta(minutes=15)
            large_gaps = df_m15[df_m15['time_diff'] > expected_gap * 2]
            result['data_quality']['m15_gaps'] = len(large_gaps)
            
            if len(large_gaps) > 0:
                logger.warning(f"  ⚠ M15 has {len(large_gaps)} gaps > 30 minutes (may be weekends)")
                # Sample gaps
                for _, gap in large_gaps.head(3).iterrows():
                    logger.warning(f"    Gap at {gap['time']}: {gap['time_diff']}")
            else:
                logger.info(f"  ✓ No unexpected gaps in M15 data")
                
            # 3. Check for duplicates
            m15_dupes = df_m15['time'].duplicated().sum()
            h4_dupes = df_h4['time'].duplicated().sum()
            result['data_quality']['m15_duplicates'] = m15_dupes
            result['data_quality']['h4_duplicates'] = h4_dupes
            
            if m15_dupes > 0 or h4_dupes > 0:
                logger.error(f"  ✗ DUPLICATES FOUND: M15={m15_dupes}, H4={h4_dupes}")
            else:
                logger.info(f"  ✓ No duplicate timestamps")
                
            # 4. Check data types
            logger.info(f"  M15 dtypes:")
            for col in ['open', 'high', 'low', 'close']:
                dtype = df_m15[col].dtype
                logger.info(f"    {col}: {dtype}")
                
            # 5. Check price ranges
            m15_price_range = (df_m15['low'].min(), df_m15['high'].max())
            h4_price_range = (df_h4['low'].min(), df_h4['high'].max())
            result['data_quality']['m15_price_range'] = m15_price_range
            result['data_quality']['h4_price_range'] = h4_price_range
            
            logger.info(f"  M15 price range: {m15_price_range[0]:.2f} - {m15_price_range[1]:.2f}")
            logger.info(f"  H4 price range: {h4_price_range[0]:.2f} - {h4_price_range[1]:.2f}")
            
            # 6. Check for NaN/Inf values
            m15_nan = df_m15[['open', 'high', 'low', 'close']].isna().sum().sum()
            h4_nan = df_h4[['open', 'high', 'low', 'close']].isna().sum().sum()
            result['data_quality']['m15_nan'] = m15_nan
            result['data_quality']['h4_nan'] = h4_nan
            
            if m15_nan > 0 or h4_nan > 0:
                logger.error(f"  ✗ NaN VALUES FOUND: M15={m15_nan}, H4={h4_nan}")
            else:
                logger.info(f"  ✓ No NaN values in OHLC")
                
            # Store dataframes for later steps
            self._df_m15_raw = df_m15
            self._df_h4_raw = df_h4
            
            result['success'] = True
            logger.info(f"\n  STEP 1 RESULT: {'✓ PASS' if result['success'] else '✗ FAIL'}")
            
        except Exception as e:
            result['errors'].append(str(e))
            logger.error(f"  ✗ STEP 1 EXCEPTION: {e}", exc_info=True)
            
        return result
    
    def _step2_data_integrity(self) -> Dict:
        """STEP 2: Check MT5 Data Integrity & Preprocessing"""
        logger.info("\n" + "=" * 40)
        logger.info("STEP 2: DATA INTEGRITY & PREPROCESSING")
        logger.info("=" * 40)
        
        result = {
            'success': False,
            'sorted': False,
            'continuous': False,
            'ohlc_valid': False,
            'errors': []
        }
        
        try:
            df_m15 = self._df_m15_raw.copy()
            df_h4 = self._df_h4_raw.copy()
            
            # 1. Check sorted order
            m15_sorted = df_m15['time'].is_monotonic_increasing
            h4_sorted = df_h4['time'].is_monotonic_increasing
            result['sorted'] = m15_sorted and h4_sorted
            
            if not m15_sorted:
                logger.error(f"  ✗ M15 data NOT sorted by time!")
                df_m15 = df_m15.sort_values('time').reset_index(drop=True)
                logger.info(f"    → Sorted M15 data")
            else:
                logger.info(f"  ✓ M15 data is sorted")
                
            if not h4_sorted:
                logger.error(f"  ✗ H4 data NOT sorted by time!")
                df_h4 = df_h4.sort_values('time').reset_index(drop=True)
                logger.info(f"    → Sorted H4 data")
            else:
                logger.info(f"  ✓ H4 data is sorted")
                
            # 2. Check OHLC validity (High >= Open, Close, Low <= Open, Close)
            m15_valid_ohlc = (
                (df_m15['high'] >= df_m15['open']).all() and
                (df_m15['high'] >= df_m15['close']).all() and
                (df_m15['low'] <= df_m15['open']).all() and
                (df_m15['low'] <= df_m15['close']).all()
            )
            
            result['ohlc_valid'] = m15_valid_ohlc
            
            if not m15_valid_ohlc:
                # Find problematic bars
                invalid = df_m15[
                    (df_m15['high'] < df_m15['open']) |
                    (df_m15['high'] < df_m15['close']) |
                    (df_m15['low'] > df_m15['open']) |
                    (df_m15['low'] > df_m15['close'])
                ]
                logger.error(f"  ✗ {len(invalid)} bars with invalid OHLC!")
                for _, row in invalid.head(3).iterrows():
                    logger.error(f"    {row['time']}: O={row['open']}, H={row['high']}, L={row['low']}, C={row['close']}")
            else:
                logger.info(f"  ✓ OHLC validity check passed")
                
            # 3. Check if preprocessing might block signals
            # CRITICAL: Compare raw data prices to processed
            logger.info("\n  --- PREPROCESSING IMPACT ANALYSIS ---")
            
            # Sample raw close prices
            sample_raw = df_m15[['time', 'close']].tail(10)
            logger.info(f"  Last 10 M15 closes (raw):")
            for _, row in sample_raw.iterrows():
                logger.info(f"    {row['time']}: {row['close']:.5f}")
                
            self._df_m15 = df_m15
            self._df_h4 = df_h4
            
            result['success'] = result['sorted'] and result['ohlc_valid']
            logger.info(f"\n  STEP 2 RESULT: {'✓ PASS' if result['success'] else '✗ FAIL'}")
            
        except Exception as e:
            result['errors'].append(str(e))
            logger.error(f"  ✗ STEP 2 EXCEPTION: {e}", exc_info=True)
            
        return result
    
    def _step3_indicator_layer(self) -> Dict:
        """STEP 3: Analyze Indicator Computation on MT5 Data"""
        logger.info("\n" + "=" * 40)
        logger.info("STEP 3: INDICATOR LAYER ANALYSIS")
        logger.info("=" * 40)
        
        result = {
            'success': False,
            'rsi_stats': {},
            'ema_stats': {},
            'h4_stats': {},
            'issues': [],
            'errors': []
        }
        
        try:
            from services.smart_money_automation.strategy_ivr import IVRStrategy
            
            strategy = IVRStrategy()
            
            # Calculate M15 indicators
            logger.info("  Calculating M15 indicators...")
            df_m15 = strategy.calculate_m15_indicators(self._df_m15.copy())
            
            logger.info("  Calculating H4 indicators...")
            df_h4 = strategy.calculate_h4_indicators(self._df_h4.copy())
            
            # RSI Analysis
            logger.info("\n  --- RSI ANALYSIS ---")
            rsi = df_m15['rsi'].dropna()
            result['rsi_stats'] = {
                'count': len(rsi),
                'min': rsi.min(),
                'max': rsi.max(),
                'mean': rsi.mean(),
                'nan_pct': (df_m15['rsi'].isna().sum() / len(df_m15)) * 100,
                'below_30': (rsi < 30).sum(),
                'above_70': (rsi > 70).sum()
            }
            
            logger.info(f"  RSI Range: {rsi.min():.1f} - {rsi.max():.1f} (Mean: {rsi.mean():.1f})")
            logger.info(f"  RSI < 30 (Oversold): {(rsi < 30).sum()} bars")
            logger.info(f"  RSI > 70 (Overbought): {(rsi > 70).sum()} bars")
            logger.info(f"  RSI NaN%: {result['rsi_stats']['nan_pct']:.1f}%")
            
            if result['rsi_stats']['below_30'] == 0:
                result['issues'].append("RSI NEVER REACHES OVERSOLD (<30)")
                logger.warning(f"  ⚠ RSI NEVER REACHES OVERSOLD - Cannot trigger long signals!")
                
            if result['rsi_stats']['above_70'] == 0:
                result['issues'].append("RSI NEVER REACHES OVERBOUGHT (>70)")
                logger.warning(f"  ⚠ RSI NEVER REACHES OVERBOUGHT - Cannot trigger short signals!")
                
            # EMA Analysis
            logger.info("\n  --- EMA ANALYSIS ---")
            ema = df_m15['ema'].dropna()
            close = df_m15['close'][ema.index]
            
            result['ema_stats'] = {
                'count': len(ema),
                'nan_pct': (df_m15['ema'].isna().sum() / len(df_m15)) * 100,
                'close_above_ema': (close > ema).sum(),
                'close_below_ema': (close < ema).sum()
            }
            
            logger.info(f"  Close > EMA: {result['ema_stats']['close_above_ema']} bars")
            logger.info(f"  Close < EMA: {result['ema_stats']['close_below_ema']} bars")
            logger.info(f"  EMA NaN%: {result['ema_stats']['nan_pct']:.1f}%")
            
            # H4 Context Analysis
            logger.info("\n  --- H4 CONTEXT ANALYSIS ---")
            
            h4_trend = df_h4['trend']
            h4_bullish = (h4_trend == 1).sum()
            h4_bearish = (h4_trend == -1).sum()
            h4_neutral = (h4_trend == 0).sum()
            
            result['h4_stats'] = {
                'bullish_bars': h4_bullish,
                'bearish_bars': h4_bearish,
                'neutral_bars': h4_neutral,
                'equilibrium_range': (df_h4['equilibrium'].min(), df_h4['equilibrium'].max())
            }
            
            logger.info(f"  H4 Trend Distribution: Bullish={h4_bullish}, Bearish={h4_bearish}, Neutral={h4_neutral}")
            logger.info(f"  H4 Equilibrium Range: {result['h4_stats']['equilibrium_range'][0]:.2f} - {result['h4_stats']['equilibrium_range'][1]:.2f}")
            
            if h4_bullish == 0 and h4_bearish == 0:
                result['issues'].append("NO H4 TREND ESTABLISHED")
                logger.warning(f"  ⚠ NO H4 TREND - All bars neutral!")
                
            # Store for later steps
            self._df_m15_ind = df_m15
            self._df_h4_ind = df_h4
            
            result['success'] = len(result['issues']) == 0
            logger.info(f"\n  STEP 3 RESULT: {'✓ PASS' if result['success'] else f'⚠ {len(result["issues"])} ISSUES'}")
            
        except Exception as e:
            result['errors'].append(str(e))
            logger.error(f"  ✗ STEP 3 EXCEPTION: {e}", exc_info=True)
            
        return result
    
    def _step4_boolean_conditions(self) -> Dict:
        """STEP 4: Analyze Boolean Conditions and Signal Generation"""
        logger.info("\n" + "=" * 40)
        logger.info("STEP 4: BOOLEAN CONDITIONS ANALYSIS")
        logger.info("=" * 40)
        
        result = {
            'success': False,
            'condition_stats': {},
            'first_long_candidate': None,
            'first_short_candidate': None,
            'blocking_condition': None,
            'errors': []
        }
        
        try:
            from services.smart_money_automation.strategy_ivr import IVRStrategy
            
            df_m15 = self._df_m15_ind
            df_h4 = self._df_h4_ind
            strategy = IVRStrategy()
            
            # Track condition statistics
            stats = {
                'total_bars': 0,
                'after_warmup': 0,
                'h4_available': 0,
                'h4_bullish': 0,
                'h4_bearish': 0,
                'in_discount': 0,
                'in_premium': 0,
                'long_bias': 0,
                'short_bias': 0,
                'rsi_was_oversold': 0,
                'rsi_was_overbought': 0,
                'struct_break_up': 0,
                'struct_break_down': 0,
                'ema_aligned_long': 0,
                'ema_aligned_short': 0,
                'full_long_setup': 0,
                'full_short_setup': 0
            }
            
            warmup_bars = strategy.warmup_bars
            rsi_lookback = strategy.rsi_lookback
            
            logger.info(f"  Warmup bars: {warmup_bars}")
            logger.info(f"  RSI Lookback: {rsi_lookback}")
            logger.info(f"  Scanning {len(df_m15)} M15 bars...")
            
            first_long_candidate = None
            first_short_candidate = None
            all_long_candidates = []
            all_short_candidates = []
            
            for i in range(len(df_m15)):
                stats['total_bars'] += 1
                
                if i < warmup_bars:
                    continue
                stats['after_warmup'] += 1
                
                bar_m15 = df_m15.iloc[i]
                ts_m15 = pd.to_datetime(bar_m15['time'])
                
                # Get H4 context
                h4_candidates = df_h4[df_h4['time'] < ts_m15]
                if h4_candidates.empty:
                    continue
                stats['h4_available'] += 1
                    
                bar_h4 = h4_candidates.iloc[-1]
                h4_trend = bar_h4['trend']
                h4_equil = bar_h4['equilibrium']
                current_price = bar_m15['close']
                
                # Trend check
                if h4_trend == 1:
                    stats['h4_bullish'] += 1
                elif h4_trend == -1:
                    stats['h4_bearish'] += 1
                    
                # Zone check
                is_discount = current_price < h4_equil
                is_premium = current_price > h4_equil
                
                if is_discount:
                    stats['in_discount'] += 1
                if is_premium:
                    stats['in_premium'] += 1
                    
                # Bias check
                long_bias = (h4_trend == 1) and is_discount
                short_bias = (h4_trend == -1) and is_premium
                
                if long_bias:
                    stats['long_bias'] += 1
                if short_bias:
                    stats['short_bias'] += 1
                    
                # RSI Memory
                lookback_start = max(0, i - rsi_lookback)
                rsi_window = df_m15['rsi'].iloc[lookback_start:i+1]
                was_oversold = (rsi_window < 30).any()
                was_overbought = (rsi_window > 70).any()
                
                if was_oversold:
                    stats['rsi_was_oversold'] += 1
                if was_overbought:
                    stats['rsi_was_overbought'] += 1
                    
                # Structure Break
                if i > 0:
                    prev_local_high = df_m15.iloc[i-1]['local_high']
                    prev_local_low = df_m15.iloc[i-1]['local_low']
                    struct_break_up = current_price > prev_local_high
                    struct_break_down = current_price < prev_local_low
                    
                    if struct_break_up:
                        stats['struct_break_up'] += 1
                    if struct_break_down:
                        stats['struct_break_down'] += 1
                        
                    # EMA alignment
                    ema = bar_m15['ema']
                    ema_aligned_long = current_price > ema
                    ema_aligned_short = current_price < ema
                    
                    if ema_aligned_long:
                        stats['ema_aligned_long'] += 1
                    if ema_aligned_short:
                        stats['ema_aligned_short'] += 1
                        
                    # FULL LONG SETUP CHECK
                    if long_bias and struct_break_up and ema_aligned_long and was_oversold:
                        stats['full_long_setup'] += 1
                        if first_long_candidate is None:
                            first_long_candidate = {
                                'bar': i,
                                'time': ts_m15,
                                'price': current_price,
                                'h4_trend': h4_trend,
                                'h4_equil': h4_equil,
                                'rsi': bar_m15['rsi'],
                                'ema': ema
                            }
                        all_long_candidates.append({
                            'bar': i,
                            'time': ts_m15,
                            'price': current_price
                        })
                            
                    # FULL SHORT SETUP CHECK
                    if short_bias and struct_break_down and ema_aligned_short and was_overbought:
                        stats['full_short_setup'] += 1
                        if first_short_candidate is None:
                            first_short_candidate = {
                                'bar': i,
                                'time': ts_m15,
                                'price': current_price,
                                'h4_trend': h4_trend,
                                'h4_equil': h4_equil,
                                'rsi': bar_m15['rsi'],
                                'ema': ema
                            }
            
            result['condition_stats'] = stats
            result['first_long_candidate'] = first_long_candidate
            result['first_short_candidate'] = first_short_candidate
            
            # Print statistics
            logger.info("\n  --- CONDITION STATISTICS ---")
            for key, value in stats.items():
                logger.info(f"  {key}: {value}")
                
            # Identify blocking condition
            logger.info("\n  --- BLOCKING CONDITION ANALYSIS ---")
            
            # Work backwards from full setup
            if stats['full_long_setup'] == 0 and stats['full_short_setup'] == 0:
                # No setups - find the blocker
                if stats['after_warmup'] == 0:
                    result['blocking_condition'] = "WARMUP_TOO_LONG"
                    logger.error(f"  ✗ BLOCKER: All bars are in warmup period!")
                elif stats['h4_available'] == 0:
                    result['blocking_condition'] = "NO_H4_CONTEXT"
                    logger.error(f"  ✗ BLOCKER: No H4 data available for any M15 bar!")
                elif stats['h4_bullish'] + stats['h4_bearish'] == 0:
                    result['blocking_condition'] = "NO_H4_TREND"
                    logger.error(f"  ✗ BLOCKER: H4 trend never established (always 0)!")
                elif stats['long_bias'] + stats['short_bias'] == 0:
                    result['blocking_condition'] = "NO_BIAS"
                    logger.error(f"  ✗ BLOCKER: Price never in correct zone for trend!")
                    logger.error(f"    H4 Bullish bars: {stats['h4_bullish']}, In Discount: {stats['in_discount']}")
                    logger.error(f"    H4 Bearish bars: {stats['h4_bearish']}, In Premium: {stats['in_premium']}")
                elif stats['rsi_was_oversold'] + stats['rsi_was_overbought'] == 0:
                    result['blocking_condition'] = "NO_RSI_MEMORY"
                    logger.error(f"  ✗ BLOCKER: RSI never reached oversold/overbought in lookback window!")
                elif stats['struct_break_up'] + stats['struct_break_down'] == 0:
                    result['blocking_condition'] = "NO_STRUCTURE_BREAK"
                    logger.error(f"  ✗ BLOCKER: No structure breaks detected!")
                else:
                    result['blocking_condition'] = "CONDITIONS_NEVER_ALIGN"
                    logger.error(f"  ✗ BLOCKER: Individual conditions met but never simultaneously!")
                    logger.error(f"    Long Bias + RSI Oversold: {stats['long_bias']} & {stats['rsi_was_oversold']}")
                    logger.error(f"    Short Bias + RSI Overbought: {stats['short_bias']} & {stats['rsi_was_overbought']}")
            else:
                logger.info(f"  ✓ Found valid setups: Long={stats['full_long_setup']}, Short={stats['full_short_setup']}")
                
                if all_long_candidates:
                    logger.info(f"  LONG Candidates ({len(all_long_candidates)}):")
                    for c in all_long_candidates:
                        logger.info(f"    Bar {c['bar']} Time {c['time']} Price {c['price']}")
                
                if all_short_candidates:
                    logger.info(f"  SHORT Candidates ({len(all_short_candidates)}):")
                    for c in all_short_candidates:
                        logger.info(f"    Bar {c['bar']} Time {c['time']} Price {c['price']}")
                
                if first_long_candidate:
                    logger.info(f"  First LONG candidate:")
                    for k, v in first_long_candidate.items():
                        logger.info(f"    {k}: {v}")
                        
                if first_short_candidate:
                    logger.info(f"  First SHORT candidate:")
                    for k, v in first_short_candidate.items():
                        logger.info(f"    {k}: {v}")
            
            result['success'] = (stats['full_long_setup'] > 0 or stats['full_short_setup'] > 0)
            logger.info(f"\n  STEP 4 RESULT: {'✓ PASS' if result['success'] else '✗ FAIL'}")
            
        except Exception as e:
            result['errors'].append(str(e))
            logger.error(f"  ✗ STEP 4 EXCEPTION: {e}", exc_info=True)
            
        return result
    
    def _step5_execution_path(self) -> Dict:
        """STEP 5: Test Actual Execution Path"""
        logger.info("\n" + "=" * 40)
        logger.info("STEP 5: EXECUTION PATH TEST")
        logger.info("=" * 40)
        
        result = {
            'success': False,
            'signals_generated': 0,
            'first_signal': None,
            'errors': []
        }
        
        try:
            from services.smart_money_automation.strategy_ivr import IVRStrategy
            
            df_m15 = self._df_m15_ind
            df_h4 = self._df_h4_ind
            strategy = IVRStrategy()
            
            signals = []
            
            for i in range(len(df_m15)):
                signal = strategy.check_entry(df_m15, df_h4, self.symbol, i)
                if signal:
                    signals.append({
                        'bar': i,
                        'action': signal.action,
                        'price': signal.entry_price,
                        'time': signal.timestamp
                    })
                    
            result['signals_generated'] = len(signals)
            
            if signals:
                result['first_signal'] = signals[0]
                logger.info(f"  ✓ Generated {len(signals)} signals!")
                logger.info(f"  First signal: {signals[0]}")
            else:
                logger.warning(f"  ⚠ Strategy generated 0 signals on MT5 data")
                logger.info(f"  This confirms the issue is data-related, not engine-related")
                
            result['success'] = len(signals) > 0
            logger.info(f"\n  STEP 5 RESULT: {'✓ PASS' if result['success'] else '✗ FAIL'}")
            
        except Exception as e:
            result['errors'].append(str(e))
            logger.error(f"  ✗ STEP 5 EXCEPTION: {e}", exc_info=True)
            
        return result
    
    def _print_summary(self):
        """Print diagnostic summary"""
        logger.info("\n" + "=" * 60)
        logger.info("DIAGNOSTIC SUMMARY")
        logger.info("=" * 60)
        
        for step, data in self.results.items():
            status = "✓ PASS" if data.get('success') else "✗ FAIL"
            logger.info(f"  {step.upper()}: {status}")
            
            if not data.get('success'):
                for error in data.get('errors', []):
                    logger.error(f"    ERROR: {error}")
                for issue in data.get('issues', []):
                    logger.warning(f"    ISSUE: {issue}")
                if data.get('blocking_condition'):
                    logger.error(f"    BLOCKER: {data['blocking_condition']}")
                    
        # Recommendations
        logger.info("\n" + "=" * 40)
        logger.info("RECOMMENDED FIXES")
        logger.info("=" * 40)
        
        step4 = self.results.get('step4', {})
        blocker = step4.get('blocking_condition')
        
        if blocker == "NO_BIAS":
            logger.info("""
  ROOT CAUSE: Price is never in the correct zone relative to H4 trend.
  
  EXPLANATION:
  - For LONG signals: H4 trend must be BULLISH (1) AND price must be BELOW equilibrium (Discount)
  - For SHORT signals: H4 trend must be BEARISH (-1) AND price must be ABOVE equilibrium (Premium)
  
  LIKELY MT5 DATA ISSUE:
  - MT5 real market data may be in a sustained trend where price rarely returns to discount/premium
  - H4 equilibrium calculation may use different price range than synthetic data
  - Market structure in real data is different from engineered synthetic patterns
  
  FIXES:
  1. Lower the swing_length parameter (currently 20) to be more responsive
  2. Widen the zone threshold (currently 50%) to 45% discount / 55% premium
  3. Consider using recent swing high/low instead of trailing extremes for equilibrium
  4. Add a "range market" mode that doesn't require trend+zone confluence
            """)
        elif blocker == "NO_RSI_MEMORY":
            logger.info("""
  ROOT CAUSE: RSI never reaches oversold/overbought within the lookback window.
  
  LIKELY MT5 DATA ISSUE:
  - Real market data may have less volatility than synthetic data
  - RSI lookback window (15 bars = 3.75 hours on M15) too short for real markets
  
  FIXES:
  1. Increase rsi_lookback from 15 to 30-50 bars
  2. Widen RSI thresholds (e.g., oversold < 35, overbought > 65)
  3. Use RSI slope or rate of change instead of absolute thresholds
            """)
        elif blocker == "NO_STRUCTURE_BREAK":
            logger.info("""
  ROOT CAUSE: No M15 structure breaks detected.
  
  LIKELY MT5 DATA ISSUE:
  - Local high/low calculation may be too sensitive/insensitive
  - Real market may be ranging without clear structure breaks
  
  FIXES:
  1. Adjust the short_swing parameter in calculate_m15_indicators (currently 5)
  2. Add ATR-based threshold for structure break confirmation
            """)
        elif blocker == "CONDITIONS_NEVER_ALIGN":
            logger.info("""
  ROOT CAUSE: Individual conditions are met but never simultaneously on the same bar.
  
  LIKELY MT5 DATA ISSUE:
  - RSI memory and structure break timing don't align in real markets
  - Real market conditions are less "engineered" than synthetic data
  
  FIXES:
  1. Relax the simultaneous requirement - allow signals within N bars of conditions aligning
  2. Implement a "condition momentum" score that accumulates confluence over time
  3. Use the strategy's sequential logic more aggressively
            """)


if __name__ == "__main__":
    # Parse command line for symbol override
    symbol = "XAUUSD"
    if len(sys.argv) > 1:
        symbol = sys.argv[1]
        
    diagnostic = MT5DataDiagnostic(symbol=symbol)
    results = diagnostic.run_full_diagnostic()
